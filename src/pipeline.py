# -*- coding: utf-8 -*-
"""ValPulse 主流程：抓取 -> 分位 -> SQLite -> 导出 -> 看板 -> 邮件推送"""
import logging
import os
import sys
from datetime import date
from pathlib import Path

from . import db, fetchers, percentile as pct_mod
from .config import (BAND_LABELS, REPORT_DIR, all_indexes, holdings_of,
                     load_config)
from .push import build_summary, push_summary
from .report import render_dashboard
from .signal import market_temperature, portfolio_temperature

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("valpulse.pipeline")

# 乐咕字段口径：addTtmPe/addPb 与中证官方整体法交叉验证一致（差异<5%）


def _pe_key_of(rows: list) -> str:
    """按数据源返回可用的 PE 字段名"""
    if not rows:
        return "addTtmPe"
    keys = set()
    for r in rows[:20]:
        keys.update(r.keys())
    if "addTtmPe" in keys:
        return "addTtmPe"
    if "pe" in keys:
        return "pe"
    return "ttmPe"


def _pb_key_of(rows: list) -> str:
    """按数据源返回可用的 PB 字段名（乐咕 addPb / 蛋卷、multpl、factsheet 均为 pb）"""
    if not rows:
        return "addPb"
    keys = set()
    for r in rows[:20]:
        keys.update(r.keys())
    if "addPb" in keys:
        return "addPb"
    return "pb"


def fetch_all(cfg: dict) -> tuple:
    """抓取全部标的原始数据，返回 (raw, failed)"""
    fcfg = cfg.get("fetch", {})
    lg = fetchers.LeguleguClient(
        interval=fcfg.get("interval_seconds", 8),
        csrf_ttl=fcfg.get("csrf_refresh_seconds", 100),
        max_retries=fcfg.get("max_retries", 3),
        backoff=tuple(fcfg.get("backoff_seconds", [20, 45, 90])),
    )
    window = cfg.get("percentile", {}).get("window_years", 10)
    raw, failed = {}, []
    for item in all_indexes(cfg):
        code, market = item["code"], item["market"]
        source = item.get("source")
        entry = {"meta": item, "pe": None, "pb": None}
        try:
            if market == "gold":
                # 黄金无 PE/PB，只抓价格序列
                entry["price_series"] = fetchers.fetch_gold_history()
            elif source == "csi":
                # 乐咕未收录的指数（A500/证券公司）：中证官网 PE 为主源
                entry["pe"] = fetchers.fetch_csi_pe(code, window)
                if entry["pe"]:
                    entry["pe_fallback"] = "csi"
                    log.info("%s 走中证官网 PE 主源（%d 行）", code, len(entry["pe"]))
            elif market == "cn":
                entry["pe"] = lg.fetch_pe(code)
                if not entry["pe"]:
                    csi = fetchers.fetch_csi_pe(code, window)
                    if csi:
                        entry["pe"] = csi
                        entry["pe_fallback"] = "csi"
                        log.info("%s 乐咕 PE 失败，已用中证官网兜底（%d 行）",
                                 code, len(csi))
            elif source == "multpl":
                entry["pe"] = fetchers.fetch_multpl_spx()
                entry["frequency"] = "monthly"
            elif source == "legulegu_hsi":
                entry["pe"] = lg.fetch_hsi_pe(code)
                entry["frequency"] = "monthly"
            # PB：主源优先，失败自动兜底（蛋卷 → factsheet → 乐咕），
            # 海外 runner 网络波动时尽量拿到数据
            if market != "gold":
                pb_rows, pb_used = fetchers.fetch_pb(
                    code, market, item.get("pb_source"), lg)
                entry["pb"] = pb_rows
                entry["pb_source_used"] = pb_used
                if pb_rows:
                    configured = item.get("pb_source") or "legulegu"
                    if pb_used != configured:
                        log.warning("%s PB 主源 %s 无数据，已兜底到 %s（%d 行）",
                                    code, configured, pb_used, len(pb_rows))
                    else:
                        log.info("%s PB 走 %s（%d 行）", code, pb_used, len(pb_rows))
        except Exception as e:  # 单个标的失败不影响整体
            log.exception("%s 抓取异常: %s", code, e)
        if not entry["pe"] and not entry["pb"] and not entry.get("price_series"):
            failed.append(code)
            log.error("%s 抓取完全失败", code)
        raw[code] = entry
    return raw, failed


