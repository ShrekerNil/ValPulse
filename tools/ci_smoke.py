# -*- coding: utf-8 -*-
"""数据源连通性冒烟测试（用于 Gitee Go / 其他 CI 环境验证）。

只拉取和统计，不写数据库、不生成日报、不发邮件。
验证 ValPulse 实际依赖的源：中证官网 PE、乐咕 PE/PB、蛋卷 PB、
中证 factsheet PDF、腾讯行情。

用法：
    python tools/ci_smoke.py
    python tools/ci_smoke.py --timeout 120 --json-out reports/ci_smoke.json

退出码：0=至少一个源成功；1=全部失败；2=--strict 且存在失败项。
"""
import argparse
import json
import platform
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import fetchers  # noqa: E402


def run_csi_pe() -> str:
    rows = fetchers.fetch_csi_pe("000510.CSI")
    if not rows:
        raise RuntimeError("返回 0 行")
    return f"{len(rows)} 行，最新 {rows[-1]['date']}，PE={rows[-1]['pe']}"


def run_legulegu_pe() -> str:
    lg = fetchers.LeguleguClient(interval=0)
    rows = lg.fetch_pe("000300.SH")
    if not rows:
        raise RuntimeError("返回 0 行")
    return f"{len(rows)} 行，最新 {rows[-1]['date']}，加权PE(TTM)={rows[-1].get('addTtmPe')}"


def run_legulegu_pb() -> str:
    lg = fetchers.LeguleguClient(interval=0)
    rows = lg.fetch_pb("000300.SH")
    if not rows:
        raise RuntimeError("返回 0 行")
    return f"{len(rows)} 行，最新 {rows[-1]['date']}，加权PB={rows[-1].get('addPb')}"


def run_danjuan_pb() -> str:
    symbol = fetchers.danjuan_symbol("399975.SZ")
    rows = fetchers.fetch_danjuan_pb("399975.SZ")
    if not rows:
        raise RuntimeError(f"返回 0 行（蛋卷代码 {symbol}）")
    return f"{len(rows)} 行（{symbol}），最新 {rows[-1]['date']}，PB={rows[-1].get('pb')}"


def run_factsheet_pb() -> str:
    row = fetchers.fetch_csi_factsheet_pb("000510.CSI")
    if not row or not row.get("pb"):
        raise RuntimeError(f"未拿到 PB：{row}")
    return f"日期 {row.get('date')}，PB={row['pb']}"


def run_tencent() -> str:
    quotes = fetchers.fetch_tencent({"sh000300": "沪深300"})
    if not quotes:
        raise RuntimeError("返回空")
    q = quotes["sh000300"]
    return f"沪深300 价格={q.get('price')}，涨跌幅={q.get('change_pct')}%"


CHECKS = [
    ("csi_pe", "中证官网-A500 市盈率", run_csi_pe),
    ("legulegu_pe", "乐咕-沪深300 市盈率", run_legulegu_pe),
    ("legulegu_pb", "乐咕-沪深300 市净率", run_legulegu_pb),
    ("danjuan_pb", "蛋卷-证券公司 市净率", run_danjuan_pb),
    ("factsheet_pb", "中证 factsheet-A500 市净率", run_factsheet_pb),
    ("tencent", "腾讯-沪深300 行情", run_tencent),
]


def run_one(key, label, func, timeout: int) -> dict:
    started = time.monotonic()
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            detail = pool.submit(func).result(timeout=timeout)
        return {"key": key, "label": label, "ok": True, "detail": detail,
                "error": None, "seconds": round(time.monotonic() - started, 1)}
    except Exception as exc:  # noqa: BLE001 - 冒烟需要记录任何异常
        return {"key": key, "label": label, "ok": False, "detail": None,
                "error": f"{type(exc).__name__}: {str(exc).strip()[:200]}",
                "seconds": round(time.monotonic() - started, 1)}


def main() -> int:
    parser = argparse.ArgumentParser(description="ValPulse 数据源连通性冒烟测试")
    parser.add_argument("--timeout", type=int, default=120, help="单个数据源超时秒数")
    parser.add_argument("--json-out", type=Path, default=None, help="结果写入 JSON 文件")
    parser.add_argument("--strict", action="store_true", help="任一失败即返回非零")
    args = parser.parse_args()

    started_at = datetime.now().astimezone()
    print(f"运行环境：{platform.platform()}")
    print(f"Python：{sys.version.split()[0]}")
    print(f"开始时间：{started_at.isoformat(timespec='seconds')}")
    print("说明：只验证远程能否取到数据，不代表指标计算正确")
    print("-" * 78)

    results = []
    for key, label, func in CHECKS:
        print(f"[进行中] {label} ...", flush=True)
        result = run_one(key, label, func, args.timeout)
        results.append(result)
        if result["ok"]:
            print(f"[成功] {label} | {result['detail']} | {result['seconds']}s")
        else:
            print(f"[失败] {label} | {result['error']} | {result['seconds']}s")

    succeeded = [r for r in results if r["ok"]]
    failed = [r for r in results if not r["ok"]]
    print("-" * 78)
    print(f"结果：成功 {len(succeeded)} 项，失败 {len(failed)} 项，共 {len(results)} 项")
    for item in failed:
        print(f"  失败：{item['label']}：{item['error']}")

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps({
            "generated_at": started_at.isoformat(timespec="seconds"),
            "python": sys.version.split()[0], "platform": platform.platform(),
            "succeeded": len(succeeded), "failed": len(failed), "results": results,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"明细已写入 {args.json_out}")

    if not succeeded:
        return 1
    if args.strict and failed:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
