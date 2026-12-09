#!/usr/bin/env python3
"""
抓取台灣證券交易所 (TWSE) 與台灣期貨交易所 (TAIFEX) 每日盤後公開資料：
1. 台股加權股價指數 (收盤、漲跌點數、漲跌幅)
2. 三大法人買賣超 (外資、投信、自營商、合計，單位：億元)
3. 外資台指期 (大台 TX) 未平倉淨口數與單日增減

輸出至專案根目錄的 data.json，並保留最近 30 個交易日紀錄。
純 Python 標準庫實作，不需額外安裝套件。
"""

import json
import re
import ssl
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

TW_TZ = timezone(timedelta(hours=8))
ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT_DIR / "data.json"
DATA_JS_FILE = ROOT_DIR / "data.js"

TWSE_INDEX_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?response=json&type=IND"
TWSE_INSTITUTIONAL_URL = "https://www.twse.com.tw/rwd/zh/fund/BFI82U?response=json"
TAIFEX_FUTURES_URL = "https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; TWStockDailyBot/1.0)"
}


def fetch_json(url: str) -> dict | list:
    req = urllib.request.Request(url, headers=HEADERS)
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=20, context=ctx) as resp:
        raw = resp.read().decode("utf-8")
    return json.loads(raw)


def parse_number(value: str) -> float:
    cleaned = str(value).replace(",", "").strip()
    return float(cleaned) if cleaned else 0.0


def format_date(yyyymmdd: str) -> str:
    s = str(yyyymmdd).strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s


def fetch_taiex() -> dict:
    data = fetch_json(TWSE_INDEX_URL)
    if data.get("stat") != "OK":
        raise RuntimeError(f"TWSE MI_INDEX 回傳異常: {data.get('stat')}")

    date_str = format_date(data.get("date", ""))
    for table in data.get("tables", []):
        for row in table.get("data", []):
            if row and "發行量加權股價指數" in str(row[0]):
                close_price = parse_number(row[1])
                sign_html = str(row[2])
                sign = -1 if "-" in sign_html else 1
                change_abs = parse_number(row[3])
                change = round(sign * change_abs, 2)
                pct_abs = parse_number(row[4])
                change_pct = round(sign * pct_abs, 2)
                return {
                    "date": date_str,
                    "close": close_price,
                    "change": change,
                    "change_pct": change_pct,
                }
    raise RuntimeError("在 TWSE MI_INDEX 找不到發行量加權股價指數")


def fetch_institutional() -> dict:
    data = fetch_json(TWSE_INSTITUTIONAL_URL)
    if data.get("stat") != "OK":
        raise RuntimeError(f"TWSE BFI82U 回傳異常: {data.get('stat')}")

    date_str = format_date(data.get("date", ""))
    dealer_self = 0.0
    dealer_hedge = 0.0
    trust = 0.0
    foreign = 0.0
    total = 0.0

    for row in data.get("data", []):
        if not row or len(row) < 4:
            continue
        name = str(row[0])
        net_ntd = parse_number(row[3])
        if "自營商(自行買賣)" in name:
            dealer_self = net_ntd
        elif "自營商(避險)" in name:
            dealer_hedge = net_ntd
        elif "投信" in name:
            trust = net_ntd
        elif "外資及陸資" in name:
            foreign += net_ntd
        elif "外資自營商" in name:
            foreign += net_ntd
        elif "合計" in name:
            total = net_ntd

    to_billion = lambda v: round(v / 1e8, 2)
    return {
        "date": date_str,
        "foreign": to_billion(foreign),
        "trust": to_billion(trust),
        "dealer": to_billion(dealer_self + dealer_hedge),
        "total": to_billion(total),
    }


def fetch_taifex_tx_foreign() -> dict:
    rows = fetch_json(TAIFEX_FUTURES_URL)
    for row in rows:
        contract = str(row.get("ContractCode", "")).strip()
        item = str(row.get("Item", "")).strip()
        if contract == "臺股期貨" and "外資" in item:
            return {
                "date": format_date(row.get("Date", "")),
                "trading_net": int(parse_number(row.get("TradingVolume(Net)", 0))),
                "oi_long": int(parse_number(row.get("OpenInterest(Long)", 0))),
                "oi_short": int(parse_number(row.get("OpenInterest(Short)", 0))),
                "oi_net": int(parse_number(row.get("OpenInterest(Net)", 0))),
            }
    raise RuntimeError("在 TAIFEX OpenAPI 找不到外資臺股期貨資料")


def load_existing() -> dict:
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"updated_at": "", "latest": {}, "history": []}


def main() -> None:
    existing = load_existing()
    history: list[dict] = existing.get("history", [])

    taiex = fetch_taiex()
    institutional = fetch_institutional()
    futures = fetch_taifex_tx_foreign()

    # 計算外資台指期未平倉淨口數「單日增減」：
    # 優先與 history 中前一個不同日期的未平倉淨口數相減；若無前日紀錄則先以當日交易淨口數作為參考。
    prev_oi_net = None
    for entry in history:
        entry_fut = entry.get("futures", {})
        if entry_fut.get("date") and entry_fut.get("date") != futures["date"]:
            prev_oi_net = entry_fut.get("oi_net")
            break

    if prev_oi_net is not None:
        futures["oi_net_change"] = futures["oi_net"] - int(prev_oi_net)
        futures["oi_change_source"] = "vs_prev_day"
    else:
        futures["oi_net_change"] = futures["trading_net"]
        futures["oi_change_source"] = "trading_net_fallback"

    record_date = taiex["date"]
    latest = {
        "date": record_date,
        "taiex": taiex,
        "institutional": institutional,
        "futures": futures,
    }

    # 更新 history（同日期覆蓋，依日期新到舊排序，最多留 30 筆）
    history = [h for h in history if h.get("date") != record_date]
    history.insert(0, latest)
    history.sort(key=lambda x: x.get("date", ""), reverse=True)
    history = history[:30]

    output = {
        "updated_at": datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S (UTC+8)"),
        "latest": latest,
        "history": history,
    }

    json_text = json.dumps(output, ensure_ascii=False, indent=2)
    DATA_FILE.write_text(json_text + "\n", encoding="utf-8")
    DATA_JS_FILE.write_text(f"window.TW_STOCK_DATA = {json_text};\n", encoding="utf-8")
    print(f"成功更新 {DATA_FILE} 與 {DATA_JS_FILE}，資料日期: {record_date}")


if __name__ == "__main__":
    main()
