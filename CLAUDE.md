# Working notes for this repo

## How to talk to the user
- The user lives in Hong Kong. **Always give dates and times in HKT** (Asia/Hong_Kong), with the weekday and date, e.g. "Tue 22 Dec, before 08:00 HKT".
  - Every add, drop, claim or lineup deadline gets an HKT date and time, never "Monday games" alone.
  - An NBA "Monday" game day (ET) is played Tuesday morning HKT; the first tip is usually ~08:00 HKT (winter).
  - League A waivers process 09:00 ET = 22:00 HKT (winter; 21:00 HKT during US daylight time).
- Short answers, tables, numbers, plain English. Name the league on every report.
- Recommend only; the user makes every move. Log recommendations and results to actions.log.
- League B add limit is **one per NBA game day in the matchup week**, not a flat 7: 7 in a full week, 6 with a game-less day (e.g. Christmas Eve), 4 in the All-Star weeks (15-21 Feb, 22-28 Feb 2027). `league_b_week.py` prints limit/used/left; always check it before planning streams.
- Tools: `league_b_week.py --form` (beam-search streams, add limit, opponent streaming), `playoffs.py --league a|b`,
  `league_a_trade.py --give --get`. League A model is form-weighted by default. Run `python3 -m pytest -q tests` after code changes.
