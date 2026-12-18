"""Evening breadth job.

Reads five scan counts from Chartink, appends today's row to data/breadth.csv,
labels the NEXT trading day, and writes data/breadth.xlsx.

Run:  python fetch.py            (fetch + label)
      python fetch.py --no-fetch (only re-label the existing history)
"""
import csv
import datetime as dt
import sys
from pathlib import Path

DATA = Path(__file__).parent / "data"
CSV = DATA / "breadth.csv"
XLSX = DATA / "breadth.xlsx"
FIELDS = ["date", "universe", "above_ema20", "mr20", "u2", "d2", "u4", "d4", "w20",
          "label", "reason"]
DEFAULT_UNIVERSE = 926   # used only for seeded rows that have no universe count
SCALE_TO = 900           # thresholds below are per 900 stocks

# Same universe as the TradeINski dashboard: turnover above 10 Cr, price above 10.
UNIVERSE = "latest close > 10 and latest close * latest sma( latest volume , 10 ) > 100000000"
SCANS = {
    "universe": "",
    "above_ema20": "latest close > latest ema( latest close , 20 )",
    "u2": "latest close >= 1 day ago close * 1.02 and latest volume > 1 day ago volume",
    "d2": "latest close <= 1 day ago close * 0.98 and latest volume > 1 day ago volume",
    "u4": "latest close >= 1 day ago close * 1.04 and latest volume > 1 day ago volume",
    "d4": "latest close <= 1 day ago close * 0.96 and latest volume > 1 day ago volume",
    "w20": "latest close > 5 days ago close * 1.2",
}

SWING = "Swing on"
CAUTIOUS = "Swing on, reduced size"
CHOP = "Chop, day trade"
BEAR = "Too bearish, wait for reversal"


def clause(cond):
    body = UNIVERSE if not cond else f"{UNIVERSE} and {cond}"
    return f"( {{cash}} ( {body} ) )"


def fetch_counts():
    import requests
    from bs4 import BeautifulSoup

    out = {}
    with requests.Session() as s:
        s.headers["User-Agent"] = "Mozilla/5.0 (sa-dashboard daily job)"
        page = s.get("https://chartink.com/screener/", timeout=60)
        page.raise_for_status()
        token = BeautifulSoup(page.content, "html.parser").find(
            "meta", {"name": "csrf-token"})["content"]
        headers = {"x-csrf-token": token, "x-requested-with": "XMLHttpRequest",
                   "referer": "https://chartink.com/screener/"}
        for name, cond in SCANS.items():
            r = s.post("https://chartink.com/screener/process", headers=headers,
                       data={"scan_clause": clause(cond)}, timeout=120)
            r.raise_for_status()
            j = r.json()
            if "data" not in j:
                raise SystemExit(f"Chartink gave no data for scan '{name}': {str(j)[:300]}")
            rows = len(j["data"])
            total = j.get("recordsTotal")
            out[name] = int(total) if isinstance(total, int) and total >= rows else rows
    if out["universe"] < 100:
        raise SystemExit(f"Universe count looks wrong: {out}")
    return out


def load():
    if not CSV.exists():
        return []
    with CSV.open(newline="") as f:
        return list(csv.DictReader(f))


def num(row, key):
    v = row.get(key, "")
    return float(v) if v not in ("", None) else None


def scaled(row, key):
    v = num(row, key)
    if v is None:
        return None
    n = num(row, "universe") or DEFAULT_UNIVERSE
    return v / n * SCALE_TO