def _composite_eval(pe_eval: dict, pb_eval: dict, bands: list) -> tuple:
    """综合分位：PE/PB 分位等权均值（仅纳入分级有效者，避免单点快照拉偏）"""
    vals = [ev["percentile"] for ev in (pe_eval, pb_eval)
            if ev["percentile"] is not None and ev["band"] != "unknown"]
    if not vals:
        return None, "unknown"
    pct = round(sum(vals) / len(vals), 1)
    return pct, pct_mod.band_of(pct, bands)


def compute_records(cfg: dict, raw: dict, tx: dict) -> list:
    """分位计算 + 组装报告记录"""
    pcfg = cfg.get("percentile", {})
    window = pcfg.get("window_years", 10)
    bands = pcfg.get("bands", [20, 70, 90])
    min_samples = pcfg.get("min_samples", 30)
    records = []
    for code, entry in raw.items():
        meta = entry["meta"]
        rec = {
            "code": code, "name": meta["name"], "market": meta["market"],
            "category": meta.get("category", "宽基"),
            "frequency": entry.get("frequency", "daily"),
            "pe_fallback": entry.get("pe_fallback"),
        }
        if meta["market"] == "gold":
            # 黄金：只有价格分位，无 PE/PB 概念
            ev = pct_mod.evaluate(entry.get("price_series") or [], "price",
                                  window, bands)
            rec.update({
                "price": ev["value"], "price_percentile": ev["percentile"],
                "price_band": ev["band"], "price_samples": ev["sample_count"],
                "pe_value": None, "pe_percentile": None, "pe_band": "unknown",
                "pe_samples": 0,
                "pb_value": None, "pb_percentile": None, "pb_band": "unknown",
                "pb_samples": 0,
                "comp_percentile": None, "comp_band": "unknown",
            })
            # 日涨跌取序列尾部两日收盘价
            ps = entry.get("price_series") or []
            if len(ps) >= 2 and ps[-2]["price"]:
                rec["change_pct"] = round(
                    (ps[-1]["price"] - ps[-2]["price"]) / ps[-2]["price"] * 100, 2)
            else:
                rec["change_pct"] = None
            records.append(rec)
            continue
        pe_key = _pe_key_of(entry["pe"])
        pe_eval = pct_mod.evaluate(entry["pe"], pe_key, window, bands)
        pb_eval = pct_mod.evaluate(entry["pb"], _pb_key_of(entry["pb"]),
                                   window, bands)
        if pe_eval["sample_count"] < min_samples:
            log.warning("%s PE 窗口样本仅 %d 个，标注数据不足",
                        code, pe_eval["sample_count"])
            pe_eval["band"] = "unknown"
            pe_eval["percentile"] = None
        if pb_eval["sample_count"] < min_samples:
            log.warning("%s PB 窗口样本仅 %d 个，标注数据不足",
                        code, pb_eval["sample_count"])
            pb_eval["band"] = "unknown"
            pb_eval["percentile"] = None
        comp_pct, comp_band = _composite_eval(pe_eval, pb_eval, bands)
        tx_sym = fetchers.tencent_symbol(code, meta["market"])
        quote = tx.get(tx_sym, {})
        price, chg = quote.get("price"), quote.get("change_pct")
        # 腾讯无行情的标的（中证 H/9 系列等）改用中证官网返回的收盘价兜底，
        # 不再依赖东方财富行情接口
        if price is None:
            closes = sorted(
                ((str(r["date"]), r["close"]) for r in (entry["pe"] or [])
                 if isinstance(r.get("close"), (int, float))),
                key=lambda x: x[0])
            if closes:
                price = closes[-1][1]
                if len(closes) >= 2 and closes[-2][1]:
                    chg = round((closes[-1][1] / closes[-2][1] - 1) * 100, 2)
        rec.update({
            "pe_value": pe_eval["value"], "pe_date": pe_eval["value_date"],
            "pe_percentile": pe_eval["percentile"], "pe_band": pe_eval["band"],
            "pe_band_cn": BAND_LABELS[pe_eval["band"]],
            "pe_samples": pe_eval["sample_count"],
            "pb_value": pb_eval["value"], "pb_date": pb_eval["value_date"],
            "pb_percentile": pb_eval["percentile"], "pb_band": pb_eval["band"],
            "pb_band_cn": BAND_LABELS[pb_eval["band"]],
            "pb_samples": pb_eval["sample_count"],
            "comp_percentile": comp_pct, "comp_band": comp_band,
            "comp_band_cn": BAND_LABELS[comp_band],
            "price": price,
            "change_pct": chg,
        })
        records.append(rec)
    return records


