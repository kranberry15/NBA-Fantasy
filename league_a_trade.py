#!/usr/bin/env python3
"""League A trade checker: any size of trade, forced drops handled, both sides scored, form shown.

  python3 league_a_trade.py --give "LaMelo Ball" --get "Trae Young,Pascal Siakam"
  python3 league_a_trade.py --give "Jamal Murray,Mikal Bridges" --get "Donovan Clingan,Darius Acuff Jr.,Pascal Siakam"
  python3 league_a_trade.py --give "Ausar Thompson" --get "Aday Mara" --week   # also this week's matchup

Scores = change in expected category wins per week against the other 5 teams (out of 45), using the
form-weighted model (src/categories.py). If I receive more players than I send, every possible drop
is tried (players on IR / OUT are kept) and the best is shown, plus the next best so the cost of the
drop is visible. The partner side gets the same treatment. Recommend only.
"""
from __future__ import annotations

import argparse
import itertools
import subprocess
import sys

from src.categories import CATS, LeagueA
from src.common import header, load_league

ME = "Okc Champs 2027"


def best_drops(L: LeagueA, team: str, give, get, k: int, keep=()) -> list[tuple[float, list[str]]]:
    """Scores are vs the players who play now: anyone OUT / on IR is left out of both rosters
    (an injured player traded away costs nothing now; his return is judged by the caller)."""
    P = L.players
    out = [i for i in L.rosters[team] if P.at[i, "inj"] in ("OUT", "INJURY_RESERVE")]
    base = L.score(L.with_swap(team, out, []), team)
    pool = [i for i in L.rosters[team] if i not in give and P.at[i, "inj"] not in ("OUT", "INJURY_RESERVE")
            and P.at[i, "name"] not in keep]
    res = []
    for dr in itertools.combinations(pool, k) if k > 0 else [()]:
        t = L.with_swap(team, list(set(give) | set(out)) + list(dr), [g for g in get if P.at[g, "inj"] not in ("OUT", "INJURY_RESERVE")])
        res.append((L.score(t, team) - base, [P.at[d, "name"] for d in dr], t))
    return sorted(res, key=lambda x: -x[0])


def form_line(P, i, cur) -> str:
    x = cur[cur.player_id == P.at[i, "id"]].sort_values("period").tail(10)
    if x.empty:
        return f"  {P.at[i, 'name']:24} (no games this season)"
    fg = x.FGM.sum() / max(x.FGA.sum(), 1)
    ft = x.FTM.sum() / max(x.FTA.sum(), 1)
    return (f"  {P.at[i, 'name']:24} {P.at[i, 'team']:3} {str(P.at[i, 'inj'] if P.at[i, 'inj'] == P.at[i, 'inj'] else ''):11}"
            f" z {P.at[i, 'z_total']:+5.2f} | L10 {x.PTS.mean():4.1f}p {x.REB.mean():4.1f}r {x.AST.mean():3.1f}a "
            f"{x.STL.mean():.1f}s {x.BLK.mean():.1f}b {x.TO.mean():.1f}to {x['3PM'].mean():.1f} 3pm "
            f"FG {fg:.3f} FT {ft:.3f}  ({len(x)} g, {x.MIN.mean():.0f} min)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--give", required=True)
    ap.add_argument("--get", required=True)
    ap.add_argument("--keep", default="", help="never drop these (comma-separated)")
    ap.add_argument("--week", action="store_true", help="also project this week's matchup with the trade")
    args = ap.parse_args()
    print(header(load_league("league_a")))
    L = LeagueA(ME)
    P = L.players
    ix = {P.at[i, "name"]: i for i in P.index}
    give = [ix[n.strip()] for n in args.give.split(",")]
    get = [ix[n.strip()] for n in args.get.split(",")]
    keep = {n.strip() for n in args.keep.split(",") if n.strip()}
    partner = next((t for t, ids in L.rosters.items() if get[0] in ids), None)
    if partner is None or partner == L.me:
        sys.exit(f"{P.at[get[0], 'name']} is not on another team's roster (free agent? run league_a.py --sync)")
    me_k, them_k = max(0, len(get) - len(give)), max(0, len(give) - len(get))
    mine = best_drops(L, L.me, give, get, me_k, keep)
    theirs = best_drops(L, partner, get, give, them_k)
    print(f"\nTrade with {partner}: I give {', '.join(P.at[i, 'name'] for i in give)} | "
          f"I get {', '.join(P.at[i, 'name'] for i in get)}")
    print(f"  me:   {mine[0][0]:+.2f} cats/week" + (f" (best drop: {', '.join(mine[0][1])}; next "
          f"{', '.join(mine[1][1])} {mine[1][0]:+.2f})" if me_k and len(mine) > 1 else ""))
    print(f"  them: {theirs[0][0]:+.2f} cats/week" + (f" (their best drop: {', '.join(theirs[0][1])})" if them_k else ""))
    t0 = L.with_swap(L.me, [i for i in L.rosters[L.me] if P.at[i, "inj"] in ("OUT", "INJURY_RESERVE")], [])
    t1 = mine[0][2]
    hurt = [P.at[i, "name"] for i in L.rosters[L.me] if P.at[i, "inj"] in ("OUT", "INJURY_RESERVE")]
    if hurt:
        print(f"  (vs the players who play now; left out as OUT/IR: {', '.join(hurt)})")
    print("  my categories: " + ", ".join(
        f"{c} {t0[c]:.3f}->{t1[c]:.3f}" if "%" in c else f"{c} {t0[c]:.0f}->{t1[c]:.0f}" for c in CATS))
    v = mine[0][0]
    verdict = ("ACCEPT" if v >= 0.5 else "LEAN ACCEPT" if v >= 0.15 else "NEUTRAL" if v > -0.15 else "DECLINE")
    print(f"  verdict on the numbers: {verdict}" + ("  (they gain more than I do)" if theirs[0][0] > v and v > 0 else ""))
    from performance import load
    _, _, cur, _ = load()
    print("\nRecent form (last 10 games):")
    for i in give + get + [ix[n] for n in (mine[0][1] if me_k else [])]:
        print(form_line(P, i, cur))
    if args.week:
        gv = ",".join(P.at[i, "name"] for i in give + [ix[n] for n in (mine[0][1] if me_k else [])])
        gt = ",".join(P.at[i, "name"] for i in get)
        print("\nThis week with the trade:")
        r = subprocess.run([sys.executable, "league_a_week.py", "--with", gt, "--without", gv],
                           capture_output=True, text=True)
        print("\n".join(l for l in r.stdout.splitlines() if l.startswith("  ") or "projected" in l))


if __name__ == "__main__":
    main()
