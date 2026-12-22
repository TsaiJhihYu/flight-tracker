#!/usr/bin/env python3
"""
日本機票自動查價腳本（桃園 TPE / 高雄 KHH 出發）

用法：
  1. 到 https://apify.com 註冊（有每月免費額度），在 Settings > Integrations 複製 API token
  2. 設定環境變數：  export APIFY_TOKEN="你的token"
     （選用）手機推播： export NTFY_TOPIC="自己取一個難猜的名稱"，手機裝 ntfy app 訂閱同一個名稱
  3. 修改下方 WATCH 清單，然後執行：  python3 flight_watch.py
  4. 定時執行：
       macOS / Linux：crontab -e 加一行  0 9 * * * /usr/bin/python3 /路徑/flight_watch.py
       Windows：用「工作排程器」每天執行 python flight_watch.py

資料來源是 Apify 上的第三方 Actor（kuezi/flight-offers-api，背後是 Google Flights），
按次計費，一次查詢約 0.01 美元以內。Amadeus 免費 API 已在 2026 年 7 月停用，所以不用它。
回傳格式我沒有實際測過，若解析不到價格，請把 "RAW:" 那行印出的內容貼給我調整。
"""
import csv, json, os, sys, urllib.request, urllib.error
from datetime import datetime

# 要追蹤的航線：(出發, 目的地, 去程日期, 回程日期)
# 回程日期填 None = 單程；填日期 = 來回，價格是「來回總價」
WATCH = [
    ("TPE", "KIX", "2027-03-20", "2027-03-25"),  # 來回
    ("TPE", "KIX", "2027-03-20", None),          # 單程
    ("KHH", "OKA", "2027-03-20", "2027-03-24"),
    ("KHH", "FUK", "2027-03-20", "2027-03-25"),
]
# 每次查價都會記錄。比上次便宜超過這個百分比時才推播；設 0 = 不推播
DROP_ALERT_PCT = 10

ACTOR = "kuezi~flight-offers-api"
ADULTS = 2    # 成人人數
CHILDREN = 1  # 小孩人數（2～11 歲）。價格是全部人的總價
LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "price_log.csv")
TOKEN = os.environ.get("APIFY_TOKEN")
NTFY = os.environ.get("NTFY_TOPIC")


def fetch(origin, dest, date, ret=None):
    url = f"https://api.apify.com/v2/acts/{ACTOR}/run-sync-get-dataset-items?token={TOKEN}"
    params = {
        "endpoint": "flight-offers",
        "originLocationCode": origin,
        "destinationLocationCode": dest,
        "departureDate": date,
        "adults": ADULTS,
        "children": CHILDREN,
        "currencyCode": "TWD",
        "max": 5,
    }
    if ret:
        params["returnDate"] = ret
    body = json.dumps(params).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)


def cheapest(items):
    prices = []
    for it in items:
        p = it.get("price") if isinstance(it, dict) else None
        if isinstance(p, dict):
            v = p.get("grandTotal") or p.get("total")
        else:
            v = p
        try:
            prices.append(float(v))
        except (TypeError, ValueError):
            continue
    return min(prices) if prices else None


def notify(msg):
    print("通知:", msg)
    if NTFY:
        try:
            urllib.request.urlopen(
                urllib.request.Request(f"https://ntfy.sh/{NTFY}", msg.encode("utf-8"),
                                       {"Title": "Flight price alert"}), timeout=15)
        except Exception as e:
            print("推播失敗:", e)


def last_price(origin, dest, date, ret=None):
    if not os.path.exists(LOG_FILE):
        return None
    last = None
    with open(LOG_FILE, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if (row["origin"], row["dest"], row["date"], row["return_date"]) == (origin, dest, date, ret or ""):
                last = float(row["price"])
    return last


def main():
    if not TOKEN:
        sys.exit("請先設定環境變數 APIFY_TOKEN")
    new_file = not os.path.exists(LOG_FILE)
    with open(LOG_FILE, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["checked_at", "origin", "dest", "date", "return_date", "price"])
        for o, d, date, ret in WATCH:
            label = f"{o}->{d} {date}" + (f"~{ret} 來回" if ret else " 單程")
            try:
                items = fetch(o, d, date, ret)
            except (urllib.error.URLError, TimeoutError) as e:
                print(f"{label} 查詢失敗: {e}")
                continue
            price = cheapest(items)
            if price is None:
                print(f"{label} 解析不到價格。RAW:", json.dumps(items)[:500])
                continue
            prev = last_price(o, d, date, ret)
            w.writerow([datetime.now().isoformat(timespec="minutes"), o, d, date, ret or "", int(price)])
            f.flush()
            print(f"{label}: NT${int(price):,}")
            if DROP_ALERT_PCT and prev and price <= prev * (1 - DROP_ALERT_PCT / 100):
                notify(f"{label} 降價 {int((1 - price / prev) * 100)}%，現在 NT${int(price):,}")


if __name__ == "__main__":
    main()
