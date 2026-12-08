# -*- coding: utf-8 -*-
"""日报推送：QQ 邮箱 SMTP（HTML 邮件）

环境变量：
  MAIL_USER  发件 QQ 邮箱地址（如 12345@qq.com）
  MAIL_PASS  QQ 邮箱开启 SMTP 后获得的 16 位授权码（非登录密码）
  MAIL_TO    收件邮箱，缺省同发件人
  REPORT_URL 看板网页地址（可选，附在邮件尾部）
"""
import logging
import os
import re
import smtplib
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr

log = logging.getLogger("valpulse.push")

SMTP_HOST = "smtp.qq.com"
SMTP_PORT = 465  # SSL

# 估值分位配色：低估绿 / 合理蓝 / 偏高橙 / 高估红（与看板一致）
BAND_COLORS = {
    "undervalued": "#00ffaa",
    "fair": "#00d4ff",
    "high": "#ffaa55",
    "over": "#ff4d6d",
    "unknown": "#8899aa",
}

# 定投信号（与 signal.py 口径一致）
SIGNAL_LABELS = {
    "undervalued": ("可加大定投", "#00ffaa"),
    "fair": ("正常定投", "#00d4ff"),
    "high": ("减少定投", "#ffaa55"),
    "over": ("分批止盈", "#ff4d6d"),
    "unknown": ("数据不足", "#8899aa"),
}


def _cell_chg(chg) -> str:
    if not isinstance(chg, (int, float)):
        return "-"
    # A股惯例：涨红跌绿
    color = "#ff7859" if chg > 0 else "#28c940"
    sign = "+" if chg > 0 else ""
    return f'<span style="color:{color}">{sign}{chg:.2f}%</span>'


def _fmt(v, d=2):
    return f"{v:.{d}f}" if isinstance(v, (int, float)) else "-"


def _pct(v):
    return f"{v:.0f}%" if isinstance(v, (int, float)) else "-"


def _center_cell(m) -> str:
    """给 th/td 统一加 text-align:center：邮件端 th 默认居中、td 默认左对齐，
    不齐会导致表头与数据错位。已带 style 的在原样式前追加，否则新增 style。"""
    whole = m.group(0)
    if "text-align" in whole:
        return whole
    if 'style="' in whole:
        return whole.replace('style="', 'style="text-align:center;', 1)
    return whole[:-1] + ' style="text-align:center">'


