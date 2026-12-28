"""Season simulators (Monte Carlo) for both leagues. Pure functions; ESPN loading is in playoffs.py.

League B (points): each team's weekly score ~ Normal(mu, sd), mu = blend of season mean and the last
4 weeks (current form), scaled by the week's NBA game days (4-day All-Star weeks score less).
Standings: wins, then points for (ESPN tiebreak here is H2H record; points-for is a close proxy and is
what ESPN shows when H2H is tied or unplayed).

League A (9-cat): each matchup is 9 independent category coin-flips with p = Phi(d / (1.5 sd_cat)),
the same win model as src/categories.LeagueA.score. Standings by category win% (ties = half).
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict

import numpy as np


def points_sim(records: dict, scores: dict, remaining: list[tuple[int, int, int]], week_days: dict[int, int],
               n_playoff: int = 4, sims: int = 20000, boost: dict | None = None, seed: int = 7,
               live: dict | None = None, live_frac: float = 1.0, n_target: int | None = None) -> dict:
    """records: team -> (wins, losses, points_for); scores: team -> list of weekly scores (completed weeks);
    remaining: (week, home, away); week_days: week -> NBA game days; boost: team -> extra pts/week.
    live: team -> points already scored in the first remaining week (that week then only has live_frac left)."""
    rng = np.random.default_rng(seed)
    boost = boost or {}
    teams = list(records)
    mu, sd = {}, {}
    for t in teams:
        s = np.array(scores.get(t) or [0.0])
        recent = s[-4:]
        mu[t] = 0.5 * s.mean() + 0.5 * recent.mean() + boost.get(t, 0.0)
        sd[t] = max(s.std(ddof=1) if len(s) > 1 else 200.0, 80.0)
    first_week = min((w for w, _, _ in remaining), default=None)
    made = Counter()
    finish = defaultdict(Counter)
    # team -> week -> [[target hit | won week, n], [target hit | lost week, n]]
    lev_by_week: dict = defaultdict(lambda: defaultdict(lambda: [[0, 0], [0, 0]]))
    for _ in range(sims):
        w = {t: records[t][0] for t in teams}
        pf = {t: float(records[t][2]) for t in teams}
        results = []
        for wk, h, a in remaining:
            scale = week_days.get(wk, 7) / 7
            frac = live_frac if (live and wk == first_week) else 1.0
            x = rng.normal(mu[h] * scale * frac, sd[h] * math.sqrt(scale * frac)) + ((live or {}).get(h, 0) if frac < 1 else 0)
            y = rng.normal(mu[a] * scale * frac, sd[a] * math.sqrt(scale * frac)) + ((live or {}).get(a, 0) if frac < 1 else 0)
            pf[h] += x
            pf[a] += y
            win = h if x > y else a
            w[win] += 1
            results.append((wk, h, a, win))
        order = sorted(teams, key=lambda t: (-w[t], -pf[t]))
        top = set(order[:n_playoff])
        tgt = set(order[:n_target or n_playoff])
        for i, t in enumerate(order):
            finish[t][i + 1] += 1
            made[t] += t in top
        for wk, h, a, win in results:
            for t in (h, a):
                slot = lev_by_week[t][wk][0 if win == t else 1]
                slot[0] += t in tgt
                slot[1] += 1
    return _summary(teams, made, finish, lev_by_week, sims)


def cats_sim(records: dict, totals: dict, cat_sd: dict, remaining: list[tuple[int, int, int]],
             cats: list[str], n_playoff: int = 4, sims: int = 20000, seed: int = 7, n_target: int | None = None) -> dict:
    """records: team -> (cat wins, cat losses, cat ties); totals: team -> projected weekly category totals."""
    rng = np.random.default_rng(seed)
    teams = list(records)
    pw = {}
    for wk, h, a in remaining:
        ps = []
        for c in cats:
            d = (totals[h][c] - totals[a][c]) / (cat_sd[c] * 1.5)
            if c == "TO":
                d = -d
            ps.append(0.5 * (1 + math.erf(d / math.sqrt(2))))
        pw[(wk, h, a)] = np.array(ps)
    made = Counter()
    finish = defaultdict(Counter)
    lev_by_week: dict = defaultdict(lambda: defaultdict(lambda: [[0, 0], [0, 0]]))
    for _ in range(sims):
        w = {t: float(records[t][0]) for t in teams}
        l = {t: float(records[t][1]) for t in teams}
        tie = {t: float(records[t][2]) for t in teams}
        res = []
        for key, p in pw.items():
            wk, h, a = key
            hw = int((rng.random(len(p)) < p).sum())
            w[h] += hw
            l[h] += len(p) - hw
            w[a] += len(p) - hw
            l[a] += hw
            res.append((wk, h, a, h if hw >= 5 else a))
        pct = {t: (w[t] + 0.5 * tie[t]) / max(w[t] + l[t] + tie[t], 1) for t in teams}
        order = sorted(teams, key=lambda t: -pct[t])
        top = set(order[:n_playoff])
        tgt = set(order[:n_target or n_playoff])
        for i, t in enumerate(order):
            finish[t][i + 1] += 1
            made[t] += t in top
        for wk, h, a, win in res:
            for t in (h, a):
                slot = lev_by_week[t][wk][0 if win == t else 1]
                slot[0] += t in tgt
                slot[1] += 1
    return _summary(teams, made, finish, lev_by_week, sims)


def _summary(teams, made, finish, lev_by_week, sims) -> dict:
    out = {}
    for t in teams:
        lev = {}
        for wk, ((mw, nw), (ml, nl)) in sorted(lev_by_week[t].items()):
            pw = mw / nw if nw else float("nan")
            pl = ml / nl if nl else float("nan")
            lev[wk] = (pw, pl)
        out[t] = {"playoff": made[t] / sims, "first": finish[t][1] / sims,
                  "finish": {k: v / sims for k, v in sorted(finish[t].items())},
                  "leverage": lev}
    return out
