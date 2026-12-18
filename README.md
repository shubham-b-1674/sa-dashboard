# SA dashboard

Reads NSE market breadth from Chartink every weekday evening and labels the next trading day.

| Label | Meaning |
|---|---|
| Swing on | Conditions that preceded strong 3 to 5 day follow-through |
| Swing on, reduced size | Bullish but late, weak or ordinary |
| Chop, day trade | Swings did not pay in these conditions |
| Too bearish, wait for reversal | MR20 below 35 and falling; wait for the turn-up day |

## How it works

1. `.github/workflows/daily.yml` runs at 17:00 India time, Monday to Friday.
2. `fetch.py` runs seven scans on Chartink and counts the matches:
   universe, above 20 EMA, up 2% / down 2% on rising volume, up 4% / down 4% on rising volume,
   and up 20% in 5 days.
3. It appends a row to `data/breadth.csv`, labels the next day, and rewrites `data/breadth.xlsx`.
4. `index.html` shows the latest label and the last 30 sessions.

## One-time setup

1. **Settings → Pages**: source "Deploy from a branch", branch `main`, folder `/ (root)`.
2. **Settings → Actions → General → Workflow permissions**: "Read and write permissions".
3. **Actions → Daily breadth update → Run workflow** to test it once by hand.

## Rules

Counts are scaled to 900 stocks. Checked in this order:

1. Up count 250+ → Swing on
2. MR20 turns up after 3+ down days, up count 150+ → Swing on
3. MR20 below 35 and falling → Too bearish
4. MR20 dips after 3+ up days: W20 15+ → Swing on; W20 below 15 → Chop
5. MR20 80+ → Swing on
6. MR20 35 to 60, down 1 or 2 days, W20 below 5 → Chop
7. MR20 changed direction 3+ times in 5 days, W20 below 15 → Chop
8. MR20 up 5+ days, or a weak turn up, or MR20 above 50, or MR20 rising → Swing on, reduced size
9. Anything else → Chop

Rules 1 to 6 come from a test on about 9 years of Chartink data. Rules 7 to 9 are
fallbacks so every day gets a label; they are judgment, not tested edges.

## Notes

- The seed history (Aug to Dec 2026) has no universe count, so those rows assume 926 stocks.
- If Chartink returns identical counts to the previous row, the day is treated as a holiday.
- The Chartink scan call has not been run from GitHub yet. If the first run fails, the
  Actions log shows the reason.
- This describes past market behaviour. It is not trading advice.

Re-label history without fetching: `python fetch.py --no-fetch`
