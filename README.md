# Moneyball Fantasy NBA Agent (ESPN)

Stats-first help for two ESPN leagues in the 2026-27 season. Two configs, never mixed:

| Config | League | Format | My team | Status |
|---|---|---|---|---|
| `config/league_a.yaml` | BLR Dreaming FNBA (id 650703513) | 6-team H2H **9-cat** | Okc Champs 2027 | In season: category model, waiver + trade tools |
| `config/league_b.yaml` | Ball Don't Lie (id 1129175968) | 10-team H2H **points** | Okc champs 2027 | Drafted 20 Oct 2026 (pick 3). Weekly projection in progress |

Every report starts with the league name. Default mode is **recommend only**: the tool never adds, drops,
trades or changes a lineup. Every action you take is logged in `actions.log` (git-ignored).

## Setup

```bash
python3 -m pip install -r requirements.txt
python3 refresh.py            # ESPN game logs + injuries + ADP, ages; rebuilds the player values (~1 min)
python3 -m pytest -q tests    # 7 tests
```

### ESPN login cookie (private leagues)

Both leagues are private. Put your cookie in a `.env` file in the project root (template: `config/.env.example`):

1. Log in at fantasy.espn.com, press F12 → **Application** → **Cookies** → `https://fantasy.espn.com`.
2. Copy the value of `espn_s2` into `ESPN_S2=`. `ESPN_SWID` is optional (`espn_s2` alone is enough to read a league).

`.env` is git-ignored and the tool never prints it. Treat the value like a password; logging out of ESPN in that
browser ends it.

## Commands

