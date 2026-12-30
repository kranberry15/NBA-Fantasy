#!/usr/bin/env python3
"""League A weekly projection vs this week's opponent, and waiver claims that flip categories.

  python3 league_a_week.py                       # projection only
  python3 league_a_week.py --claims 2 --drops "Trey Murphy III,Paul Reed" [--open 1]

Categories so far come from game logs of each team's starters on finished days; the rest of the week
uses per-game rates of each team's 10 best healthy players per remaining day. --open N adds N claims
that need no drop (e.g. after moving an OUT player to IR). Claims process nightly at 21:00 HKT
(09:00 ET), before that day's games. Recommend only.
"""
from __future__ import annotations

import argparse
import sys
import datetime as dt
import itertools

from performance import espn, load
from src.categories import CATS, LeagueA
from src.common import header, load_league
from src.weekly import DAY1, schedule

COLS = ['PTS', 'REB', 'AST', 'STL', 'BLK', '3PM', 'TO', 'FGM', 'FGA', 'FTM', 'FTA']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--claims", type=int, default=0)
    ap.add_argument("--drops", default="")
    ap.add_argument("--open", type=int, default=0)
    ap.add_argument("--without", default="", help="players to treat as gone (e.g. traded away)")
    ap.add_argument("--with", dest="with_", default="", help="players to treat as on my roster (e.g. arriving by trade)")
    ap.add_argument("--returns", default="", help='injured players and the day they come back, e.g. "Jalen Duren:12-17"')
    ap.add_argument("--min-games", type=int, default=2, help="free agents need at least this many games left")
    ap.add_argument("--include-today", action="store_true", help="count today's games as still to play (use before they start)")
    ap.add_argument("--next", action="store_true", help="plan next week's matchup (before ESPN rolls over)")
    args = ap.parse_args()
    cfg = load_league("league_a")
    print(header(cfg))
    days, games = schedule()
    L = LeagueA()
    P = L.players
    idmap = {int(P.at[i, 'id']): i for i in P.index}
    ix = {P.at[i, 'name']: i for i in P.index}
    _, _, cur, _ = load()
    d = espn('league_a', ['mRoster', 'mTeam', 'mStatus', 'mMatchupScore'])
    names = {t['id']: t['name'].strip() for t in d['teams']}
    mp, latest = d['status']['currentMatchupPeriod'], d['status']['latestScoringPeriod']
    if args.next:
        mp += 1
    me = cfg['my_team_name']
    opp = next(names[m[s]['teamId']] for m in d['schedule'] if m['matchupPeriodId'] == mp
               for s in ('home', 'away') if me in (names[m['home']['teamId']], names[m['away']['teamId']])
               and names[m[s]['teamId']] != me)
    week = (DAY1 + dt.timedelta(days=latest - 1)).isocalendar()[1]   # works on game-less days too
    cut = latest - 1 if args.include_today else latest
    done = [p for p in sorted(days) if p <= cut and days[p].isocalendar()[1] == week]
    left = [p for p in sorted(days) if p > cut and days[p].isocalendar()[1] == week]
    if args.next:
        nxt = min(p for p in days if p > latest and days[p].isocalendar()[1] != week)
        week = days[nxt].isocalendar()[1]
        done, left = [], [p for p in sorted(days) if p >= nxt and days[p].isocalendar()[1] == week]

    def so_far(tn):
        so = {c: 0.0 for c in COLS}
        for sp in done:
            t = next(x for x in espn('league_a', ['mRoster'], scoringPeriodId=sp)['teams'] if names[x['id']] == tn)
            for e in t['roster']['entries']:
                if e['lineupSlotId'] in (12, 13):
                    continue
                g = cur[(cur.player_id == e['playerPoolEntry']['player']['id']) & (cur.period == sp)]
                for c in COLS:
                    so[c] += float(g[c].sum()) if len(g) else 0
        return so

    def active(tn):
        t = next(x for x in d['teams'] if names[x['id']] == tn)
        return [idmap[e['playerPoolEntry']['player']['id']] for e in t['roster']['entries']
                if e['lineupSlotId'] != 13 and e['playerPoolEntry']['player']['id'] in idmap
                and P.at[idmap[e['playerPoolEntry']['player']['id']], 'inj'] not in ('OUT', 'INJURY_RESERVE')]

    ret = {}
    for r in [x for x in args.returns.split(',') if x.strip()]:
        n, md = r.rsplit(':', 1)
        ret[ix[n.strip()]] = next(p for p in days if str(days[p])[5:] == md.strip())

    def final(so, roster, start=None, end=None):
        """start/end: player -> first / last scoring period he counts (claims start after today's games)."""
        f = dict(so)
        start, end = {**ret, **(start or {})}, end or {}
        for p in left:
            for i in sorted([i for i in roster if p in games.get(P.at[i, 'team'], set())
                             and start.get(i, 0) <= p <= end.get(i, 10 ** 9)],
                            key=lambda i: -P.at[i, 'z_total'])[:10]:
                for c in COLS:
                    f[c] += float(P.at[i, f"{c.lower()}_pg"])
        f['FG%'] = f['FGM'] / f['FGA']
        f['FT%'] = f['FTM'] / f['FTA']
        return f

    beat = lambda x, y, c: (x < y) if c == 'TO' else (x > y)
    so_me, so_op = so_far(me), so_far(opp)
    mine, theirs = active(me), active(opp)
    gone = {ix[n.strip()] for n in args.without.split(',') if n.strip()}
    mine = [i for i in mine if i not in gone] + [ix[n.strip()] for n in args.with_.split(',')
                                                  if n.strip() and P.at[ix[n.strip()], 'inj'] not in ('OUT', 'INJURY_RESERVE')]
    mine += [i for i in ret if i not in mine and i not in gone]
    fo = final(so_op, theirs)

    def report(roster, label, start=None, end=None):
        fm = final(so_me, roster, start, end)
        w = sum(beat(fm[c], fo[c], c) for c in CATS)
        return w, fm

    w, fm = report(mine, 'now')
    print(f"\nWeek {mp} vs {opp}; days left {[str(days[p])[5:] for p in left]}")
    for c in CATS:
        print(f"  {c:4} {fm[c]:8.3f} vs {fo[c]:8.3f}  {'WIN' if beat(fm[c], fo[c], c) else 'loss'}")
    print(f"  projected {w}-{9 - w}")
    if not args.claims:
        return
    drops = [ix[n.strip()] for n in args.drops.split(',') if n.strip()]
    not_mine = [P.at[d, 'name'] for d in drops if d not in mine]
    if not_mine:
        sys.exit(f"--drops: not on my roster: {', '.join(not_mine)}. Roster: {', '.join(P.at[i, 'name'] for i in mine)}")
    pool = [i for i in L.fa.index[:200] if P.at[i, 'inj'] not in ('OUT', 'INJURY_RESERVE')
            and len([p for p in left if p in games.get(P.at[i, 'team'], set())]) >= min(args.min_games, len(left))]
    # a claim processes at 22:00 HKT: with --include-today, today's games are already under way,
    # so the claimed player counts from tomorrow and the dropped player still plays today
    claim_day = left[1] if args.include_today and len(left) > 1 else left[0]
    print(f"  claims count from {days[claim_day]:%a %-d %b} ET games (HKT next morning)")
    singles = []
    for f in pool:
        w1, _ = report(mine + [f], '', {f: claim_day})
        singles.append((w1, f))
    singles.sort(key=lambda x: -x[0])
    cand = [f for _, f in singles[:25]]
    best = []
    for adds in itertools.combinations(cand, args.claims):
        for dr in itertools.combinations(drops, max(0, args.claims - args.open)):
            roster = list(mine) + list(adds)
            w2, f2 = report(roster, '', {a: claim_day for a in adds}, {x: claim_day - 1 for x in dr})
            best.append((w2, sum(abs(f2[c] - fo[c]) / max(abs(fo[c]), 1e-9) * (1 if beat(f2[c], fo[c], c) else -1) for c in CATS),
                         [P.at[a, 'name'] for a in adds], [P.at[x, 'name'] for x in dr], f2))
    best.sort(key=lambda x: (-x[0], -x[1]))
    print(f"\nBest {args.claims} claim(s):")
    for b_ in best[:6]:
        flips = [f"{c} {'+' if beat(b_[4][c], fo[c], c) else '-'}" for c in CATS
                 if beat(b_[4][c], fo[c], c) != beat(fm[c], fo[c], c)]
        print(f"  {b_[0]}-{9 - b_[0]}  add {', '.join(b_[2])}  drop {', '.join(b_[3]) or '(open spot)'}"
              + (f"  [flips: {', '.join(flips)}]" if flips else ""))
    if not best:
        print("  no free agent has enough games left (try --min-games 1)")
        return
    top = best[0][4]
    print("  top pick by category: " + ", ".join(
        f"{c} {top[c]:.3f}/{fo[c]:.3f}" if '%' in c else f"{c} {top[c]:.1f}/{fo[c]:.1f}" for c in CATS))


if __name__ == "__main__":
    main()
