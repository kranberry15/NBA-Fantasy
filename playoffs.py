#!/usr/bin/env python3
"""Playoff odds by Monte Carlo, for either league, with the weeks that matter most.

  python3 playoffs.py --league b                  # League B (points)
  python3 playoffs.py --league b --boost 150      # if streaming adds ~150 pts/week for me
  python3 playoffs.py --league a                  # League A (9-cat): race for the 1st seed

Output: playoff % and finish distribution for every team, then for my team each remaining week's
leverage = playoff % if I win that week minus playoff % if I lose it. Read-only: nothing is changed.
"""
from __future__ import annotations

import argparse
from collections import defaultdict

from src.common import header, load_league
from src.sim import cats_sim, points_sim
from src.weekly import schedule
from performance import espn

ME = {"league_a": "Okc Champs 2027", "league_b": "Okc champs 2027"}


def week_game_days(d: dict, days: dict) -> dict[int, int]:
    """Matchup week -> NBA game days, from the matchup-period -> scoring-period mapping."""
    out: dict[int, int] = {}
    # matchup weeks run Mon-Sun on the NBA calendar; count the days with games
    import datetime as dt
    from src.weekly import DAY1
    by_iso = defaultdict(set)
    for p, day in days.items():
        by_iso[day.isocalendar()[:2]].add(p)
    starts = sorted(by_iso)
    # matchup 1 = the week of DAY1; then one ISO week per matchup
    first = DAY1.isocalendar()[:2]
    idx = starts.index(first)
    for k, wkkey in enumerate(starts[idx:], start=1):
        out.setdefault(k, len(by_iso[wkkey]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--league", choices=["a", "b"], default="b")
    ap.add_argument("--sims", type=int, default=20000)
    ap.add_argument("--boost", type=float, default=0.0, help="League B: extra points/week for my team (streaming)")
    args = ap.parse_args()
    key = "league_" + args.league
    cfg = load_league(key)
    print(header(cfg))
    d = espn(key, ["mTeam", "mMatchupScore", "mSettings", "mStatus"])
    names = {t["id"]: t["name"].strip() for t in d["teams"]}
    me = ME[key]
    cur = d["status"]["currentMatchupPeriod"]
    n_reg = d["settings"]["scheduleSettings"]["matchupPeriodCount"]
    n_po = d["settings"]["scheduleSettings"]["playoffTeamCount"]
    days, _ = schedule()
    wdays = week_game_days(d, days)
    remaining, done = [], defaultdict(list)
    for m in d["schedule"]:
        wk = m["matchupPeriodId"]
        if wk > n_reg or "away" not in m:
            continue
        h, a = names[m["home"]["teamId"]], names[m["away"]["teamId"]]
        if wk < cur:
            done[h].append((wk, m["home"].get("totalPoints", 0)))
            done[a].append((wk, m["away"].get("totalPoints", 0)))
        else:
            remaining.append((wk, h, a))
    rec = {names[t["id"]]: (t["record"]["overall"]["wins"], t["record"]["overall"]["losses"],
                            t["record"]["overall"].get("ties", 0) if args.league == "a" else
                            t["record"]["overall"].get("pointsFor", 0)) for t in d["teams"]}

    if args.league == "b":
        scores = {t: [x for _, x in sorted(v)] for t, v in done.items()}
        res = points_sim(rec, scores, remaining, wdays, n_po, args.sims, boost={me: args.boost})
        target = "playoffs"
    else:
        from src.categories import CATS, LeagueA
        L = LeagueA(me)
        tot = {t: L.totals[t] for t in L.rosters}
        res = cats_sim(rec, tot, L.cat_sd, remaining, CATS, n_po, args.sims, n_target=1)
        target = "1st seed"

    print(f"\nPlayoff odds ({args.sims} seasons; top {n_po} of {len(rec)}; weeks {cur}-{n_reg} left"
          + (f"; my boost +{args.boost:.0f}/wk" if args.boost else "") + ")")
    for t in sorted(res, key=lambda t: -res[t]["playoff"]):
        r = rec[t]
        rs = f"{r[0]}-{r[1]}" + (f"-{r[2]}" if args.league == "a" else "")
        mark = "  <- me" if t == me else ""
        top = max(res[t]["finish"], key=res[t]["finish"].get)
        print(f"  {t:28} {rs:>9}  playoffs {100 * res[t]['playoff']:5.1f}%  1st {100 * res[t]['first']:5.1f}%"
              f"   most likely finish {top}{mark}")
    print(f"\nMy weeks (game days | opponent | {target} % if I win / if I lose | swing):")
    for wk, (pw, pl) in res[me]["leverage"].items():
        opp = next(a if h == me else h for w, h, a in remaining if w == wk and me in (h, a))
        print(f"  week {wk:2} ({wdays.get(wk, 7)}d) vs {opp:26} {100 * pw:5.1f}% / {100 * pl:5.1f}%   +{100 * (pw - pl):4.1f}")


if __name__ == "__main__":
    main()
