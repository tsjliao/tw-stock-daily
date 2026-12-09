#!/usr/bin/env python3
"""
抓取每日台股盤後與美股/匯率公開資料：
1. 台股加權指數 (TWSE) & 櫃買指數 OTC (Yahoo Finance ^TWOII)
2. 三大法人買賣超 (TWSE)
3. 外資期貨未平倉：大台 TX / 小台 MTX / 微台 TMF (TAIFEX OpenAPI)
4. 融資融券餘額與單日增減 (TWSE MI_MARGN)
5. 美股四大指數 (DJI, S&P 500, NASDAQ, SOX)、台積電 ADR (TSM)、美元兌台幣 (TWD=X)

輸出至專案根目錄的 data.json 與 data.js，並保留最近 30 個交易日紀錄。
純 Python 標準庫實作，不需額外安裝套件。
"""

import json
import ssl
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

TW_TZ = timezone(timedelta(hours=8))
ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT_DIR / "data.json"
DATA_JS_FILE = ROOT_DIR / "data.js"

TWSE_INDEX_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?response=json&type=IND"
TWSE_INSTITUTIONAL_URL = "https://www.twse.com.tw/rwd/zh/fund/BFI82U?response=json"
TWSE_MARGIN_URL = "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?response=json&selectType=MS"
TAIFEX_FUTURES_URL = "https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate"
TAIFEX_MIS_URL = "https://mis.taifex.com.tw/futures/api/getQuoteList"
TPEX_INDEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_index"
YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=10d&interval=1d"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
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
                change = round(sign * parse_number(row[3]), 2)
                change_pct = round(sign * parse_number(row[4]), 2)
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
        elif "外資及陸資" in name or "外資自營商" in name:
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


def fetch_margin() -> dict:
    data = fetch_json(TWSE_MARGIN_URL)
    if data.get("stat") != "OK":
        raise RuntimeError(f"TWSE MI_MARGN 回傳異常: {data.get('stat')}")

    date_str = format_date(data.get("date", ""))
    margin_balance_b = 0.0
    margin_change_b = 0.0
    short_balance = 0
    short_change = 0

    for row in data.get("tables", [{}])[0].get("data", []):
        if not row or len(row) < 6:
            continue
        name = str(row[0])
        prev_val = parse_number(row[4])
        curr_val = parse_number(row[5])
        if "融資金額" in name:
            # 單位為仟元 -> 轉億元 (/ 1e5)
            margin_balance_b = round(curr_val / 1e5, 2)
            margin_change_b = round((curr_val - prev_val) / 1e5, 2)
        elif "融券(交易單位)" in name:
            short_balance = int(curr_val)
            short_change = int(curr_val - prev_val)

    return {
        "date": date_str,
        "margin_balance": margin_balance_b,
        "margin_change": margin_change_b,
        "short_balance": short_balance,
        "short_change": short_change,
    }


def fetch_taifex_foreign_all() -> dict:
    rows = fetch_json(TAIFEX_FUTURES_URL)
    mapping = {
        "臺股期貨": "tx",
        "小型臺指期貨": "mtx",
        "微型臺指期貨": "tmf",
    }
    result = {}
    for row in rows:
        contract = str(row.get("ContractCode", "")).strip()
        item = str(row.get("Item", "")).strip()
        if contract in mapping and "外資" in item:
            key = mapping[contract]
            result[key] = {
                "date": format_date(row.get("Date", "")),
                "trading_net": int(parse_number(row.get("TradingVolume(Net)", 0))),
                "oi_long": int(parse_number(row.get("OpenInterest(Long)", 0))),
                "oi_short": int(parse_number(row.get("OpenInterest(Short)", 0))),
                "oi_net": int(parse_number(row.get("OpenInterest(Net)", 0))),
            }
    if "tx" not in result:
        raise RuntimeError("在 TAIFEX OpenAPI 找不到外資臺股期貨資料")
    return result