def save_series_to_db(conn, raw: dict):
    """把本期抓到的全历史序列写入 SQLite（前端图的数据源）"""
    for code, entry in raw.items():
        if entry.get("pe"):
            key = _pe_key_of(entry["pe"])
            db.save_series(conn, code, "pe",
                           [{"date": r["date"], "value": r[key]} for r in entry["pe"]
                            if isinstance(r.get(key), (int, float)) and r[key] > 0])
        if entry.get("pb"):
            key = _pb_key_of(entry["pb"])
            db.save_series(conn, code, "pb",
                           [{"date": r["date"], "value": r[key]} for r in entry["pb"]
                            if isinstance(r.get(key), (int, float)) and r[key] > 0])
        if entry.get("price_series"):
            # 注意字段名转换：fetchers 返回 price，db 层统一用 value
            db.save_series(conn, code, "price",
                           [{"date": r["date"], "value": r["price"]}
                            for r in entry["price_series"]
                            if r.get("price") is not None])


def _data_source() -> str:
    """数据来源标记：GitHub Actions 运行=正式(prod)，本地运行=测试(test)；
    其他 CI（如 Gitee Go）可用 VALPULSE_SOURCE=prod 显式标记为正式"""
    return os.environ.get("VALPULSE_SOURCE") or (
        "prod" if os.environ.get("GITHUB_ACTIONS") == "true" else "test")