def classify(rows):
    """Label each row for the trading day AFTER it. Rules come from the 9-year test."""
    mr = [num(r, "mr20") for r in rows]
    streak = [0] * len(rows)
    for i in range(1, len(rows)):
        d = mr[i] - mr[i - 1]
        sign = (d > 0) - (d < 0)
        prev = streak[i - 1]
        same = sign != 0 and ((prev > 0) == (sign > 0)) and prev != 0
        streak[i] = prev + sign if same else sign

    for i, r in enumerate(rows):
        m, st = mr[i], streak[i]
        prev = streak[i - 1] if i else 0
        u, w = scaled(r, "u2"), scaled(r, "w20")
        flips = 0
        for j in range(max(2, i - 4), i + 1):
            a, b = mr[j] - mr[j - 1], mr[j - 1] - mr[j - 2]
            if (a > 0) != (b > 0):
                flips += 1

        if u >= 250:
            lab, why = SWING, f"Up-thrust: {u:.0f} stocks up 2%+ on volume (250+ needed)"
        elif st == 1 and prev <= -3 and u >= 150:
            lab, why = SWING, f"MR20 turned up after {-prev} down days with a strong up count ({u:.0f})"
        elif m < 35 and st < 0:
            lab, why = BEAR, (f"MR20 at {m:.0f} and falling. No longs. "
                              "Trigger to watch: MR20 turns up with 150+ stocks up 2%")
        elif st == -1 and prev >= 3:
            if w >= 15:
                lab, why = SWING, f"MR20 dipped after {prev} up days but W20 is {w:.0f} (15+): a pause"
            else:
                lab, why = CHOP, f"MR20 dipped after {prev} up days and W20 is only {w:.0f} (below 15)"
        elif m >= 80:
            lab, why = SWING, f"MR20 at {m:.0f} (80+): strong breadth keeps working"
        elif 35 <= m < 60 and st in (-1, -2) and w < 5:
            lab, why = CHOP, f"MR20 at {m:.0f} and sliding, W20 only {w:.0f} (below 5)"
        elif flips >= 3 and w < 15:
            lab, why = CHOP, f"MR20 changed direction {flips} times in 5 days"
        elif st >= 5:
            lab, why = CAUTIOUS, f"MR20 up {st} days in a row: streaks this long continue under half the time"
        elif st == 1 and prev <= -3:
            lab, why = CAUTIOUS, f"MR20 turned up after {-prev} down days but the up count is weak ({u:.0f}, 150+ needed)"
        elif m >= 50:
            lab, why = CAUTIOUS, f"Normal day, MR20 at {m:.0f} (above 50)"
        elif st > 0:
            lab, why = CAUTIOUS, f"MR20 at {m:.0f} and rising, no thrust yet"
        else:
            lab, why = CHOP, f"MR20 at {m:.0f}, no clear signal"
        r["label"], r["reason"] = lab, why
    return rows


def save(rows):
    DATA.mkdir(exist_ok=True)
    with CSV.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})
    try:
        from openpyxl import Workbook
    except ImportError:
        return
    wb = Workbook()
    ws = wb.active
    ws.title = "Breadth"
    ws.append(FIELDS)
    for r in rows:
        ws.append([r["date"]] + [num(r, k) for k in FIELDS[1:9]] + [r["label"], r["reason"]])
    ws.freeze_panes = "A2"
    wb.save(XLSX)


def main():
    rows = load()
    if "--no-fetch" not in sys.argv:
        ist = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30)))
        today = ist.date().isoformat()
        c = fetch_counts()
        new = {"date": today, "universe": c["universe"], "above_ema20": c["above_ema20"],
               "mr20": round(c["above_ema20"] / c["universe"] * 100, 2),
               "u2": c["u2"], "d2": c["d2"], "u4": c["u4"], "d4": c["d4"], "w20": c["w20"]}
        keys = ["above_ema20", "u2", "d2", "w20"]
        last = rows[-1] if rows else None
        if last and last["date"] != today and all(
                str(last.get(k, "")) == str(new[k]) for k in keys):
            print("Counts identical to the last row: market holiday, nothing added.")
        else:
            rows = [r for r in rows if r["date"] != today]
            rows.append({k: str(v) for k, v in new.items()})
            rows.sort(key=lambda r: r["date"])
            print("Added", new)
    if len(rows) < 3:
        raise SystemExit("Not enough history to label.")
    save(classify(rows))
    print(f"{rows[-1]['date']} -> next day: {rows[-1]['label']} | {rows[-1]['reason']}")


if __name__ == "__main__":
    main()