def fetch_night_futures() -> dict:
    """透過期交所 MIS API (MarketType=1) 抓取最新收盤的大台/小台/微台夜盤行情。"""
    targets = [("tx", "TXF"), ("mtx", "MXF"), ("tmf", "TMF")]
    ctx = ssl.create_default_context()
    result = {}
    for key, cid in targets:
        payload = json.dumps({
            "MarketType": "1",
            "SymbolType": "F",
            "KindID": "1",
            "CID": cid,
            "ExpireMonth": "",
            "RowSize": "全部",
            "PageNo": "",
            "SortColumn": "",
            "AscDesc": "A",
        }, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            TAIFEX_MIS_URL,
            data=payload,
            headers={**HEADERS, "Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20, context=ctx) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        quotes = data.get("RtData", {}).get("QuoteList", [])
        for q in quotes:
            last_str = str(q.get("CLastPrice", "")).strip()
            if last_str:
                open_date_str = format_date(q.get("CDate", ""))
                try:
                    d_open = datetime.strptime(open_date_str, "%Y-%m-%d")
                    d_close = d_open + timedelta(days=1)
                    session_range = f"{d_open.strftime('%m/%d')} 15:00~{d_close.strftime('%m/%d')} 05:00"
                except Exception:
                    session_range = open_date_str
                result[key] = {
                    "date": open_date_str,
                    "session_range": session_range,
                    "close": int(round(parse_number(last_str))),
                    "change": int(round(parse_number(q.get("CDiff", 0)))),
                    "change_pct": round(parse_number(q.get("CDiffRate", 0)), 2),
                }
                break
    return result


def fetch_otc() -> dict:
    rows = fetch_json(TPEX_INDEX_URL)
    if not rows:
        raise RuntimeError("TPEx OpenAPI 無資料")
    last = rows[-1]
    close_price = parse_number(last.get("Close", 0))
    change = parse_number(last.get("Change", 0))
    prev_close = close_price - change
    change_pct = round((change / prev_close) * 100, 2) if prev_close else 0.0
    return {
        "date": format_date(last.get("Date", "")),
        "close": round(close_price, 2),
        "change": round(change, 2),
        "change_pct": change_pct,
    }


def fetch_yahoo_quote(symbol: str, digits: int = 2) -> dict:
    encoded = urllib.parse.quote(symbol, safe="")
    url = YAHOO_CHART_URL.format(symbol=encoded)
    data = fetch_json(url)
    res = data["chart"]["result"][0]
    timestamps = res.get("timestamp", [])
    closes = res["indicators"]["quote"][0].get("close", [])

    valid = [(ts, c) for ts, c in zip(timestamps, closes) if c is not None]
    if not valid:
        raise RuntimeError(f"Yahoo Finance 找不到 {symbol} 收盤資料")

    last_ts, last_close = valid[-1]
    prev_close = valid[-2][1] if len(valid) >= 2 else res["meta"].get("chartPreviousClose", last_close)

    change = round(last_close - prev_close, digits)
    change_pct = round((change / prev_close) * 100, 2) if prev_close else 0.0
    date_str = datetime.fromtimestamp(last_ts, tz=TW_TZ).strftime("%Y-%m-%d")

    return {
        "symbol": symbol,
        "date": date_str,
        "close": round(last_close, digits),
        "change": change,
        "change_pct": change_pct,
    }


def load_existing() -> dict:
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"updated_at": "", "latest": {}, "history": []}


def compute_oi_change(curr: dict, history: list[dict], key: str) -> dict:
    prev_oi_net = None
    for entry in history:
        if key == "tx":
            entry_fut = entry.get("futures", {})
        else:
            entry_fut = entry.get("futures_extra", {}).get(key, {})
        if entry_fut.get("date") and entry_fut.get("date") != curr["date"]:
            prev_oi_net = entry_fut.get("oi_net")
            break

    if prev_oi_net is not None:
        curr["oi_net_change"] = curr["oi_net"] - int(prev_oi_net)
        curr["oi_change_source"] = "vs_prev_day"
    else:
        curr["oi_net_change"] = curr["trading_net"]
        curr["oi_change_source"] = "trading_net_fallback"
    return curr


def main() -> None:
    existing = load_existing()
    history: list[dict] = existing.get("history", [])
    prev_latest: dict = existing.get("latest", {})

    taiex = fetch_taiex()
    institutional = fetch_institutional()

    try:
        margin = fetch_margin()
    except Exception as e:
        print(f"融資融券抓取失敗，沿用舊資料: {e}")
        margin = prev_latest.get("margin", {})

    fut_all = fetch_taifex_foreign_all()
    futures_tx = compute_oi_change(fut_all["tx"], history, "tx")
    futures_extra = {}
    for k in ("mtx", "tmf"):
        if k in fut_all:
            futures_extra[k] = compute_oi_change(fut_all[k], history, k)

    # 三大台指期夜盤 (大台/小台/微台，清晨 05:00 收盤)
    try:
        night_futures = fetch_night_futures()
    except Exception as e:
        print(f"三大期貨夜盤抓取失敗，沿用舊資料: {e}")
        night_futures = prev_latest.get("night_futures", {})

    # 櫃買指數 (OTC)
    try:
        otc = fetch_otc()
    except Exception as e:
        print(f"櫃買指數抓取失敗，沿用舊資料: {e}")
        otc = prev_latest.get("otc", {})

    # 美股四大指數 + 台積電 ADR + 美元兌台幣
    global_targets = [
        ("dji", "^DJI", 2),
        ("sp500", "^GSPC", 2),
        ("nasdaq", "^IXIC", 2),
        ("sox", "^SOX", 2),
        ("tsm", "TSM", 2),
        ("hnhpf", "HNHPF", 2),
        ("asx", "ASX", 2),
        ("usdtwd", "TWD=X", 3),
    ]
    global_data = dict(prev_latest.get("global", {}))
    for key, sym, digits in global_targets:
        try:
            global_data[key] = fetch_yahoo_quote(sym, digits=digits)
        except Exception as e:
            print(f"{sym} 抓取失敗，沿用舊資料: {e}")

    record_date = taiex["date"]
    latest = {
        "date": record_date,
        "taiex": taiex,
        "otc": otc,
        "night_futures": night_futures,
        "institutional": institutional,
        "margin": margin,
        "futures": futures_tx,
        "futures_extra": futures_extra,
        "global": global_data,
    }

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