def _run() -> int:
    cfg = load_config()
    window = cfg.get("percentile", {}).get("window_years", 10)
    conn = db.connect()
    db.init_db(conn)

    today = date.today()
    report_date = today.isoformat()
    source = _data_source()
    log.info("数据来源标记：%s", source)

    log.info("开始抓取数据")
    raw, failed = fetch_all(cfg)

    # 黄金价格与库内历史合并：当日抓取失败或只取到部分区间时，保留既有历史，
    # 避免分位因数据缺口被拉偏
    hist = db.load_series_all(conn)
    for code, entry in raw.items():
        if entry["meta"]["market"] != "gold":
            continue
        merged = {d: v for d, v in hist.get(code, {}).get("price", [])}
        for r in entry.get("price_series") or []:
            merged[r["date"]] = r["price"]
        entry["price_series"] = [{"date": d, "price": v}
                                 for d, v in sorted(merged.items())]
        if merged and code in failed:
            failed.remove(code)
            log.warning("%s 当日抓取失败，已用库内 %d 条历史价续用", code, len(merged))

    tx_map = {}
    for item in all_indexes(cfg):
        if item["market"] == "gold":
            continue  # 黄金涨跌由价格序列计算
        sym = fetchers.tencent_symbol(item["code"], item["market"])
        tx_map[sym] = item["code"]
    # 额外查持仓场内 ETF 的实时价（512 开头=沪市 ETF：sh512660），供盯盘提示显示净值
    hcfg = cfg.get("holdings") or {}
    if isinstance(hcfg, dict):
        for items in hcfg.values():
            for h in items:
                etf = h.get("etf")
                if etf:
                    tx_map[("sh" if etf.startswith("5") else "sz") + etf] = etf
    tx = fetchers.fetch_tencent(tx_map)
    log.info("腾讯行情获取 %d 条", len(tx))

    # 腾讯未覆盖的标的（跨境指数、中证 H 系列如 H30184）用东方财富兜底价格
    em_map = {}
    for item in all_indexes(cfg):
        if item["market"] == "gold":
            continue
        sym = fetchers.tencent_symbol(item["code"], item["market"])
        if sym in tx:
            continue
        esym = fetchers.eastmoney_symbol(item["code"], item["market"])
        if esym:
            em_map[esym] = (item["code"], item["market"])
    if em_map:
        em = fetchers.fetch_eastmoney({k: v[0] for k, v in em_map.items()})
        for esym, (code, market) in em_map.items():
            if esym in em:
                tx[fetchers.tencent_symbol(code, market)] = em[esym]
        log.info("东财兜底行情 %d 条", len(em))

    records = compute_records(cfg, raw, tx)
    log.info("分位计算完成：%d 个标的，失败 %d 个", len(records), len(failed))

    save_series_to_db(conn, raw)
    db.save_snapshot(conn, report_date, records, source=source)
    db.export_web_data(conn, REPORT_DIR)

    by_code = {r["code"]: r for r in records}
    holdings = holdings_of(cfg, by_code)
    # 注入场内 ETF 实时价，供盯盘提示显示净值
    for h in holdings:
        etf = h.get("etf")
        if etf:
            sym = ("sh" if etf.startswith("5") else "sz") + etf
            quote = tx.get(sym) or {}
            h["etf_price"] = quote.get("price")
    port_temp = portfolio_temperature(holdings)
    mkt_temp = market_temperature(records, cfg.get("broad_indexes", []))
    default_view = source  # 下拉框默认=运行环境：本地=test，远程=prod
    render_dashboard(REPORT_DIR, report_date, holdings, window, default_view)
    log.info("看板已生成: %s", REPORT_DIR / "index.html")

    title = f"ValPulse 估值日报 {report_date}"
    content = build_summary(records, holdings, port_temp, mkt_temp,
                            os.environ.get("REPORT_URL") or None)
    if failed:
        content += (f'<p style="color:#c62828">注意：{len(failed)} 个标的'
                    f"抓取失败：{'、'.join(failed)}</p>")
    push_summary(title, content)
    return 0


def render_only() -> int:
    """仅渲染：不抓取、不推送，用库内现有数据导出前端 JSON 并生成看板。

    供「取数在别处完成、本机只负责渲染」的环境使用（如 GitHub render-deploy
    流水线拉取 Gitee Go 回推的数据库后渲染部署 Pages）。
    """
    cfg = load_config()
    window = cfg.get("percentile", {}).get("window_years", 10)
    conn = db.connect()
    db.init_db(conn)
    db.export_web_data(conn, REPORT_DIR)

    snaps = db.load_snapshots(conn)
    dates = {s["date"] for s in snaps}
    latest = max(dates) if dates else date.today().isoformat()
    # 持仓卡片只需 code/name/market 等元信息，直接用最新一期快照充当记录
    by_code = {s["code"]: s for s in snaps if s["date"] == latest}
    holdings = holdings_of(cfg, by_code)
    render_dashboard(REPORT_DIR, latest, holdings, window, _data_source())
    log.info("渲染完成：%d 期快照，最新 %s，持仓 %d 只",
             len(dates), latest, len(holdings))
    return 0


def run() -> int:
    """入口：整体失败时发告警邮件（Actions 环境附运行日志链接）"""
    try:
        return _run()
    except Exception:
        log.exception("流水线整体失败")
        try:
            run_url = os.environ.get("RUN_URL")
            detail = f'<p><a href="{run_url}">查看运行日志</a></p>' if run_url else ""
            push_summary(f"ValPulse 运行失败 {date.today().isoformat()}",
                         f"<p>本周流水线执行失败，请检查 GitHub Actions 日志。</p>{detail}")
        except Exception:
            log.exception("告警邮件发送失败")
        return 1


if __name__ == "__main__":
    if "--render-only" in sys.argv:
        sys.exit(render_only())
    sys.exit(run())
