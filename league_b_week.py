#!/usr/bin/env python3
"""League B weekly plan: projection vs this week's opponent and a free-agent streaming plan.

  python3 league_b_week.py                         # rest of the current matchup week
  python3 league_b_week.py --stream "Saddiq Bey,Jrue Holiday" --adds 4
  python3 league_b_week.py --stream "Mikal Bridges" --open 1   # e.g. drop an IR player, move an OUT starter to IR
  python3 league_b_week.py --next --form --stream "Jrue Holiday"   # value on recent form; streamers need steady minutes

Players are valued at a blend of projection and this-season form (form weight grows with games
played, capped at 60%). Each day the best lineup that fits PG/SG/SF/PF/C/G/F + 3 UTIL is started.
The stream plan is a beam search over chains of add/drop moves (src/streams.py), capped by the
real add limit (one per NBA game day), and the opponent's likely streaming is added to his total.
Max 3 centers (a center on IR does not count). Recommend only: nothing is changed on ESPN.
"""
from __future__ import annotations

import argparse

import pandas as pd

from src.common import PROCESSED, header, load_env, load_league
from src.espn_league import fetch_rosters
import datetime as dt

from src.weekly import DAY1, schedule
from src.streams import Ctx, hkt_window, plan, week_add_limit
from performance import espn

ME = "Okc champs 2027"
KEEP = {"Shai Gilgeous-Alexander", "Jamal Murray", "Jaylen Brown", "Mikal Bridges", "Scottie Barnes", "Jared McCain"}  # never auto-streamed
REALIZE = 0.6      # share of his best-case streaming value an opponent actually gets
MARGIN_TARGET = 70


FORM: dict[str, tuple[float, float, float]] = {}   # name -> (last-10 FP/G, last-5 MPG, last-10 FP st.dev.)


def load_form(b: pd.DataFrame, cfg: dict) -> None:
    """Recent form from this season's game logs, scored with League B's own weights."""
    from performance import load
    _, _, cur, _ = load()
    W = {k: float(v) for k, v in cfg["scoring"].items()}
    cur = cur.copy()
    cur["FP"] = sum(cur[k] * w for k, w in W.items() if k in cur)
    ids = dict(zip(b.id, b.index))
    for pid, g in cur.sort_values("period").groupby("player_id"):
        if pid in ids and len(g) >= 5:
            FORM[ids[pid]] = (g.FP.tail(10).mean(), g.MIN.tail(5).mean(), g.FP.tail(10).std())


def value(b: pd.DataFrame, n: str) -> float:
    if FORM and n in FORM:
        # --form: half season blend, half last-10 games, so hot/cold streaks count
        return 0.5 * _blend(b, n) + 0.5 * FORM[n][0]
    return _blend(b, n)