| Command | What it does |
|---|---|
| `python3 refresh.py [--force]` | Pull ESPN player data (cached 12 h; past seasons 30 days) and rebuild `data/processed/league_b_board.csv` |
| `python3 draft.py` | League B live draft board (used on draft night; `h` for help) |
| `python3 mock_draft.py --slot N` | Practice draft against ADP bots |
| `python3 performance.py` | Scorecard vs reality: model accuracy (ours vs ESPN vs last season); every game of my players with **measured** context (blowout, OT, fouls/fouled out, ejection, techs, back-to-back, started vs bench, teammates out, shooting luck, ESPN news); minutes watch on undistorted games; points I left on my bench; every move judged on production since it happened |
| `python3 check_scoring.py` | Compare `league_b.yaml` scoring with ESPN's live league settings (exits 1 on any mismatch) |
| `python3 league_b_week.py --form --stream "A,B"` | League B: this week's score, projection vs opponent (incl. his likely streaming), the real add limit (used/left), and a beam-searched stream plan with HKT windows per move. `--auto-stream N`, `--beam 1` (= old greedy), `--cost`, `--include-today`, `--next` |
| `python3 playoffs.py --league b [--boost 150]` | Monte Carlo playoff odds for every team (20k seasons) and the swing of each of my remaining weeks; `--league a` = race for the 1st seed |
| `python3 league_a_trade.py --give "A" --get "B,C" [--week]` | League A trade checker: any size, forced drops tried automatically, both sides scored, last-10 form for everyone involved, optional this-week effect |
| `python3 league_a_week.py --claims 2 --drops "A,B" --open 1` | League A: this week's category projection vs opponent, and the waiver claims that flip the most categories |
| `python3 league_b_trades.py --give "Paul Reed" --with "A,B"` | League B: trades that raise my rest-of-season points and look fair by draft position |
| `python3 activity.py` | All moves in both leagues incl. cancelled claims (ESPN hides other teams' pending claims) |
| `python3 league_a.py --sync` | Pull League A rosters + free-agent/waiver list from ESPN, then write `reports/league_a_<date>.md` |
| `python3 league_a.py` | League A report from the last sync: category ranks, per-player z-scores, waiver adds, trade ideas |
| `python3 league_a.py --eval Toronto "Brunson,McDaniels" "Jamal Murray,Mikal Bridges"` | Score any trade or counter in about a second: new rank, category changes, ACCEPT/DECLINE |

## How players are valued

All numbers come from real game logs (ESPN, 3 seasons, ~78k player-games). ESPN's own projections are used only
for rookies with no NBA games (shaded −10%, flagged `ROOKIE/NO-DATA`).

* **Per-minute production** blended 2025-26 (60%) / 2024-25 (28%) / 2023-24 (12%), shrunk toward a bench-level
  baseline when the sample is small.
* **Minutes**: season blend 75% + last 20 games 25%, with an age adjustment.
* **Age**: young players +1–4% per minute; 31+ decline gently.
* **This season's games** join the blend weighted per minute played (`current_season_weight`), so two games
  barely move a projection and thirty dominate it. Rookies shrink toward ESPN's line (600 min, 10 games for minutes).
* **Judged against reality**: the preseason board is frozen in `data/processed/history/` and
  `performance.py` grades it (and ESPN's projection) on actual results.
* **Games**: 3-season games-played history, regressed toward the league norm, minus current injury
  (OUT = −15 games unless overridden in config) and suspensions.

### League B (points)

Exact league weights, as ESPN actually scores them: FGM +2, FGA −1, FTM +1, FTA −1, 3PM +1, OREB +1, REB +1.5,
AST +2.5, STL +4, BLK +4, TO −2, TF −1, PTS +1, DD +4, TD +7.5, QD +10. Missed 3s and missed free throws have
no extra penalty (FTMI / 3PMI are not in ESPN's settings; a missed FT is −1, a missed 3 is −1).
`python3 check_scoring.py` compares the config with ESPN's live settings.
DD/TD/QD rates are counted from game logs. Season value = FP/G × projected games; VORP = value minus the best
player at the same position left after 130 picks.

`src/weekly.py` projects a matchup week: games per player from ESPN's pro schedule
(`data/raw/pro_schedule_2027.json`) and a daily lineup that fits PG/SG/SF/PF/C/G/F + 3 UTIL.

### League A (9-cat)

Per-game z-scores in FG%, FT%, 3PM, REB, AST, STL, BLK, TO, PTS. FG% and FT% are scored by volume impact
(makes above league average × attempts). TO is inverted. Teams are compared by expected categories won per week
against the other five teams. Trade ideas must (1) help me, (2) look like a win to the other manager by ESPN draft
position (convex, star-weighted), and (3) still help me if players miss games at their history-based rate.

## Analytics engine (Dec 2026 upgrade)

* **Stream search** (`src/streams.py`): beam search over chains of add/drop moves (e.g. a one-day stream
  followed by a second stream in the same roster spot). Each add must earn `--cost` points (default 8).
  Daily lineups are memoised, so a full 7-add week plans in ~10 s. Tested against brute force.
* **Add limit**: one per NBA game day in the matchup week (7 / 6 / 4), read with ESPN's used count.
* **Opponent streaming**: his adds per week over the last 4 weeks, scaled to the days left, played
  through the same search on his weakest/OUT players, discounted to 60%. Margin target +70.
* **League A form model**: per-game stats blended with the last 10 games, shrunk by sample size
  (35% weight at 10 games; `LEAGUE_A_FORM=0` turns it off). Catches role changes early.
* **Season simulator** (`src/sim.py`): points league = Normal weekly scores (season/last-4 blend,
  scaled by game days); category league = 9 category coin flips per matchup from projected totals.
  Leverage = playoff (or 1st-seed) % if I win a week minus if I lose it.

## League rules (read from ESPN settings)

| | League A | League B |
|---|---|---|
| Waivers | FAAB $200, min $1, processed **daily 09:00 ET (21:00 HKT)** (was Sunday only until 2 Nov); dropped players wait ≥48 h | Rolling order that **never resets**; a claim sends you last; 1-day waiver period |
| Add limit | none | **7 per 7-day matchup** (scaled to matchup length; any number on one day) |
| IR | 2 | 1 |
| Position limit | none | **max 3 centers** (by ESPN primary position) |
| Trade deadline / review | 6 Apr 2027 / 1 day, 4 vetoes | 20 Feb 2027 (01:00 HKT) / 1 day, 4 vetoes |

## Files

```
config/            league_a.yaml, league_b.yaml, .env.example
data/raw/          ESPN + Basketball Reference downloads (git-ignored), league settings, pro schedule, scoreboards
data/processed/    league_b_board.csv (all player values), replacement levels
data/league_a_rosters/  espn_rosters.yaml (latest ESPN sync), rosters.yaml + screenshot (draft day)
data/league_b_rosters/  draft_results_2026-10-20.json (all 130 picks, matches ESPN)
reports/           league_a_<date>.md, league_b_draft_queue.md, day1_recap_2026-10-20.md
src/               common, espn_public, espn_league, bbref, projections, draft, categories, weekly
```

## Data sources

| Source | Used for | Status |
|---|---|---|
| ESPN public fantasy feed | game logs, injuries, positions, ADP | works |
| ESPN private league API (cookie) | rosters, waivers, transactions, scores, draft results | works. Picks are hidden **during** a live draft |
| Basketball Reference (1 page/season, cached 30 days) | ages | works (fetched with `curl`; it blocks python-requests) |
| `nba_api` / stats.nba.com | usage, tracking | blocked from cloud servers; not used |

## What works and what doesn't yet

Works:
* League B draft board, autodraft queue, mock drafts (done; draft finished 20 Oct)
* League A ESPN sync, category report, waiver suggestions, trade search, `--eval` for counters
* League B week planner with beam-searched streams, real add limits and opponent streaming
* Playoff / 1st-seed simulator for both leagues; League A trade checker; form-weighted League A model

Not yet / known limits:
* **No scheduled refresh** yet (`refresh.py` runs by hand). Planned: daily, before League A waivers (21:00 HKT).
* `refresh.py` does not re-download the pro schedule; it was fetched once into `data/raw/pro_schedule_2027.json`.
* No rolling 7/14/30-day form or changelog yet (performance.py covers actual-vs-projected so far).
* Category simulator assumes the 9 categories are independent and projections are right on average;
  it is overconfident when rosters change (injuries, trades). Treat 1st-seed % as a ranking, not a promise.
* Opponent streaming uses his recent add rate; it can't see what he plans.
* Games projection is too harsh on players coming back from one long injury (e.g. Tatum projects 45 G).
* Rosters in `league_a.yaml` / `league_b` draft file are draft-day snapshots; use `--sync` for current rosters.
* Auto mode (lineup changes without approval) is not built; `auto_mode: false` in both configs.