def build_summary(records: list, holdings: list, port_temp: dict,
                  mkt_temp: dict, report_url: str | None) -> str:
    """生成推送用的 HTML 摘要：持仓模块 + 大盘温度 + 全部指数简表"""
    # 我的持仓（按场内/场外分组展示，场内可带盯盘提示）
    h_rows = []
    last_group = None
    row_i = 0  # 持仓数据行计数（用于隔行底色）
    for h in holdings:
        g = h.get("group") or "持仓"
        if g != last_group:
            if h_rows:  # 非首组前加空行分隔
                h_rows.append('<tr><td colspan="4" style="padding:0"></td></tr>')
            h_rows.append(
                f'<tr style="background:#152433"><td colspan="4" '
                f'style="text-align:center;color:#00d4aa;font-weight:800;font-size:16px;letter-spacing:3px;padding:10px 6px">{g}</td></tr>')
            last_group = g
            row_i = 0  # 每个分组内重新交替底色
        r = h["record"]
        if h.get("is_gold"):
            val = f"金价 {_fmt(r.get('price'))} 元/克 · 价格分位 {_pct(r.get('price_percentile'))}"
            sig, color = "仅价格参考", "#757575"
        else:
            pct = r.get("comp_percentile")
            if pct is None:
                pct = r.get("pe_percentile")
            val = f"综合分位 {_pct(pct)}"
            band = r.get("comp_band") or r.get("pe_band")
            sig, color = SIGNAL_LABELS.get(band, SIGNAL_LABELS["unknown"])
        watch = h.get("watch")
        watch_html = (f'<br><span style="color:#ffb74d;font-size:11px">'
                      f'盯 {watch["metric"]}：<span style="color:#d6e4f0">{watch["rule"]}</span>'
                      f'</span>') if watch and watch.get("metric") and watch.get("rule") else ""
        etf_price = h.get("etf_price")
        netval_html = (f'<br><span style="color:#00d4aa;font-weight:700;font-size:12px">'
                       f'净值 {_fmt(etf_price)}</span>') if etf_price is not None else ""
        h_stripe = "#0d1115" if row_i % 2 == 0 else "#111a24"
        row_i += 1
        h_rows.append(
            f'<tr style="background:{h_stripe}">'
            f"<td>{h['fund']}{' (' + h.get('fund_code','') + ')' if h.get('fund_code') else ''}<br><span style='color:#8899aa;font-size:12px;font-family:'JetBrains Mono',monospace;'>"
                        f"跟踪：{r['name']}{' (' + h.get('index_code','') + ')' if h.get('index_code') else ''}</span>{netval_html}{watch_html}</td>"
            f"<td>{val}</td>"
            f"<td><b style='color:{color}'>{sig}</b></td>"
            f"<td>{_cell_chg(r.get('change_pct'))}</td>"
            "</tr>"
        )
    port_html = (
        f'<p style="font-size:15px">组合估值温度 <b style="font-size:22px;color:#1565c0">'
        f'{port_temp["temperature"]:.0f}℃</b> · {port_temp["band"]} · '
        f'{port_temp["action"]}<br>'
        f'<span style="color:#8899aa;font-size:12px;font-family:"JetBrains Mono",monospace;">{port_temp.get("note", "")}</span></p>'
        if port_temp.get("temperature") is not None else
        '<p style="color:#999">持仓数据不足</p>')
    mkt_html = (
        f'<p style="font-size:15px">大盘温度 <b style="font-size:22px;color:#1565c0">'
        f'{mkt_temp["temperature"]:.0f}℃</b> · {mkt_temp["band"]} · '
        f'{mkt_temp["action"]}<br>'
        f'<span style="color:#8899aa;font-size:12px;font-family:"JetBrains Mono",monospace;">'
        f'基于 {"、".join(mkt_temp.get("based_on", []))} 综合分位（PE/PB 等权）合成</span></p>'
        if mkt_temp.get("temperature") is not None else
        '<p style="color:#999">宽基数据不足</p>')

    # 全部指数简表：按 PE 分位升序、再 PB 分位升序排序（低估在前）；
    # 数据不足（分位为 None）与黄金（无 PE/PB）统一排末尾
    _INF = float("inf")

    def _idx_sort_key(r):
        if r.get("market") == "gold":
            return (1, _INF, _INF)
        pe = r.get("pe_percentile")
        pb = r.get("pb_percentile")
        return (0,
                pe if pe is not None else _INF,
                pb if pb is not None else _INF)

    sorted_records = sorted(records, key=_idx_sort_key)
    rows = []
    for idx, r in enumerate(sorted_records):
        stripe = "#0d1115" if idx % 2 == 0 else "#111a24"
        if r.get("market") == "gold":
            rows.append(
                f'<tr style="background:{stripe}">'
                f"<td>{r['name']}</td>"
                f'<td colspan="5">金价 {_fmt(r.get("price"))} 元/克 · '
                f'价格分位 {_pct(r.get("price_percentile"))}（黄金无 PE/PB）</td>'
                f"<td>{_cell_chg(r.get('change_pct'))}</td>"
                "</tr>"
            )
            continue
        pe_color = BAND_COLORS.get(r.get("pe_band"), "#757575")
        pb_none = r.get("pb_value") is None
        pb_color = "#757575" if pb_none else BAND_COLORS.get(r.get("pb_band"), "#757575")
        comp_band = r.get("comp_band") or r.get("pe_band")
        comp_color = BAND_COLORS.get(comp_band, "#757575")
        rows.append(
            f'<tr style="background:{stripe}">'
            f"<td>{r['name']}</td>"
            f"<td><span style='color:{pe_color};font-weight:600'>{_fmt(r.get('pe_value'))}</span></td>"
            f"<td><span style='color:{pe_color}'>{_pct(r.get('pe_percentile'))}</span></td>"
            f"<td><span style='color:{pb_color};font-weight:600'>{'-' if pb_none else _fmt(r.get('pb_value'))}</span></td>"
            f"<td><span style='color:{pb_color}'>{'-' if pb_none else _pct(r.get('pb_percentile'))}</span></td>"
            f"<td><span style='color:{comp_color};font-weight:700'>{_pct(r.get('comp_percentile'))}</span>"
            f"<br><span style='color:{comp_color};font-size:10px'>{r.get('comp_band_cn', '')}</span></td>"
            f"<td>{_cell_chg(r.get('change_pct'))}</td>"
            "</tr>"
        )
    low = [r["name"] for r in records
           if r.get("comp_percentile") is not None and r["comp_percentile"] < 20]
    high = [r["name"] for r in records
            if r.get("comp_percentile") is not None and r["comp_percentile"] > 70]
    dual = [r["name"] for r in records
            if r.get("pe_percentile") is not None and r["pe_percentile"] < 20
            and r.get("pb_percentile") is not None and r["pb_percentile"] < 20]
    notes = []
    if low:
        notes.append(f"<b style='color:#2e7d32'>综合低估（&lt;20%）</b>：{'、'.join(low)}")
    if high:
        notes.append(f"<b style='color:#c62828'>综合偏高/高估（&gt;70%）</b>：{'、'.join(high)}")
    if dual:
        notes.append(f"<b style='color:#00796b'>PE/PB 双低</b>：{'、'.join(dual)}")
    if not notes:
        notes.append("本周无综合分位低于 20% 或高于 70% 的指数")
    link = (f'<p><a href="{report_url}">查看完整看板'
            f'（走势图 / 历史日期回看）</a></p>') if report_url else ""
    table_head = (
        '<tr style="background:#0d1115;color:#e8f8ff;font-weight:700;">'
        '<th>指数</th><th>PE</th><th>PE分位</th>'
        '<th>PB</th><th>PB分位</th><th>综合</th><th>日涨跌</th></tr>')
    html = (
        '<html><body style="font-family:"JetBrains Mono","Noto Sans CJK SC",sans-serif;font-size:14px;color:#e6f0fa;background:#060b14;line-height:1.6;padding:24px;background-image:linear-gradient(rgba(255,255,255,.02) 1px,transparent 1px),linear-gradient(90deg,rgba(255,255,255,.02) 1px,transparent 1px);background-size:40px 40px;">'
        '<h3 style="font-size:20px;font-weight:700;color:#00d4aa;text-align:center;letter-spacing:4px;border-bottom:2px solid #1a2f3d;padding-bottom:8px;margin:20px 0 10px;">我的持仓</h3>'
        + port_html
        + '<table cellpadding="6" cellspacing="0" border="0" '
          'style="border-collapse:collapse;border-color:#1a2a3a;font-size:12px;background:#0d1115;color:#d0e0f0;width:100%;">'
          '<tr style="background:#0d1115;color:#e8f8ff;font-weight:700;border-bottom:1px solid #1a2a3a;"><th>基金</th><th>估值状态</th>'
          "<th>定投信号</th><th>日涨跌</th></tr>"
        + "".join(h_rows)
        + "</table>"
        '<h3 style="font-size:20px;font-weight:700;color:#00d4aa;text-align:center;letter-spacing:4px;border-bottom:2px solid #1a2f3d;padding-bottom:8px;margin:20px 0 10px;">大盘</h3>'
        + mkt_html
        + '<h3 style="font-size:20px;font-weight:700;color:#00d4aa;text-align:center;letter-spacing:4px;border-bottom:2px solid #1a2f3d;padding-bottom:8px;margin:20px 0 10px;">全部指数</h3>'
          '<table cellpadding="6" cellspacing="0" border="0" '
          'style="border-collapse:collapse;border-color:#1a2a3a;font-size:12px;background:#0d1115;color:#d0e0f0;width:100%;">'
        + table_head + "".join(rows) + "</table>"
        + f"<p>{'<br>'.join(notes)}</p>"
        + link
        + '<p style="color:#7ab0cc;font-size:12px;font-family:"JetBrains Mono",monospace;">分位基于近10年历史；'
          "综合分位为 PE/PB 分位等权；"
          "「无PB数据」为数据源不提供该指标，非系统缺数；"
          "定投信号为规则化提示，不构成投资建议</p>"
        '</body></html>'
    )
    # 表头与数据统一居中，避免标题居中而数据左/右对齐导致错位
    return re.sub(r'<t[hd]\b[^>]*>', _center_cell, html)


def push_summary(title: str, content: str) -> bool:
    """通过 QQ 邮箱 SMTP 发送 HTML 邮件；未配置账号时跳过并告警"""
    user = os.environ.get("MAIL_USER")
    passwd = os.environ.get("MAIL_PASS")
    to = os.environ.get("MAIL_TO") or user
    if not (user and passwd):
        log.warning("未配置 MAIL_USER/MAIL_PASS，跳过邮件推送")
        return False
    msg = MIMEText(content, "html", "utf-8")
    msg["Subject"] = Header(title, "utf-8")
    msg["From"] = formataddr(("ValPulse", user))
    msg["To"] = to
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30) as smtp:
            smtp.login(user, passwd)
            smtp.sendmail(user, [to], msg.as_string())
        log.info("邮件推送成功 -> %s", to)
        return True
    except (smtplib.SMTPException, OSError) as e:
        log.warning("邮件推送失败: %s", e)
    return False
