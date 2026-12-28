"""League B streaming engine: daily lineup valuation and a beam search over chains of add/drop moves.

The old planner was greedy: it took the single best move, then the next. That misses chains such as
"add X for the weekend, then swap X out on Sunday", where the first move looks small on its own.
This module searches whole move sequences:

  * State: who is held (name -> first scoring period counted) and who was streamed away
    (name -> (start, end)). Every day the best legal lineup (PG/SG/SF/PF/C/G/F + 3 UTIL) starts.
  * Move: drop one streamable player (or use an open roster spot) and add a free agent whose first
    counted day is one of *his* game days (starting him on an off day is never better).
  * Search: beam search, keeping the `beam` best distinct states at each depth, up to the add limit.
  * Objective: projected points minus `cost` per add, so an add has to earn its place
    (adds are scarce: one per NBA game day in the matchup week).

Daily lineup values are memoised on (day, set of available players), so the search is fast.
Pure functions only: inputs are plain dicts, so the engine is unit-tested without ESPN.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from functools import lru_cache

from .weekly import fits


@dataclass
class Ctx:
    periods: list[int]                      # scoring periods still to play, in order
    games: dict[str, set[int]]              # NBA team -> scoring periods with a game
    val: dict[str, float]                   # player -> projected fantasy points per game
    team: dict[str, str]                    # player -> NBA team
    pos: dict[str, list[str]]               # player -> eligible positions
    is_c: dict[str, bool] = field(default_factory=dict)   # counts toward the center limit
    unavailable: set[str] = field(default_factory=set)    # OUT / IR / suspended
    max_c: int = 3
    n_slots: int = 10

    def __post_init__(self):
        self._day = lru_cache(maxsize=200_000)(self._day_value)

    def plays(self, n: str, p: int) -> bool:
        return n not in self.unavailable and p in self.games.get(self.team.get(n, ""), set())

    def _day_value(self, p: int, avail: frozenset) -> float:
        pl = sorted((n for n in avail if self.plays(n, p)), key=lambda n: -self.val.get(n, 0.0))
        chosen: list[str] = []
        for n in pl:
            if len(chosen) == self.n_slots:
                break
            if fits([self.pos[c] for c in chosen] + [self.pos[n]], self.n_slots):
                chosen.append(n)
        return sum(self.val.get(n, 0.0) for n in chosen)

    def lineup(self, names, p: int) -> list[str]:
        pl = sorted((n for n in names if self.plays(n, p)), key=lambda n: -self.val.get(n, 0.0))
        chosen: list[str] = []
        for n in pl:
            if fits([self.pos[c] for c in chosen] + [self.pos[n]], self.n_slots):
                chosen.append(n)
        return chosen

    def total(self, held: dict[str, int], ended: dict[str, tuple[int, int]]) -> float:
        t = 0.0
        for p in self.periods:
            avail = frozenset([n for n, s in held.items() if s <= p] +
                              [n for n, (s, e) in ended.items() if s <= p <= e])
            t += self._day(p, avail)
        return t

    def centers(self, held: dict[str, int]) -> int:
        return sum(1 for n in held if self.is_c.get(n) and n not in self.unavailable)


@dataclass
class Move:
    day: int            # first scoring period the added player counts
    drop: str | None    # None = open roster spot
    add: str
    gain: float = 0.0   # marginal points vs the plan without this move (filled in after search)


def _children(ctx: Ctx, held, ended, streamable, pool, opens, first):
    """All legal one-move successors of a state."""
    drops = [d for d in held if d in streamable] + ([None] if opens > 0 else [])
    for f in pool:
        if f in held or f in ended:
            continue
        fdays = [p for p in ctx.periods if ctx.plays(f, p)]
        for d in drops:
            for day in fdays:
                if d is not None:
                    s = held[d]
                    if s > day or (s == day and s != first):
                        continue            # can't drop someone before he has started counting
                h, e = dict(held), dict(ended)
                if d is not None:
                    e[d] = (h.pop(d), day - 1)
                h[f] = day
                if ctx.is_c.get(f) and ctx.centers(h) > ctx.max_c:
                    continue
                yield Move(day, d, f), h, e


def plan(ctx: Ctx, roster: list[str], streamable: set[str], pool: list[str], adds: int,
         opens: int = 0, beam: int = 12, cost: float = 8.0, pool_size: int = 28) -> tuple[float, float, list[Move]]:
    """Best move sequence. Returns (base total, planned total, moves). beam=1 is the old greedy."""
    first = ctx.periods[0]
    held0 = {n: first for n in roster}
    base = ctx.total(held0, {})
    # keep the free-agent pool to the players who can matter: value x games left
    pool = sorted(pool, key=lambda f: -ctx.val.get(f, 0) * sum(ctx.plays(f, p) for p in ctx.periods))[:pool_size]
    frontier = [(base, held0, {}, [], opens)]
    best = (base, held0, {}, [], opens)
    seen = set()
    for _ in range(adds):
        kids = []
        for tot, held, ended, moves, op in frontier:
            stream_now = set(streamable) | {m.add for m in moves}
            for mv, h, e in _children(ctx, held, ended, stream_now, pool, op, first):
                key = (frozenset(h.items()), frozenset(e.items()))
                if key in seen:
                    continue
                seen.add(key)
                t = ctx.total(h, e)
                kids.append((t, h, e, moves + [mv], op - (mv.drop is None)))
        if not kids:
            break
        kids.sort(key=lambda k: -k[0])
        frontier = kids[:beam]
        for k in frontier:
            if k[0] - cost * len(k[3]) > best[0] - cost * len(best[3]):
                best = k
    tot, held, ended, moves, _ = best
    _marginals(ctx, held0, moves, tot)
    return base, tot, sorted(moves, key=lambda m: m.day)


def replay(ctx: Ctx, held0: dict[str, int], moves: list[Move]):
    held, ended = dict(held0), {}
    for m in moves:
        if m.drop is not None and m.drop in held:
            ended[m.drop] = (held.pop(m.drop), m.day - 1)
        held[m.add] = m.day
    return held, ended


def _marginals(ctx: Ctx, held0, moves: list[Move], tot: float) -> None:
    """Gain of each move = total with the plan minus total with that move (and anything chained on it) removed."""
    for i, m in enumerate(moves):
        rest, gone = [], {m.add}
        for j, x in enumerate(moves):
            if j == i:
                continue
            if x.drop in gone:              # chained on the removed move: the dropped player never arrived
                gone.add(x.add)
                continue
            rest.append(x)
        m.gain = tot - ctx.total(*replay(ctx, held0, rest))


# ---------------------------------------------------------------- limits and timing
def week_add_limit(days: dict[int, dt.date], period: int) -> int:
    """ESPN League B: one acquisition per scoring period = one per NBA game day in the matchup week."""
    wk = days[period].isocalendar()[:2]
    return sum(1 for p in days if days[p].isocalendar()[:2] == wk)


def hkt_window(ctx: Ctx, days: dict[int, dt.date], m: Move, held_from: int | None) -> str:
    """Plain-English HKT window for a move. NBA games for ET day D are played D+1 morning in HKT,
    first tip ~08:00 HKT, last game done ~14:00 HKT."""
    first_tip = days[m.day] + dt.timedelta(days=1)
    end = f"before {first_tip:%a %-d %b} ~08:00 HKT"
    if m.drop is None:
        return end
    prev = [p for p in ctx.periods if p < m.day and ctx.plays(m.drop, p) and (held_from is None or p >= held_from)]
    if not prev:
        return "now, " + end
    after = days[prev[-1]] + dt.timedelta(days=1)
    return f"after {after:%a %-d %b} ~14:00 HKT (his last game), {end}"
