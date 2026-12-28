"""Tests for the streaming search, add limits, form shrinkage and the season simulators."""
import datetime as dt
import itertools
import random

from src.categories import blend_form
from src.sim import cats_sim, points_sim
from src.streams import Ctx, Move, plan, replay, week_add_limit

ANY = ["PG", "SG", "SF", "PF", "C"]


def make_ctx(players, periods, n_slots=10):
    """players: name -> (team, value, positions)"""
    return Ctx(periods=periods, games={}, val={n: v for n, (_, v, _) in players.items()},
               team={n: t for n, (t, _, _) in players.items()},
               pos={n: p for n, (_, _, p) in players.items()}, n_slots=n_slots)


def brute_force(ctx, roster, stream, pool, adds, cost):
    """Every sequence of up to `adds` moves; best objective (points - cost per add)."""
    first = ctx.periods[0]
    held0 = {n: first for n in roster}
    best = ctx.total(held0, {})
    def rec(moves, k):
        nonlocal best
        held, ended = replay(ctx, held0, moves)
        t = ctx.total(held, ended)
        best = max(best, t - cost * len(moves) + 0)  # objective compared below with cost included
        if k == adds:
            return
        can_drop = [d for d in held if d in stream or d in {m.add for m in moves}]
        for f in pool:
            if f in held or f in ended:
                continue
            for d in can_drop:
                for day in ctx.periods:
                    if not ctx.plays(f, day):
                        continue
                    s = held[d]
                    if s > day or (s == day and s != first):
                        continue
                    rec(moves + [Move(day, d, f)], k + 1)
    rec([], 0)
    return best


def test_beam_matches_brute_force_and_beats_greedy():
    rng = random.Random(3)
    wins = 0
    for trial in range(25):
        per = [1, 2, 3, 4]
        players, games = {}, {}
        for i in range(6):                        # roster: 6 players, 3 lineup slots -> real choices
            t = f"R{i}"
            games[t] = set(rng.sample(per, rng.randint(1, 4)))
            players[f"r{i}"] = (t, rng.uniform(10, 40), ANY)
        for i in range(6):                        # free agents
            t = f"F{i}"
            games[t] = set(rng.sample(per, rng.randint(1, 4)))
            players[f"f{i}"] = (t, rng.uniform(10, 40), ANY)
        ctx = make_ctx(players, per, n_slots=3)
        ctx.games = games
        roster = [f"r{i}" for i in range(6)]
        stream = set(roster[3:])
        pool = [f"f{i}" for i in range(6)]
        cost = 2.0
        b0, bt, bm = plan(ctx, roster, stream, pool, 2, beam=200, cost=cost)
        g0, gt, gm = plan(ctx, roster, stream, pool, 2, beam=1, cost=cost)
        opt = brute_force(ctx, roster, stream, pool, 2, cost)
        assert abs((bt - cost * len(bm)) - opt) < 1e-6          # wide beam = exhaustive optimum
        assert bt - cost * len(bm) >= gt - cost * len(gm) - 1e-9  # never worse than greedy
        wins += (bt - cost * len(bm)) > (gt - cost * len(gm)) + 1e-6
    assert wins >= 1                                             # and sometimes strictly better


def test_chain_move_found():
    """Weekend chain: X plays day 1 only, Y plays day 2 only, one empty-ish slot.
    Best plan uses the same roster spot twice: dead -> X (day 1), then X -> Y (day 2)."""
    players = {"a": ("A", 30, ANY), "dead": ("D", 5, ANY), "x": ("X", 25, ANY), "y": ("Y", 25, ANY)}
    ctx = make_ctx(players, [1, 2], n_slots=2)
    ctx.games = {"A": {1, 2}, "D": set(), "X": {1}, "Y": {2}}
    base, tot, moves = plan(ctx, ["a", "dead"], {"dead"}, ["x", "y"], 2, beam=10, cost=1)
    assert base == 60 and tot == 110
    assert [(m.drop, m.add, m.day) for m in moves] == [("dead", "x", 1), ("x", "y", 2)]
    assert all(m.gain > 0 for m in moves)


def test_center_limit():
    players = {"c1": ("A", 30, ["C"]), "c2": ("B", 30, ["C"]), "c3": ("C", 30, ["C"]), "g": ("D", 5, ["PG"]),
               "c4": ("E", 50, ["C"])}
    ctx = make_ctx(players, [1], n_slots=10)
    ctx.games = {k: {1} for k in "ABCDE"}
    ctx.is_c = {"c1": True, "c2": True, "c3": True, "c4": True}
    _, _, moves = plan(ctx, ["c1", "c2", "c3", "g"], {"g"}, ["c4"], 1, cost=0)
    assert moves == []                     # adding a 4th center is illegal unless one goes out


def test_week_add_limit():
    d0 = dt.date(2026, 12, 21)             # Monday; Christmas Eve (Thu 24) has no games
    days = {p: d0 + dt.timedelta(days=p - 1) for p in (1, 2, 3, 5, 6, 7)}
    days.update({p: d0 + dt.timedelta(days=p - 1) for p in range(8, 15)})
    assert week_add_limit(days, 1) == 6
    assert week_add_limit(days, 9) == 7


def test_blend_form():
    assert blend_form(10, 20, 3) == 10                 # < 5 games: ignore form
    assert abs(blend_form(10, 20, 10, 0.35) - 13.5) < 1e-9
    assert abs(blend_form(10, 20, 5, 0.35) - 11.75) < 1e-9   # half the sample, half the weight
    assert blend_form(10, float("nan"), 10) == 10


def test_points_sim_sane():
    rec = {"top": (8, 0, 12000), "mid": (4, 4, 11000), "low": (0, 8, 9000), "x": (4, 4, 11000)}
    scores = {"top": [1500] * 8, "mid": [1400] * 8, "low": [1100] * 8, "x": [1400] * 8}
    rem = [(9, "top", "low"), (9, "mid", "x"), (10, "top", "mid"), (10, "low", "x")]
    r = points_sim(rec, scores, rem, {9: 7, 10: 7}, n_playoff=2, sims=3000)
    assert r["top"]["playoff"] > 0.99 and r["low"]["playoff"] < 0.01
    assert abs(sum(r[t]["playoff"] for t in rec) - 2) < 1e-9
    pw, pl = r["mid"]["leverage"][9]
    assert pw > pl                                      # winning a week helps


def test_cats_sim_sane():
    cats = ["PTS", "TO"]
    tot = {"a": {"PTS": 800, "TO": 60}, "b": {"PTS": 600, "TO": 90}}
    r = cats_sim({"a": (10, 10, 0), "b": (10, 10, 0)}, tot, {"PTS": 50, "TO": 10}, [(5, "a", "b")], cats,
                 n_playoff=1, sims=2000)
    assert r["a"]["first"] > 0.95