def _blend(b: pd.DataFrame, n: str) -> float:
    x = b.loc[n]
    gp = x.cur_gp if x.cur_gp == x.cur_gp else 0
    cur = x.cur_fppg if x.cur_fppg == x.cur_fppg else x.fppg
    w = min(gp / 15, 0.6)
    return (1 - w) * x.fppg + w * cur


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stream", default="", help="comma-separated players you are willing to stream away")
    ap.add_argument("--adds", type=int, default=None, help="adds to plan (default: all left this week)")
    ap.add_argument("--beam", type=int, default=12, help="search width; 1 = old greedy planner")
    ap.add_argument("--cost", type=float, default=8.0, help="points an add must earn to be worth using")
    ap.add_argument("--auto-stream", type=int, default=0, help="also treat my N lowest-value healthy non-core players as streamable")
    ap.add_argument("--include-today", action="store_true", help="count today's games too (before they start)")
    ap.add_argument("--form", action="store_true", help="value players half on last-10-game form; streamers need steady minutes")
    ap.add_argument("--open", type=int, default=0, help="adds that need no drop (e.g. drop an IR player and move an OUT starter to IR)")
    ap.add_argument("--next", action="store_true", help="plan next week's matchup (before ESPN rolls over)")
    args = ap.parse_args()
    cfg = load_league("league_b")
    print(header(cfg))
    b = pd.read_csv(PROCESSED / "league_b_board.csv").set_index("name")
    if args.form:
        load_form(b, cfg)
    days, games = schedule()
    st = espn("league_b", ["mStatus", "mMatchupScore", "mTeam", "mRoster"])
    mp, latest = st["status"]["currentMatchupPeriod"], st["status"]["latestScoringPeriod"]
    names = {t["id"]: t["name"].strip() for t in st["teams"]}
    # matchup weeks are Monday-Sunday; take the days left in this week from the pro schedule
    first_day = latest if args.include_today else latest + 1
    wk = (DAY1 + dt.timedelta(days=latest - 1)).isocalendar()[1]   # works on game-less days too
    PER = [p for p in sorted(days) if p >= first_day and days[p].isocalendar()[1] == wk]
    if args.next:
        mp += 1
        nxt = min(p for p in days if p > latest and days[p].isocalendar()[1] != wk)
        PER = [p for p in sorted(days) if p >= nxt and days[p].isocalendar()[1] == days[nxt].isocalendar()[1]]
    rosters = {names[t["id"]]: [e["playerPoolEntry"]["player"]["fullName"] for e in t["roster"]["entries"]
                                if e["lineupSlotId"] != 13] for t in st["teams"]}
    opp = next(names[m[s]["teamId"]] for m in st["schedule"] if m["matchupPeriodId"] == mp
               for s in ("home", "away") if ME in (names[m["home"]["teamId"]], names[m["away"]["teamId"]])
               and names[m[s]["teamId"]] != ME)
    score = {names[m[s]["teamId"]]: (m[s].get("totalPointsLive") or 0) if not args.next else 0
             for m in st["schedule"] if m["matchupPeriodId"] == mp for s in ("home", "away")}
    lim = week_add_limit(days, PER[0])
    mine_t = next(t for t in st["teams"] if names[t["id"]] == ME)
    opp_t = next(t for t in st["teams"] if names[t["id"]] == opp)
    acq = lambda t: (t.get("transactionCounter") or {}).get("matchupAcquisitionTotals") or {}
    used = 0 if args.next else acq(mine_t).get(str(mp), 0)
    opp_used = 0 if args.next else acq(opp_t).get(str(mp), 0)
    print(f"  add limit this week: {lim} (one per NBA game day) | used {used} | left {lim - used}")
    if args.adds is None or args.adds > lim - used:
        if args.adds is not None:
            print(f"  NOTE: --adds {args.adds} is more than the {lim - used} adds left; capping.")
        args.adds = max(0, lim - used)
    fa = [n for n, s in fetch_rosters(cfg, load_env())["free_agents"] if s == "FREEAGENT" and n in b.index]
    pool = [f for f in fa if b.loc[f, "inj"] not in ("OUT", "INJURY_RESERVE", "SUSPENSION")
            and (b.loc[f, "cur_gp"] or 0) >= 3 and b.loc[f, "mpg"] >= 20 and b.loc[f, "cur_fppg"] >= 0.8 * b.loc[f, "fppg"]
            and (not FORM or (f in FORM and FORM[f][1] >= 22 and FORM[f][2] <= 15))]

    me = [n for n in rosters[ME] if n in b.index]
    op = [n for n in rosters[opp] if n in b.index]
    everyone = set(me) | set(op) | set(pool)
    ctx = Ctx(periods=PER, games=games, val={n: value(b, n) for n in everyone},
              team={n: b.loc[n, "team"] for n in everyone},
              pos={n: b.loc[n, "pos"].split("/") for n in everyone},
              is_c={n: b.loc[n, "primary"] == "C" for n in everyone},
              unavailable={n for n in everyone if b.loc[n, "inj"] in ("OUT", "INJURY_RESERVE", "SUSPENSION")})
    first = PER[0]
    mine_rest = ctx.total({n: first for n in me}, {})
    opp_rest = ctx.total({n: first for n in op}, {})
    print(f"\nWeek {mp} vs {opp}: score {score.get(ME, 0)} - {score.get(opp, 0)}; "
          f"rest of week (days {', '.join(str(days[p])[5:] for p in PER)}) projected {mine_rest:.0f} vs {opp_rest:.0f}")
    print("  my players per day:", [(str(days[p])[5:], len(ctx.lineup(me, p))) for p in PER],
          "| opp:", [(str(days[p])[5:], len(ctx.lineup(op, p))) for p in PER])
    print(f"  projected final {score.get(ME, 0) + mine_rest:.0f} vs {score.get(opp, 0) + opp_rest:.0f} (before streaming)")

    # ---- opponent streaming: how many adds he usually makes, and what his best use of them is worth
    hist = [v for k, v in acq(opp_t).items() if k.isdigit() and int(k) < mp]
    rate = (sum(hist[-4:]) / len(hist[-4:]) / 7) if hist else 0.0     # adds per game day, last 4 weeks
    exp_adds = max(0, min(round(rate * len(PER)), lim - opp_used))
    opp_extra = 0.0
    if exp_adds:
        healthy = sorted([n for n in op if n not in ctx.unavailable], key=lambda n: ctx.val[n])
        cand = set(healthy[:4]) | {n for n in op if n in ctx.unavailable}
        o_base, o_tot, _ = plan(ctx, op, cand, [f for f in pool], exp_adds, beam=3, cost=8.0)
        opp_extra = REALIZE * (o_tot - o_base)
    print(f"  opponent streaming: ~{rate * 7:.1f} adds/week lately, {lim - opp_used} left -> expect {exp_adds} "
          f"worth ~+{opp_extra:.0f}  => opp projected {score.get(opp, 0) + opp_rest + opp_extra:.0f}")

    stream = {s.strip() for s in args.stream.split(",") if s.strip()}
    if args.auto_stream:
        healthy = sorted([n for n in me if n not in ctx.unavailable and n not in KEEP], key=lambda n: ctx.val[n])
        stream |= set(healthy[:args.auto_stream])
    base, tot, moves = plan(ctx, me, stream, pool, args.adds, opens=args.open, beam=args.beam, cost=args.cost)
    held_from = {}
    print(f"\nStream plan ({'beam search' if args.beam > 1 else 'greedy'}, {len(moves)} of {args.adds} adds; "
          "each window is when to make the move):")
    for m in moves:
        f = m.add
        extra = f"; last-10 {FORM[f][0]:.0f}, {FORM[f][1]:.0f} min" if FORM and f in FORM else ""
        win = hkt_window(ctx, days, m, held_from.get(m.drop))
        print(f"  {m.drop or '(open spot)'} -> {f} ({b.loc[f, 'team']}, {value(b, f):.1f} FP/G{extra})  "
              f"+{m.gain:.0f}  | {win}")
        held_from[f] = m.day
    final_me = score.get(ME, 0) + tot
    final_op = score.get(opp, 0) + opp_rest + opp_extra
    print(f"  rest of week with streams: {tot:.0f}  -> projected final {final_me:.0f} vs {final_op:.0f} "
          f"(margin {final_me - final_op:+.0f}; target +{MARGIN_TARGET})")
    if final_me - final_op < MARGIN_TARGET:
        print(f"  WARNING: margin below +{MARGIN_TARGET} once the opponent's streaming is counted.")

if __name__ == "__main__":
    main()
