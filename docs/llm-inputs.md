# Touchline LLM Inputs Audit (Read-Only)

- **Audit date (`as_of`):** `2026-11-29`
- **Repository commit audited:** `561e775` (`main`)
- **Prompt version:** `PROMPT_VERSION = "v1.1"` (`etl/src/touchline/llm/service.py`)
- **Default LLM model:** `gemini-3.5-flash-lite` (selected in [`docs/llm-model-eval.md`](llm-model-eval.md); tokenizer verified via Gemini's read-only `:countTokens` API)
- **Database audited:** `data/db/touchline.sqlite` (`82.81 MB`, 64,985 matches across 17 seasons `2010-11`–`2026-27`, Tier 1 + Tier 2; Option 2 default: FotMob & Understat disabled, `FOOTBALL_DATA_ORG_KEY` unset in latest local run)
- **Plan-approval issue (`needs-human`):** `#64` (`[A18]`) — proposed upgrade issues `#65`–`#70` (`[A19]`–`[A24]`)

> **Core takeaway:** The statistical baseline (`TouchlineDixonColesModel` + Tier 1+2 `Elo` + `XgRateModel`) and player models (`FormRating`, `ProbableXI`, `ScorerAllocator`) read rich historical tables in SQLite, **but the LLM sees only a compressed pre-match summary**. Specifically, **60.7% of the prompt JSON (`1,884 / 3,105` tokens)** is spent on `lineups` and `top_scorer_candidates`, while the LLM receives **zero individual past matches**, **zero 15-minute goal-timing buckets**, **zero per-player recent match lines**, and only a **bare (and currently stale/incomplete) `coach_name`**.

---

## 1. Real Premier League Example & Exact Token Count

- **Fixture:** Everton vs Liverpool (`eng-premier-league:2026-27:everton:vs:liverpool`)
- **Competition / Round:** Premier League (`PL`), `2026-27`, Matchweek 12
- **Kickoff (UTC):** `2026-11-29T12:00:00Z` at `Hill Dickinson Stadium`
- **Baseline verification:** Matches `data/exports/match/PL_2026-2027_everton_vs_liverpool.json` to 6 decimal places (`home_win=0.260446`, `draw=0.270367`, `away_win=0.469187`, `expected_goals=1.108–1.563`, `predicted_score=1-1` at `12.90%`, `confidence_tier="low"`).

### 1.1 Exact Token Counts (`gemini-3.5-flash-lite:countTokens`, `PROMPT_VERSION = "v1.1"`)

| Prompt Component | `en` Tokens | `en` Chars | Share of Total Input | Notes |
| --- | ---: | ---: | ---: | --- |
| `system_prompt` | **468** | 2,030 | 12.4% | Invariants, JSON rules, honest-framing checklist (`confidence_tier='low'`) |
| `user_prompt` header (before JSON) | **205** | 717 | 5.4% | Language tag, mandatory `why` checklist, inline JSON schema string |
| `MatchFeaturePack.to_llm_prompt_dict()` compact JSON | **3,105** | 8,235 | 82.2% | Wire format: `json.dumps(payload, ensure_ascii=False, separators=(",", ":"))` |
| **Total `user_prompt`** (`header + JSON`) | **3,310** | 8,952 | 87.6% | — |
| **Full prompt (`system + user`, `en`)** | **3,777** | 10,982 | **100.0%** | Plus ~150–250 tokens of native `responseJsonSchema` framing in `:generateContent` |
| Full prompt (`ru`) | **3,783** | 10,986 | — | +6 tokens vs `en` (Cyrillic phrases in system/user instructions) |
| Full prompt (`kk`) | **3,798** | 11,018 | — | +21 tokens vs `en` (Cyrillic Kazakh phrases in system/user instructions) |

*Comparison with [`docs/llm-model-eval.md`](llm-model-eval.md):* The earlier 90-prediction benchmark ran on `PROMPT_VERSION = "v1.0"` (before `#55` added `predicted_score_probability`, `confidence_tier`, `scoreline_entropy`, and honest-framing instructions) and averaged **3,569 input tokens / 443 output tokens** on `gemini-3.5-flash-lite` (including native `responseJsonSchema`). `v1.1` adds roughly `+200–350` input tokens.

#### Per-Section Token Breakdown Inside `to_llm_prompt_dict()` (`3,105` tokens total)

| Top-Level JSON Section | Tokens | Chars | Share of JSON | Observation |
| --- | ---: | ---: | ---: | --- |
| `lineups` (`home` + `away`, 22 players) | **1,198** | 3,081 | **38.6%** | Largest block; repeats `id`, `name`, `position`, `line`, `slot`, `start_probability`, `form_rating` |
| `top_scorer_candidates` (`home` + `away`, 12 players) | **686** | 1,728 | **22.1%** | Mostly duplicates starters already present in `lineups` |
| `away` (`TeamFeatureSummary` + 3 absences) | 324 | 1,004 | 10.4% | 17 fields + 3 estimated absence notes |
| `baseline` | 275 | 683 | 8.9% | Probabilities, top-5 scorelines, xG, confidence tier, model weights |
| `home` (`TeamFeatureSummary` + 1 absence) | 201 | 565 | 6.5% | 17 fields + 1 estimated absence note |
| `recent_prediction_feedback` | 152 | 438 | 4.9% | Global `n=9` evals; `0` evaluated matches for Everton and Liverpool |
| `predicted_scorers` (2 events) | 95 | 260 | 3.1% | Coherent scenario (`86'` Isak, `87'` Barry) |
| `match` | 93 | 239 | 3.0% | Fixture ID, league, season, matchweek, kickoff, venue |
| `head_to_head` | 62 | 145 | 2.0% | 6 aggregate counters for last 5 meetings |
| `data_gaps` | 25 | 74 | 0.8% | `["shot_xg","player_xg","player_xa","injuries","suspensions"]` |
| `lineup_status` | 9 | 28 | 0.3% | `"probable"` |

*(Individual section token counts sum to 3,120 vs 3,105 together due to JSON wrapper punctuation and BPE boundary merges.)*

---

### 1.2 Exact System Prompt (`en`, `PROMPT_VERSION = "v1.1"`)

```text
You are Touchline's football match analyst. Return ONLY a single valid JSON object matching the exact schema requested. Never invent statistics, injuries, or players outside the provided feature pack. Never mention bookmakers, odds, or betting. Never add confidence or confidence_tier keys (confidence is strictly deterministic). Hard invariants:
1. predicted_score MUST be one of baseline.top_scorelines (top 5).
2. probabilities MUST be copied verbatim from baseline.probabilities.
3. predicted_scorers MUST contain exact goal counts matching predicted_score for home and away, using ONLY player_id/player_name present in lineups or top_scorer_candidates, sorted chronologically with minute in 1..90 and added_time null or 1..5 (total <= 95).
4. Write key_factors[*].label and why strictly in English. Each key_factors[*].label MUST be a short UI chip (2-6 words, strictly <= 60 characters, 2-4 chips total) with a unique ASCII snake_case id (e.g. home_edge, form_gap). Write why as 2-3 crisp plain-language sentences (<= 500 characters) citing concrete grounded facts from the feature pack. Avoid betting/wagering terminology (including idioms like 'ставка' in Russian). When keeping baseline.predicted_score, reuse the exact predicted_scorers list from the feature pack verbatim.
5. Honest framing (REQUIRED): In why, cite the baseline outcome probabilities as '%' percentages, stay consistent with the deterministic confidence tier ('low'), and explicitly describe projected scorers/minutes using the phrase 'illustrative scenario'. For 'low' and 'medium' confidence, NEVER use certainty language ('will win', 'guaranteed', 'certain', 'no doubt', 'точно победит', 'гарантированно', 'сөзсіз жеңеді', 'кепілді').
6. If recent_prediction_feedback is non-null and records recent missed predictions or goal-scoring bias for either club, learn from those misses by choosing a calibrated scoreline inside baseline.top_scorelines and noting upset/vulnerability risk in why (while keeping probabilities copied verbatim from baseline).
```

---

### 1.3 Exact User Prompt Header (`en`)

```text
Target language: English (code: en).
Mandatory `why` checklist: (a) cite baseline probabilities with '%' (home 26%, draw 27%, away 47%), (b) align tone with deterministic confidence_tier='low' (never use certainty language if low or medium), (c) include the exact phrase 'illustrative scenario' for projected scorers/minutes.
Required JSON schema:
{"predicted_score": {"home": int, "away": int}, "probabilities": {"home_win": float, "draw": float, "away_win": float}, "predicted_scorers": [{"player_id": str, "player_name": str, "team": "home"|"away", "minute": int, "added_time": int|null, "confidence": float}], "key_factors": [{"id": str, "label": str}], "why": str}

Grounded feature pack (use ONLY these facts):
```

---

### 1.4 Exact User-Prompt JSON (`MatchFeaturePack.to_llm_prompt_dict()`)

*(Pretty-printed below for readability; on the wire `service.py` serializes this exact object compactly with `separators=(",", ":")`, `8,235` chars / `3,105` tokens.)*

```json
{
  "match": {
    "match_id": "eng-premier-league:2026-27:everton:vs:liverpool",
    "competition_code": "PL",
    "competition_name": "Premier League",
    "season_id": "2026-27",
    "matchweek": 12,
    "kickoff_utc": "2026-11-29T12:00:00Z",
    "venue": "Hill Dickinson Stadium"
  },
  "home": {
    "club_id": "everton",
    "club_name": "Everton",
    "short_name": "Everton",
    "league_position": 9,
    "played": 11,
    "points": 16,
    "goal_difference": -2,
    "last_5_form": [
      "L",
      "W",
      "W",
      "L",
      "L"
    ],
    "recent_goals_for_avg": 0.8,
    "recent_goals_against_avg": 1.8,
    "recent_xg_for_avg": 0.97,
    "recent_xg_against_avg": 1.78,
    "venue_split_ppg": 2.0,
    "elo_rating": 1562.9,
    "rest_days": 6,
    "coach_name": "David Moyes",
    "absences": [
      {
        "player_id": "espn-155226",
        "player_name": "James Tarkowski",
        "category": "suspension",
        "status_flag": "estimated",
        "reason": "Estimated suspension: red card in most recent league match."
      }
    ]
  },
  "away": {
    "club_id": "liverpool",
    "club_name": "Liverpool",
    "short_name": "Liverpool",
    "league_position": 4,
    "played": 11,
    "points": 21,
    "goal_difference": 8,
    "last_5_form": [
      "W",
      "W",
      "L",
      "W",
      "W"
    ],
    "recent_goals_for_avg": 2.2,
    "recent_goals_against_avg": 0.6,
    "recent_xg_for_avg": 2.18,
    "recent_xg_against_avg": 1.28,
    "venue_split_ppg": 2.6,
    "elo_rating": 1679.5,
    "rest_days": 7,
    "coach_name": "Arne Slot",
    "absences": [
      {
        "player_id": "espn-274632",
        "player_name": "Ryan Gravenberch",
        "category": "absence_unexplained",
        "status_flag": "estimated",
        "reason": "Estimated unavailable: started 3/6 prior matches, absent from last 2 matchday squads."
      },
      {
        "player_id": "espn-249299",
        "player_name": "Alexis Mac Allister",
        "category": "card_risk",
        "status_flag": "estimated",
        "reason": "Estimated caution risk: 4 league yellow cards (1 away from 5-card threshold)."
      },
      {
        "player_id": "espn-328238",
        "player_name": "Bradley Barcola",
        "category": "card_risk",
        "status_flag": "estimated",
        "reason": "Estimated caution risk: 4 league yellow cards (1 away from 5-card threshold)."
      }
    ]
  },
  "head_to_head": {
    "meetings_count": 5,
    "home_club_wins": 1,
    "draws": 1,
    "away_club_wins": 3,
    "last_meeting_date": "2026-04-19",
    "last_meeting_score": "1-2"
  },
  "baseline": {
    "model_name": "touchline_hybrid_dc",
    "predicted_score": {
      "home": 1,
      "away": 1
    },
    "predicted_score_probability": 0.128991,
    "probabilities": {
      "home_win": 0.260446,
      "draw": 0.270367,
      "away_win": 0.469187
    },
    "top_scorelines": [
      {
        "score": {
          "home": 1,
          "away": 1
        },
        "probability": 0.128991
      },
      {
        "score": {
          "home": 0,
          "away": 1
        },
        "probability": 0.098957
      },
      {
        "score": {
          "home": 1,
          "away": 2
        },
        "probability": 0.093626
      },
      {
        "score": {
          "home": 0,
          "away": 2
        },
        "probability": 0.084492
      },
      {
        "score": {
          "home": 0,
          "away": 0
        },
        "probability": 0.078362
      }
    ],
    "expected_goals": {
      "home": 1.108,
      "away": 1.563
    },
    "confidence": 0.4692,
    "confidence_tier": "low",
    "scoreline_entropy": 2.9252,
    "xg_source_used": "football_data_co_uk",
    "dc_weight_used": 0.65,
    "xg_weight_used": 0.35
  },
  "lineup_status": "probable",
  "lineups": {
    "home": {
      "formation": "4-2-3-1",
      "players": [
        {
          "player": { "id": "espn-159443", "name": "Jordan Pickford" },
          "position": "GK",
          "line": 0,
          "slot": 1,
          "start_probability": 0.928,
          "form_rating": 6.24
        },
        {
          "player": { "id": "espn-262594", "name": "Vitaliy Mykolenko" },
          "position": "DF",
          "line": 1,
          "slot": 1,
          "start_probability": 0.861,
          "form_rating": 6.6
        },
        {
          "player": { "id": "espn-286965", "name": "Jarrad Branthwaite" },
          "position": "DF",
          "line": 1,
          "slot": 2,
          "start_probability": 0.823,
          "form_rating": 6.55
        },
        {
          "player": { "id": "espn-311963", "name": "Merlin Röhl" },
          "position": "DF",
          "line": 1,
          "slot": 3,
          "start_probability": 0.764,
          "form_rating": 6.36
        },
        {
          "player": { "id": "espn-283586", "name": "Jake O'Brien" },
          "position": "DF",
          "line": 1,
          "slot": 4,
          "start_probability": 0.515,
          "form_rating": 6.18
        },
        {
          "player": { "id": "espn-378458", "name": "Harrison Armstrong" },
          "position": "MF",
          "line": 2,
          "slot": 1,
          "start_probability": 0.928,
          "form_rating": 5.93
        },
        {
          "player": { "id": "espn-276220", "name": "James Garner" },
          "position": "MF",
          "line": 2,
          "slot": 2,
          "start_probability": 0.928,
          "form_rating": 5.83
        },
        {
          "player": { "id": "espn-368864", "name": "Tyrique George" },
          "position": "MF",
          "line": 3,
          "slot": 1,
          "start_probability": 0.722,
          "form_rating": 6.2
        },
        {
          "player": { "id": "espn-252389", "name": "Kiernan Dewsbury-Hall" },
          "position": "MF",
          "line": 3,
          "slot": 2,
          "start_probability": 0.928,
          "form_rating": 6.68
        },
        {
          "player": { "id": "espn-291307", "name": "Brennan Johnson" },
          "position": "MF",
          "line": 3,
          "slot": 3,
          "start_probability": 0.342,
          "form_rating": 5.97
        },
        {
          "player": { "id": "espn-301166", "name": "Thierno Barry" },
          "position": "FW",
          "line": 4,
          "slot": 1,
          "start_probability": 0.928,
          "form_rating": 7.13
        }
      ]
    },
    "away": {
      "formation": "4-2-3-1",
      "players": [
        {
          "player": { "id": "espn-196876", "name": "Alisson Becker" },
          "position": "GK",
          "line": 0,
          "slot": 1,
          "start_probability": 0.928,
          "form_rating": 7.13
        },
        {
          "player": { "id": "espn-323110", "name": "Milos Kerkez" },
          "position": "DF",
          "line": 1,
          "slot": 1,
          "start_probability": 0.885,
          "form_rating": 7.24
        },
        {
          "player": { "id": "espn-157892", "name": "Virgil van Dijk" },
          "position": "DF",
          "line": 1,
          "slot": 2,
          "start_probability": 0.928,
          "form_rating": 7.14
        },
        {
          "player": { "id": "espn-355980", "name": "Jérémy Jacquet" },
          "position": "DF",
          "line": 1,
          "slot": 3,
          "start_probability": 0.928,
          "form_rating": 7.2
        },
        {
          "player": { "id": "espn-270821", "name": "Ronald Araujo" },
          "position": "DF",
          "line": 1,
          "slot": 4,
          "start_probability": 0.928,
          "form_rating": 7.22
        },
        {
          "player": { "id": "espn-257206", "name": "Dominik Szoboszlai" },
          "position": "MF",
          "line": 2,
          "slot": 1,
          "start_probability": 0.624,
          "form_rating": 7.37
        },
        {
          "player": { "id": "espn-249299", "name": "Alexis Mac Allister" },
          "position": "MF",
          "line": 2,
          "slot": 2,
          "start_probability": 0.885,
          "form_rating": 6.58
        },
        {
          "player": { "id": "espn-328238", "name": "Bradley Barcola" },
          "position": "MF",
          "line": 3,
          "slot": 1,
          "start_probability": 0.928,
          "form_rating": 6.82
        },
        {
          "player": { "id": "espn-303748", "name": "Florian Wirtz" },
          "position": "MF",
          "line": 3,
          "slot": 2,
          "start_probability": 0.928,
          "form_rating": 7.72
        },
        {
          "player": { "id": "espn-249524", "name": "Cody Gakpo" },
          "position": "MF",
          "line": 3,
          "slot": 3,
          "start_probability": 0.527,
          "form_rating": 6.94
        },
        {
          "player": { "id": "espn-235662", "name": "Alexander Isak" },
          "position": "FW",
          "line": 4,
          "slot": 1,
          "start_probability": 0.861,
          "form_rating": 7.06
        }
      ]
    }
  },
  "predicted_scorers": [
    {
      "player": { "id": "espn-235662", "name": "Alexander Isak" },
      "team": "away",
      "minute": 86,
      "added_time": null,
      "confidence": 0.375
    },
    {
      "player": { "id": "espn-301166", "name": "Thierno Barry" },
      "team": "home",
      "minute": 87,
      "added_time": null,
      "confidence": 0.372
    }
  ],
  "top_scorer_candidates": {
    "home": [
      {
        "player_id": "espn-301166",
        "player_name": "Thierno Barry",
        "position": "FW",
        "is_starter": true,
        "anytime_goal_prob": 0.3724,
        "form_rating": 7.13
      },
      {
        "player_id": "espn-252389",
        "player_name": "Kiernan Dewsbury-Hall",
        "position": "MF",
        "is_starter": true,
        "anytime_goal_prob": 0.1697,
        "form_rating": 6.68
      },
      {
        "player_id": "espn-378458",
        "player_name": "Harrison Armstrong",
        "position": "MF",
        "is_starter": true,
        "anytime_goal_prob": 0.083,
        "form_rating": 5.93
      },
      {
        "player_id": "espn-368864",
        "player_name": "Tyrique George",
        "position": "MF",
        "is_starter": true,
        "anytime_goal_prob": 0.0818,
        "form_rating": 6.2
      },
      {
        "player_id": "espn-276220",
        "player_name": "James Garner",
        "position": "MF",
        "is_starter": true,
        "anytime_goal_prob": 0.0604,
        "form_rating": 5.83
      },
      {
        "player_id": "espn-286965",
        "player_name": "Jarrad Branthwaite",
        "position": "DF",
        "is_starter": true,
        "anytime_goal_prob": 0.0402,
        "form_rating": 6.55
      }
    ],
    "away": [
      {
        "player_id": "espn-235662",
        "player_name": "Alexander Isak",
        "position": "FW",
        "is_starter": true,
        "anytime_goal_prob": 0.3746,
        "form_rating": 7.06
      },
      {
        "player_id": "espn-303748",
        "player_name": "Florian Wirtz",
        "position": "MF",
        "is_starter": true,
        "anytime_goal_prob": 0.2206,
        "form_rating": 7.72
      },
      {
        "player_id": "espn-257206",
        "player_name": "Dominik Szoboszlai",
        "position": "MF",
        "is_starter": true,
        "anytime_goal_prob": 0.1683,
        "form_rating": 7.37
      },
      {
        "player_id": "espn-249299",
        "player_name": "Alexis Mac Allister",
        "position": "MF",
        "is_starter": true,
        "anytime_goal_prob": 0.1617,
        "form_rating": 6.58
      },
      {
        "player_id": "espn-249524",
        "player_name": "Cody Gakpo",
        "position": "MF",
        "is_starter": true,
        "anytime_goal_prob": 0.0802,
        "form_rating": 6.94
      },
      {
        "player_id": "espn-328238",
        "player_name": "Bradley Barcola",
        "position": "MF",
        "is_starter": true,
        "anytime_goal_prob": 0.0773,
        "form_rating": 6.82
      }
    ]
  },
  "recent_prediction_feedback": {
    "global_evaluated_count": 9,
    "global_outcome_hit_rate": 0.3333,
    "global_avg_rps": 0.2179,
    "home_club_feedback": {
      "club_id": "everton",
      "evaluated_matches": 0,
      "outcome_hits": 0,
      "exact_score_hits": 0,
      "avg_rps": null,
      "mean_goal_error": null,
      "recent_misses": []
    },
    "away_club_feedback": {
      "club_id": "liverpool",
      "evaluated_matches": 0,
      "outcome_hits": 0,
      "exact_score_hits": 0,
      "avg_rps": null,
      "mean_goal_error": null,
      "recent_misses": []
    }
  },
  "data_gaps": [
    "shot_xg",
    "player_xg",
    "player_xa",
    "injuries",
    "suspensions"
  ]
}
```

---

## 2. Field-by-Field Reference (LLM-Visible vs Python-Only)

### 2.1 Every Field Sent to the LLM (`MatchFeaturePack.to_llm_prompt_dict()`)

| Field Path | Source Table & Adapter(s) | Time Window & Season Scope | How It Is Computed | Example (Everton vs Liverpool) | LLM Visibility |
| --- | --- | --- | --- | --- | --- |
| `match.match_id` | `matches` (`openfootball`, `espn`, `football_data_co_uk`, `football_data_org`) | Target fixture | Canonical deterministic ID `{comp}:{season}:{home}:vs:{away}` | `"eng-premier-league:2026-27:everton:vs:liverpool"` | **LLM sees** |
| `match.competition_code`, `match.competition_name` | `config.COMPETITIONS_BY_ID` | Static registry | Competition lookup from `matches.competition_id` | `"PL"`, `"Premier League"` | **LLM sees** |
| `match.season_id`, `match.matchweek`, `match.kickoff_utc`, `match.venue` | `matches` (`openfootball`, `espn`, `football_data_org`) | Target fixture | Direct fixture columns (`venue` merged ESPN / fdorg) | `"2026-27"`, `12`, `"2026-11-29T12:00:00Z"`, `"Hill Dickinson Stadium"` | **LLM sees** |
| `{home,away}.club_id`, `club_name`, `short_name` | `clubs` (`canonical_clubs.py`) | Static registry | Canonical slug & display names | `"everton"`, `"Everton"`, `"Everton"` | **LLM sees** |
| `{home,away}.league_position`, `played`, `points`, `goal_difference` | `matches` (`espn`, `football_data_co_uk`, `openfootball`) | **All finished current-season matches** (`match_date < as_of_date`, same `competition_id` + `season_id`) | Leak-free standings table sorted by `(-points, -gd, -gf, club_id)` (`_compute_standings_as_of`) | Home: `9`, `11`, `16`, `-2`; Away: `4`, `11`, `21`, `8` | **LLM sees** |
| `{home,away}.last_5_form` | `matches` (`espn`, `football_data_co_uk`) | **Last 5 finished matches, current season only** (`match_date < as_of_date`) | Ordered most-recent-first (`'W'`/`'D'`/`'L'`), no opponents/venues/scores | Home: `["L","W","W","L","L"]`; Away: `["W","W","L","W","W"]` | **LLM sees** (results only; match details hidden) |
| `{home,away}.recent_goals_for_avg`, `recent_goals_against_avg` | `matches` | **Last 5 finished matches, current season only** | Arithmetic mean of goals scored / conceded across `idx < 5`, rounded to 2 dp | Home: `0.8`, `1.8`; Away: `2.2`, `0.6` | **LLM sees** |
| `{home,away}.recent_xg_for_avg`, `recent_xg_against_avg` | `match_team_stats` (`football_data_co_uk` `HxG`/`AxG` only) | **Up to last 5 matches, current season only** (only rows where `xg` is non-null; raises `ValueError` on mixed `xg_source`) | Arithmetic mean of non-null `xg` within the last 5 matches; `None` if 0 xG rows. *Note: silently averages over 4 matches when the latest match lags behind `football-data.co.uk`.* | Home: `0.97`, `1.78`; Away: `2.18`, `1.28` | **LLM sees** |
| `{home,away}.venue_split_ppg` | `matches` | **All finished current-season matches at same venue** (home games for home club; away games for away club) | Mean points per game at the upcoming fixture's side (`was_home == is_home_fixture`), rounded to 2 dp | Home: `2.0` (5 home games); Away: `2.6` (5 away games) | **LLM sees** |
| `{home,away}.elo_rating` | `club_elo_daily` (`elo.py` over `football_data_co_uk` + `espn`) | **All 17 seasons (`2010-11`–`2026-27`), Tier 1 + Tier 2**, strictly `rating_date <= as_of_date` | Chronological internal Elo (`K=14`, `HA=45`, `reversion=0.05` in pipeline/backtest; note `pipeline.py` stores `internal_v1` in DB, which `feature_pack._latest_elo_before` queries!) | Home: `1562.9`; Away: `1679.5` | **LLM sees** (also feeds Dixon-Coles Elo prior) |
| `{home,away}.rest_days` | `matches` | **Last 1 finished current-season league match** | `max(0, (match_date - last_match_date).days)`; `None` if `played == 0` | Home: `6`; Away: `7` | **LLM sees** (league-only; ignores cups/Europe) |
| `{home,away}.coach_name` | `coaches` (`football_data_org` preferred, else `transfermarkt_historical_2025_26`) | Latest row with `end_date IS NULL` (no date bound) | Single name string; **`start_date` is ignored by SQL query** | Home: `"David Moyes"`; Away: `"Arne Slot"` | **LLM sees** (name only; tenure dropped) |
| `{home,away}.absences[]` (`player_id`, `player_name`, `category`, `status_flag`, `reason`) | `injuries` (`availability.py` inferred from ESPN `appearances`, plus optional `api_football` if configured) | Current season (`red` in last 1; yellows full season; unexplained absence `[-8:-2]` vs `[-2:]`) | Lists `injury`, `suspension`, `card_risk`, `absence_unexplained` with explicit `confirmed` vs `estimated` flag | Home: Tarkowski (`suspension`, `estimated`); Away: Gravenberch (`absence_unexplained`), Mac Allister & Barcola (`card_risk`) | **LLM sees** (also used by `probable_xi` & `scorer_allocator`) |
| `head_to_head.meetings_count`, `home_club_wins`, `draws`, `away_club_wins`, `last_meeting_date`, `last_meeting_score` | `matches` (`football_data_co_uk`, `espn`) | **Last 5 finished league meetings across ALL 17 seasons** (`match_date < as_of_date`, no recency floor!) | Aggregate W/D/L counts from current home club's perspective + latest date/score (`"{home_goals}-{away_goals}"` in that match's home-away orientation!) | `5`, `1`, `1`, `3`, `"2026-04-19"`, `"1-2"` | **LLM sees** |
| `baseline.model_name` | `TouchlineDixonColesModel` | Config tag | `"touchline_hybrid_dc"` | `"touchline_hybrid_dc"` | **LLM sees** |
| `baseline.predicted_score`, `baseline.predicted_score_probability` | `TouchlineDixonColesModel` | 1,095-day Tier-1 window (`xi=0.0025`) + Tier 1+2 Elo + 2026-27 `football_data_co_uk` xG | Highest-probability cell in the `11×11` Dixon-Coles scoreline grid (tie-break: lower total goals, lower home goals) | `{"home":1,"away":1}`, `0.128991` | **LLM sees** (must stay inside top-5) |
| `baseline.probabilities` (`home_win`, `draw`, `away_win`) | `TouchlineDixonColesModel` | Same as above | Lower triangle, diagonal, and upper triangle sums of normalized Dixon-Coles grid | `0.260446`, `0.270367`, `0.469187` | **LLM sees** (HARD INVARIANT: copied verbatim) |
| `baseline.top_scorelines[0..4]` | `TouchlineDixonColesModel` | Same as above | Top 5 `(score, probability)` cells from the `11×11` grid | `1-1 (12.9%)`, `0-1 (9.9%)`, `1-2 (9.4%)`, `0-2 (8.4%)`, `0-0 (7.8%)` | **LLM sees** (full 121-cell grid hidden) |
| `baseline.expected_goals` (`home`, `away`) | `TouchlineDixonColesModel` | Same as above | Marginal expected goals from normalized Dixon-Coles grid | `1.108`, `1.563` | **LLM sees** |
| `baseline.confidence`, `confidence_tier`, `scoreline_entropy` | `confidence.py` | Backtest-calibrated thresholds (`2024-25`+`2025-26`, `n=3,504`) | `max(probs)`, Shannon entropy (nats) of `score_grid`, deterministic tier (`high` ≥0.62 & ≤3.05; `medium` ≥0.48 & ≤3.15; else `low`) | `0.4692`, `"low"`, `2.9252` | **LLM sees** (HARD INVARIANT: LLM cannot set/override) |
| `baseline.xg_source_used`, `dc_weight_used`, `xg_weight_used` | `TouchlineDixonColesModel` | Shrinkage over `effective_dc_matches / 14.0` and `effective_xg_matches / 8.0` | Log-rate blend weights & active single xG provider tag | `"football_data_co_uk"`, `0.65`, `0.35` | **LLM sees** |
| `lineup_status` | `matches` / `probable_xi.py` | Pre-match confirmed (T-1h ESPN) else probable (last 8 matches) | `"confirmed"` iff both sides have 11 confirmed starters, else `"probable"` or `None` | `"probable"` | **LLM sees** |
| `lineups.{home,away}.formation` | `matches.{home,away}_formation` (`espn`) | **Last 8 finished matches** (`formation_decay = 0.85`; note SQL query does not filter `season_id`) | Confirmed formation or recency-weighted modal valid formation (default `"4-2-3-1"`) | `"4-2-3-1"`, `"4-2-3-1"` | **LLM sees** |
| `lineups.{home,away}.players[0..10]` (`player.{id,name}`, `position`, `line`, `slot`, `start_probability`, `form_rating`) | `appearances` (`espn`) + `injuries` | `start_probability`: **last 8 matches** (`start_decay=0.80`); `form_rating`: **last 10 played apps, current season only** (`decay=0.85`) | Hungarian min-cost assignment to 11 pitch slots excluding `injury`/`suspension`/`absence_unexplained`; Laplace-smoothed start prob; position-peer z-score Form Rating (0–10) | 11 home + 11 away starters (e.g. `Thierno Barry`, `FW`, `start_prob=0.928`, `form_rating=7.13`) | **LLM sees** (summary scalars only; underlying match stats hidden) |
| `predicted_scorers[]` (`player.{id,name}`, `team`, `minute`, `added_time`, `confidence`) | `scorer_allocator.py` (`appearances`, `match_events`, `injuries`) | Player threat: **last 10 played apps** (`2026-27`); minute buckets: **all `2026-27` `match_events`** | Exact MAP Poisson scorer multiset matching `baseline.predicted_score` + seeded minute sampling from 15-min Empirical-Bayes buckets intersected with player's active pitch window | `86'` Isak (`0.375`), `87'` Barry (`0.372`) | **LLM sees** (timing buckets that produced `86'`/`87'` are hidden!) |
| `top_scorer_candidates.{home,away}[0..5]` (`player_id`, `player_name`, `position`, `is_starter`, `anytime_goal_prob`, `form_rating`) | `scorer_allocator.py` (`appearances`) | **Last 10 played apps, current season only** (`decay=0.85`, prior `270` min) | Top 6 of ~15 ranked XI + bench candidates by `expected_goal_share`; `anytime = 1 - exp(-lambda_p)` | Top 6 per side (e.g. Barry `0.3724`, Isak `0.3746`, Wirtz `0.2206`) | **LLM sees** (`goals_p90`, `shots_p90`, `sot_p90`, `expected_minutes`, bench #7–15 hidden) |
| `recent_prediction_feedback` (`global_*`, `{home,away}_club_feedback`, `recent_misses[0..2]`) | `evaluations` + `predictions` + `matches` (`evaluate.py`) | Global: all evaluated finished matches `< as_of_date`; per-club: **last 5 evaluated matches** (max 3 misses) | Outcome hit rate, avg RPS, mean club goal error (`pred - actual`), and up to 3 recent outcome misses | `global_evaluated_count: 9`, `hit_rate: 0.3333`, `everton: 0`, `liverpool: 0` | **LLM sees** (note: `global_*` excluded from `to_cache_key_dict()` so unrelated matches don't bust cache) |
| `data_gaps[]` | `feature_pack.py` | Current fixture | Always `["shot_xg","player_xg","player_xa","injuries","suspensions"]`, plus `"team_xg"`, `"lineups"`, `"historical_form"` when missing | `["shot_xg","player_xg","player_xa","injuries","suspensions"]` | **LLM sees** |

---

### 2.2 Python-Only Model Inputs & Intermediates NOT Exposed to the LLM

| Subsystem / Module | Exact Inputs / Intermediates Used by Python | Source Table & Time Window | Example (Everton vs Liverpool) | Why It Matters |
| --- | --- | --- | --- | --- |
| **Dixon-Coles Hybrid (`dixon_coles.py`)** | Individual historical match rows (`home_goals`, `away_goals`, dates), fitted `attack_<club>`, `defence_<club>`, `home_advantage`, `fitted_rho`, `effective_dc_matches`, full `11×11` `score_grid` | `matches` (Tier 1, `lookback_days=1095`, `xi=0.0025`, half-life ≈ 277d) | `fitted_rho = -0.0765`; `eff_dc = 35.60` (Everton), `35.59` (Liverpool) | Powers `probabilities` & `top_scorelines`; LLM only sees final summary outputs |
| **Single-Provider `XgRateModel` (`dixon_coles.py`)** | Continuous per-match `home_xg`/`away_xg` fitted via L2 quasi-Poisson (`l2_reg=1.5`), per-club `attack`/`defence` xG ratings, `effective_matches` | `match_team_stats` (`football_data_co_uk`, `lookback_days=1095`, effectively `2026-27` only) | `eff_xg = 9.61` (Everton), `9.61` (Liverpool) | Blended at `xg_weight_used = 0.35` in log-rate space; individual match xG values not shown to LLM |
| **Elo Goal-Rate Prior (`dixon_coles.py`, `elo.py`)** | Full 17-season Tier 1 + Tier 2 match sequence, ordered-logit (`c1, c2, beta`), Poisson Elo-to-goal-rate (`a_h, b_h, a_a, b_a`) | `matches` (`2010-11`–`2026-27`, Tier 1 + Tier 2) | Note subtle version mismatch: `predict_pipeline.py` computes `TUNED_ELO_CONFIG` (`K=14, HA=45, rev=0.05`) in memory for baseline, while `feature_pack._latest_elo_before` reads `club_elo_daily` (`internal_v1`: `K=20, HA=65, rev=0.20`)! | LLM only sees the scalar `elo_rating` from `club_elo_daily` |
| **Scorer Allocator 15-Min Buckets (`scorer_allocator.py`)** | `MatchScenario.home_minute_buckets` & `away_minute_buckets` (6 Empirical-Bayes 15-min probabilities blending 50% team scoring + 50% opp conceding, prior `20` goals toward league prior) | `match_events` (`2026-27` only, 1,745 goals) | Everton scoring vs Liverpool: `[0.122, 0.114, 0.128, 0.217, 0.181, 0.239]`; Liverpool vs Everton: `[0.145, 0.125, 0.111, 0.230, 0.169, 0.220]` | **Computed on `MatchScenario` and dropped by `to_llm_prompt_dict()`** — LLM sees `86'` and `87'` with no explanation! |
| **Scorer Candidate Internals (`scorer_allocator.py`)** | Per-player `goals_p90`, `shots_p90`, `sot_p90`, `expected_minutes`, `active_window`, `expected_goal_share`, `expected_goals`, plus candidates ranked `#7`–`#15` (all bench impact subs!) | `appearances` (`2026-27`, last 10 played apps, `decay=0.85`, prior `270` min) | Thierno Barry: `goals_p90=0.653`, `shots_p90=3.582`, `sot_p90=1.629`, `exp_min=79.5`, `active_window=(1,95)`, `share=0.4204` (15 total candidates built/side; only top 6 exposed without per-90 rates) | Explains *why* a player is #1 scorer candidate; hidden from LLM |
| **Form Rating Internals (`form_rating.py`)** | 13 recency/minutes-weighted per-90 metrics (`goals_p90`, `assists_p90`, `shots_p90`, `sot_p90`, `fouls_suffered_p90`, `saves_p90`, `save_pct`, `gk_conceded_p90`, `team_conceded_p90`, `team_gd_p90`, `clean_sheet_rate`, `discipline_p90`), `appearances_used`, `raw_minutes`, `effective_minutes`, `shrinkage_factor`, `standardized_z` | `appearances` + `matches` (`2026-27`, last 10 played apps, `decay=0.85`) | Thierno Barry: `apps=10`, `raw_min=845`, `eff_min=447.24`, `shrink=0.6236`, `z_std=+1.0553` → `7.13` | LLM only sees scalar `7.13`, not whether it came from goals, assists, shots, or clean sheets |
| **Probable XI Internals (`probable_xi.py`)** | Per-match `home_formation`/`away_formation` sequence (last 8 matches), `formation_place` affinity weights, `excluded_player_ids` | `matches`, `appearances`, `injuries` | `excluded_player_ids` dropped from `to_contract_dict()` | LLM infers exclusions only by cross-referencing `absences[]` |
| **Availability Inference (`availability.py`)** | Season yellow totals, prior-match red flags, `[-8:-2]` vs `[-2:]` squad matrix | `appearances`, `matches` (`2026-27`) | 189 total estimated rows across Top 5 (28 `suspension`, 102 `card_risk`, 59 `absence_unexplained`) | LLM receives only the resulting text `reason` in `absences[]` |
| **Cache-Only Fields (`feature_pack.py`)** | `refresh_window` (`pre_24h` / `t24h` / `t1h`), `as_of_date`, `inputs_hash` | Computed from `kickoff_utc` & `now_utc` | `refresh_window="t24h"` at `07:36Z` for `12:00Z` kickoff | Used in `to_cache_key_dict()` only; omitted from prompt |
| **Offline Calibration Odds (`backtest.py`)** | `match_odds_offline` (29,441 rows from `football_data_co_uk`) | Historical CSVs (`2010-11`–`2026-27`) | Never queried by `feature_pack.py` or `predict_pipeline.py` | **Strictly offline ceiling benchmark only** — never sent to baseline or LLM |

---

## 3. What Is NOT Given to the LLM (SQLite Availability & Exact Token Cost)

Every token cost below was measured directly via `gemini-3.5-flash-lite:countTokens` on real compact JSON built from `data/db/touchline.sqlite` for Everton vs Liverpool (`2026-11-29`, both clubs combined). Dollar costs use the reference pricing from `etl/src/touchline/llm/eval_harness.py` (`gemini-3.5-flash-lite`: `$0.10 / 1M` input; `gemini-3.8-flash`: `$0.30 / 1M` input).

| # | Missing Information | Exists in SQLite Today? | Exact Table(s) & Current Coverage / Caveats | Measured Token Cost (Both Clubs) | Est. USD Cost / 1,000 Preds (Flash-Lite / Flash) |
| --- | --- | --- | --- | ---: | ---: |
| 1 | **Last `N` matches** (opponent, venue H/A, score, xG, rest days) | **Yes (100%)** | `matches` + `clubs` + `match_team_stats`. Full Tier 1 + Tier 2 history (`2010-11`–`2026-27`). **Caveat:** `football-data.co.uk` xG lags ESPN by ~3–5 days (50/96 active clubs have 1 of their last 5 matches with `xg = NULL` on `2026-11-29`), so `xg` must stay nullable. | **+1,096 tok** (10 matches verbose, 2,069 chars)<br>`+551 tok` (5 matches verbose)<br>`~500–650 tok` (10 matches compact tuples) | `+$0.110` / `+$0.329` (verbose 10)<br>`+$0.055` / `+$0.165` (compact 10) |
| 2 | **Goal minutes of past matches** (15-min scored/conceded buckets, last 10 + season + plain-language flags) | **Yes (`2026-27` only)** | `match_events` (`1,745` goal rows across `573` finished `2026-27` matches: `1,569` `goal`, `119` `penalty_goal`, `57` `own_goal`). **0 rows** for `2025-26` and earlier (`daily-refresh.yml` runs `--espn-seasons 2026-27`). Example: Everton scored **10/12 (83%)** of goals in the 2nd half (`[1,0,1,4,2,4]`). | **+272 tok** (537 chars: 6-bucket `last_10` + `season` scored/conceded + flags) | `+$0.027` / `+$0.082` |
| 3 | **Per-player recent match lines** (top 5 attackers × last 5 games: min, goals, assists, shots, SoT) | **Yes (`2026-27` only)** | `appearances` joined with `matches` (`24,655` rows across `573` finished `2026-27` matches). `minutes_played`, `goals`, `assists`, `shots`, `shots_on_target` all populated; `xg`, `xa`, `key_passes` are `NULL` (Option 2). **0 rows** for `2025-26` and earlier. | **+1,604 tok** (verbose 5×5×2 = 50 rows, 3,484 chars)<br>`~650–850 tok` (compact + deduplicating `top_scorer_candidates`) | `+$0.160` / `+$0.481` (verbose)<br>`+$0.075` / `+$0.225` (compact) |
| 4 | **Coach tenure & managerial-change flag** | **Partial / Stale** | `coaches.start_date` exists for `119/119` rows (`86/96` active clubs), **but `100%` come from `transfermarkt_historical_2025_26` (frozen May 2026)** because `FOOTBALL_DATA_ORG_KEY` is unset. `10/96` active clubs (all promoted) have `coach_name = NULL`; `Eusebio Di Francesco` is duplicated as active (`end_date IS NULL`) at **both** Frosinone (`2023-08-19`) and Venezia (`2024-08-18`); `store.upsert_coach` never sets `end_date` on outgoing coaches (`0` clubs have `>1` row). Live detection requires `FOOTBALL_DATA_ORG_KEY` + upsert fix. | **+104 tok** (263 chars: `name`, `start_date`, `tenure_days`, `matches_in_charge`, `recent_change`) | `+$0.010` / `+$0.031` |
| 5 | **Previous-season fallback** (early season & promoted clubs) | **Partial** | `matches` + `match_team_stats` exist for **all 17 seasons Tier 1 + Tier 2** (all 14 promoted clubs in `2026-27` have full `2025-26` Tier-2 match histories; prior-season `xg` is `NULL`). However, `appearances` & `match_events` are **`2026-27` only** (`0` rows in `2025-26`), and ESPN does not cover Tier 2. | **+108 tok** when active (MW1–MW9, `played < 10`, 219 chars)<br>**+0 tok** once `played >= 10` | `+$0.011` / `+$0.032` (early season only) |
| 6 | **Home/away xG split** (separate home vs away xG for/against) | **Yes (`2026-27` only)** | `match_team_stats` (`is_home`, `xg`, `xg_source = 'football_data_co_uk'`, `1,096` rows / `548` matches in `2026-27`; `50` most-recent ESPN rows have `xg = NULL`). Example: Everton home `1.25/1.35` vs away `1.27/1.73`; Liverpool home `1.76/1.20` vs away `1.92/1.32`. | **+125 tok** (228 chars) | `+$0.013` / `+$0.038` |
| 7 | **Set-piece vs open-play share** | **Goal-count proxy only (no set-piece xG)** | `shots` table has **`0` rows** (Option 2 default: FotMob & Understat disabled), so shot-level set-piece xG does **not** exist. However, `match_events.detail` (`2026-27`, `1,745` goals) explicitly tags **400 / 1,745 (22.9%)** set-piece goals (`119` penalties, `194` `following a corner`, `66` `following a set piece situation`, `21` `from a free kick`), plus `195` fast breaks, `57` own goals, and `1,093` other open-play goals; `match_team_stats.corners` also exists across all seasons. | **+106 tok** (235 chars: goal-type shares + corners/game + `goals_n`) | `+$0.011` / `+$0.032` |
| 8 | **Fixture congestion** (matches in last 7 / 14 / 21 days) | **League-only** | `matches` contains **only domestic leagues** (`competition_type = 'league'`, 5 Tier-1 + 5 Tier-2; **0** Champions League, Europa League, Conference League, or domestic cup matches). League-only counts are computable (e.g., Everton `1 / 1 / 1` in 7/14/21d; Liverpool `1 / 1 / 2`), **but would understate true fatigue for European clubs** unless explicitly tagged `league_only`. | **+81 tok** (201 chars) | `+$0.008` / `+$0.024` |

> **Combined token impact warning:** Adding all 5 prompt-enrichment candidates (`#65`–`#69`) in verbose JSON adds **+3,184 tokens** (`3,777 → ~6,961` input tokens, `+84%`). Using compact encodings for `recent_matches` and top-5 attacker lines brings the combined delta down to **~1,650–2,000 tokens** (`3,777 → ~5,500` input tokens). Any prompt growth MUST be measured via `touchline.llm.eval_harness` before merging.

---

## 4. Window Audit (5 vs 8 vs 10 vs Season vs Multi-Season)

### 4.1 Every Historical Window Across the ETL & Modeling Stack

| Component / Metric | File | Past Matches / Horizon | Season Scope | Recency Weighting | Used By |
| --- | --- | --- | --- | --- | --- |
| `last_5_form`, `recent_goals_{for,against}_avg`, `recent_xg_{for,against}_avg` | `models/feature_pack.py` (`L405–422`) | **5 matches** (xG silently averages fewer if latest match lacks `football_data_co_uk` xG — affects **50/96** clubs on `2026-11-29`!) | **Current season only** (`season_id = ?`) | Unweighted mean | LLM only |
| `rest_days` | `models/feature_pack.py` (`L427–431`) | **Last 1 match** | **Current season only** | N/A | LLM only |
| `head_to_head` | `models/feature_pack.py` (`L485–535`) | **Last 5 league meetings** | **All 17 seasons** (no recency cutoff!) | Unweighted | LLM only |
| `club_prediction_feedback` | `models/feature_pack.py` (`L538–627`) | **Last 5 evaluated matches** (max 3 misses) | All seasons `< as_of_date` | Unweighted | LLM only |
| `standings` (`league_position`, `played`, `points`, `gd`) & `venue_split_ppg` | `models/feature_pack.py` (`L286–333`, `L410–411`) | **All finished matches** | **Current season only** | Unweighted | LLM only |
| `ProbableXI` (formation + start probability) | `models/probable_xi.py` (`L174–176`) | **Last 8 finished matches** | `match_history`: all seasons; **`club_appearances`: current season only** (from `predict_pipeline.py`) | Formation `0.85^i`, starts `0.80^i` | Python + LLM |
| `availability.py` (unexplained absence) | `availability.py` (`L159–186`) | **Last 8 matches** (`[-8:-2]` prior vs `[-2:]` absent; requires `>= 5` matches); red card = last 1; yellow accumulation = full season | **Current season only** | Unweighted | Python + LLM |
| `FormRating` (0–10) | `models/form_rating.py` (`L28–31`) | **Last 10 played appearances** (`minutes_played > 0`) | **Current season only** (`predict_pipeline.py` `L143`) | `0.85^i` × minutes; EB prior `270` min | Python + LLM (`form_rating` scalar) |
| `ScorerAllocator` (player threat) | `models/scorer_allocator.py` (`L175–177`) | **Last 10 played appearances** (`minutes_played > 0`) | **Current season only** (`predict_pipeline.py` `L143`) | `0.85^i` × minutes; EB prior `270` min | Python (`top_scorer_candidates`, `predicted_scorers`) |
| `ScorerAllocator` (15-min goal buckets) | `models/scorer_allocator.py` (`L207–256`) | **All finished matches** | **Current season only** (`predict_pipeline.py` `L145`) | Unweighted; EB prior `20` goals toward league (`100` prior toward Top-5) | **Python only** (dropped from prompt!) |
| `TouchlineDixonColesModel` & `XgRateModel` | `models/dixon_coles.py` (`L592–598`), `backtest.py` (`L79–92`) | **1,095 days (~3 seasons)** | **Multi-season, Tier 1 same league only** (`XgRateModel` effectively `2026-27` only) | `exp(-0.0025 * days)` (half-life `277.3` days); DC shrinks on `min_eff / 14.0`, xG on `min_eff / 8.0` | Python baseline |
| `Club Elo` (`club_elo_daily`) | `elo.py` (`L58–145`) | **All 17 seasons (`2010-11`–`2026-27`)** | **Multi-season, Tier 1 + Tier 2** | Sequential Elo (`K=14`, `HA=45`, `reversion=0.05` tuned; `K=20, HA=65, rev=0.20` in `internal_v1` DB) | Python baseline + LLM |

### 4.2 What Happens Early in the Season (Matchweeks 1–5)

We ran a read-only simulation on Matchweek 1 of `2026-27` (`as_of = "2026-08-21"`, `eng-premier-league:2026-27:arsenal:vs:coventry-city`, **0 finished current-season matches**):

1. **Hard crash in `build_match_feature_pack()`:**
   ```text
   ValueError: Cannot allocate 2 goals for arsenal: no eligible scorer candidates.
   ```
   **Root cause:** `predict_pipeline.py` loads `apps = load_appearances_from_store(store, as_of_date=as_of_date, season_ids=(CURRENT_SEASON,))`. Before Matchweek 1 finishes, `apps` is empty (and SQLite currently stores `0` rows from `2025-26`), so `build_probable_xi()` returns `None`, `build_scorer_candidates()` returns `[]`, and `allocate_match_scenario()` raises `ValueError` whenever `baseline.predicted_score` has `> 0` goals for either side.
2. **Blank team-form block (MW1) and noisy tiny-sample averages (MW2–MW4):**
   - At MW1 (`played = 0`): `league_position = None`, `last_5_form = []`, `recent_goals_*_avg = None`, `recent_xg_*_avg = None`, `venue_split_ppg = None`, `rest_days = None`, `lineups = null`, and `data_gaps` appends `"team_xg"`, `"lineups"`, `"historical_form"`.
   - At MW2–MW4: `last_5_form` has only 1–3 entries; `venue_split_ppg` is computed from 1–2 matches (`0.0` or `3.0`); `availability.py` unexplained-absence detection is completely inactive until `played >= 5` (`L159`).
   - Meanwhile, the statistical baseline (`TouchlineDixonColesModel`) stays stable because its 1,095-day window spans prior Tier-1 seasons (`2023-24`–`2025-26`) and falls back to Tier 1+2 Elo for promoted clubs.

### 4.3 What Happens for Promoted Clubs (`14` Clubs in `2026-27`)

All 14 newly promoted clubs across the Top-5 leagues in `2026-27` (not in Tier 1 in `2025-26`) have complete `2025-26` Tier-2 match histories in SQLite (`matches`):
- **PL (3):** Coventry City, Hull City, Ipswich Town
- **PD (3):** Deportivo La Coruña, Málaga CF, Racing Santander
- **BL1 (3):** SC Paderborn 07, FC Schalke 04, SV Elversberg
- **SA (3):** Frosinone, AC Monza, Venezia FC
- **FL1 (2):** Le Mans FC, ES Troyes AC

**Real MW12 walkthrough — `Crystal Palace vs Hull City` (`2026-11-29`):**
- **What works well (Python statistical baseline):**
  - **Tier 1+2 Elo:** Hull City enters with earned Elo `1448.8` from `eng-championship` (proven across `n=902` promoted matches in [`docs/backtest-report.md`](backtest-report.md): Hybrid DC Log Loss `0.97778` vs Pure DC `1.00026`).
  - **Smooth DC shrinkage:** Hull City has `effective_dc_matches = 9.6` (vs Everton's `35.6`), so `dc_weight_used` shrinks automatically to `0.65 × (9.6 / 14.0) = 0.4458`, leaning `55.4%` on the Elo prior.
  - **xG ramp-up:** By MW12 (`effective_xg_matches = 9.6 >= 8.0`), Hull reaches full `xg_weight_used = 0.35`.
- **Where promoted clubs break or degrade for the LLM:**
  - **Missing coaches (`10/14` promoted clubs):** `coach_name = None` for Coventry, Hull, Deportivo, Málaga, Racing, Le Mans, Troyes, Paderborn, Schalke, Elversberg because Transfermarkt historical fallback only scrapes Tier 1 (`GB1/ES1/L1/IT1/FR1`) and `FOOTBALL_DATA_ORG_KEY` is unset.
  - **Stale/duplicated coaches (`4/14` re-promoted clubs):** Because Transfermarkt scans back to `2023-07-01`, clubs relegated in `2023-24`/`2024-25` pick up old Tier-1 managers — causing **Eusebio Di Francesco** to appear as the active manager (`end_date IS NULL`) of **both Frosinone (`2023-08-19`) and Venezia (`2024-08-18`) simultaneously**!
  - **9.5-year-old H2H:** Crystal Palace vs Hull City sends `"meetings_count": 5, "last_meeting_date": "2017-05-14", "last_meeting_score": "4-0"` because `_build_h2h_summary` has no recency floor.
  - **Zero ESPN prior-season player data:** Even if historical ESPN seasons are ingested for Tier 1, newly promoted clubs have `0` ESPN Tier-2 appearances before MW1 of their promoted season.

---

## 5. Quota Audit: Full Refresh Demand vs Free Tier (`20 RPD`)

### 5.1 Live Fixture Volume & LLM Call Demand (`as_of = 2026-11-29`)

`predict_pipeline.py` runs **1 LLM call per `(match, language)`** across `langs = ("en", "kk", "ru")` (= **3 calls per match** with 0 retries; up to **6 calls per match** if validation triggers the 1 allowed retry).

| Refresh Scope / Workflow | `horizon_days` | Upcoming Matches (`2026-11-29`) | Base LLM Calls (`× 3 langs`) | vs Free Tier (`20 RPD/model`) | Notes |
| --- | ---: | ---: | ---: | ---: | --- |
| **`daily-refresh.yml` (full cold refresh)** | **18** | **132** (PL 36, PD 28, SA 26, BL1 21, FL1 21) | **396 calls** | **19.8× over cap** (covers `5.1%`) | On `2026-11-28`, 138 matches = **414 calls** |
| **Next 7 days (`2026-11-29`–`2026-12-06`, incl. midweek)** | 7 | **80** (PL 26, PD 16, SA 14, BL1 12, FL1 12) | **240 calls** | **12.0× over cap** (covers `8.3%`) | Midweek PL/PD rounds inflate 7d volume |
| **1 standard Top-5 weekend matchweek** | ~4 | **48** (10+10+9+10+9) | **144 calls** | **7.2× over cap** (covers `13.9%`) | Minimum needed for full-round LLM prose |
| **`matchday-refresh.yml` (short window)** | **3** | **34** (PL 15, PD 7, SA 6, BL1 3, FL1 3) | **102 calls** | **5.1× over cap** (covers `19.6%`) | Runs every 20 min Fri–Mon, 30 min Tue–Thu |
| **Single day (`2026-11-29` Sunday slate)** | 1 | **20** (all 5 leagues) | **60 calls** | **3.0× over cap** (covers `33.3%`) | Only `6` full matches (+2/3 of #7) fit in 20 RPD |

### 5.2 Cache-Key Lifecycle Multiplier (`inputs_hash` & `refresh_window`)

Even after a fixture is cached in SQLite `predictions`, `compute_refresh_window()` (`feature_pack.py` `L132–173`) intentionally changes `to_cache_key_dict()["refresh_window"]` across three milestones:
1. **`pre_24h`** (`> 24h` before kickoff) → 3 LLM calls
2. **`t24h`** (`<= 24h` before kickoff) → 3 LLM calls
3. **`t1h`** (`<= 1.5h` before kickoff, when confirmed lineups arrive) → 3 LLM calls

Plus, any upstream result/standing/injury change invalidates `inputs_hash` for fixtures further out in the 18-day horizon (e.g., every match in week 2 and week 3 gets invalidated after week 1 finishes!). That means:
- **Minimum lifecycle cost per fixture:** `3 windows × 3 langs` = **9 LLM calls per match** (excluding earlier mid-horizon invalidations).
- **Normal Top-5 matchweek lifecycle (48 matches):** `48 × 9` = **432 LLM calls/week** (~**1,700–2,000 calls/month**).

### 5.3 Compounding Bug: League-by-League Ordering Starves 4 of 5 Leagues

In `etl/src/touchline/predict_pipeline.py` (`L163–203`):
```python
for comp in TOP5_COMPETITIONS:  # PL, PD, BL1, SA, FL1
    ...
    for row in upcoming:        # ALL matches in comp up to horizon_days (18d)
```
Because the outer loop is **per competition** rather than **global `kickoff_utc ASC`**, on `2026-11-29`:
- The pipeline attempts **all 36 Premier League matches out to `2026-12-14` (`108` LLM calls)** BEFORE calling the LLM for a single `2026-11-29` match in La Liga (`Valencia vs Osasuna`), Bundesliga (`Freiburg vs RB Leipzig`), Serie A (`Udinese vs Fiorentina`, kickoff `11:30Z` — actually the earliest match of the day!), or Ligue 1 (`Auxerre vs Marseille`).
- Under the Free Tier cap hit in [`docs/llm-model-eval.md`](llm-model-eval.md) (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`, **limit: `20` requests/day/model**):
  - Calls `1–18` cover the first **6 Premier League matches** (`en`/`kk`/`ru`); calls `19–20` cover `en` + `kk` of PL match #7 (`Coventry vs Ipswich` on Dec 1).
  - Calls `21–396` all hit HTTP `429` (`LlmQuotaExhaustedError`), falling back to template text — leaving **100% of La Liga, Bundesliga, Serie A, and Ligue 1** with `why_source = "template"`.

### 5.4 Paid-Tier Cost Reference (`docs/llm-model-eval.md` Pricing)

| Scenario | Mean Tokens (In / Out) | `gemini-3.5-flash-lite` (`$0.10` / `$0.40` per 1M) | `gemini-3.8-flash` (`$0.30` / `$2.50` per 1M, ~1,586 out w/ thinking) |
| --- | --- | ---: | ---: |
| **Current `v1.1` prompt** (per 1,000 preds) | 3,777 / 443 | **`$0.555` / 1k** | `$5.098` / 1k |
| Current `v1.1` — 1 cold 18d refresh (`396` calls) | 3,777 / 443 | **`$0.22`** | `$2.02` |
| Current `v1.1` — steady-state month (~`1,800` calls) | 3,777 / 443 | **`$1.00 / mo`** | `$9.18 / mo` |
| **Enriched prompt (compact `#65`–`#69`, ~`5,600` in)** — per 1,000 preds | 5,600 / 443 | **`$0.737` / 1k** (`+$0.182/1k`) | `$5.645` / 1k |
| Enriched prompt (compact) — steady-state month (~`1,800` calls) | 5,600 / 443 | **`$1.33 / mo`** | `$10.16 / mo` |

**Bottom line:** On Free Tier (`20 RPD`), `--max-llm-calls` + nearest-kickoff-first ordering (`#70`) is mandatory so quota is never wasted on far-horizon fixtures or trapped inside one league. For complete Top-5 trilingual coverage, paid `gemini-3.5-flash-lite` costs only **`~$1.00–$1.35/month`** and removes the 20 RPD ceiling entirely.

---

## 6. Proposed Upgrades (Tracked in GitHub Issues — Plan Approval `#64`)

None of the upgrades below are implemented in this docs-only audit PR. All 6 implementation issues (`#65`–`#70`) are labelled `status:blocked` pending human approval on **`#64` (`[A18]`, `needs-human`)**.

| Issue | Proposal | Agent & Area | Honest Expected Benefit | Token / USD Delta (Flash-Lite) | SQLite Availability | Key Risk & Mandatory Gate |
| --- | --- | --- | --- | --- | --- | --- |
| **#64** | **`[A18]` Plan approval** (`needs-human`) | `agent:antigravity`, `area:llm` | Human go/no-go gate before any prompt or pipeline changes | — | — | Blocks `#65`–`#70` until approved |
| **#70** | **`[A24]` `--max-llm-calls` + nearest-kickoff-first ordering** *(Recommended P0)* | `agent:antigravity`, `area:llm`, `area:infra` | **Operational reliability (0 probability change):** guarantees nearest matchday/matchweek across all 5 leagues gets LLM prose first; halts cleanly on `LlmQuotaExhaustedError`; saves ~40–64% wasted far-horizon calls | **+0 tokens** (net spend reduction) | **100% ready** (`matches.kickoff_utc`, `predictions` cache) | Must still export baseline + fallback for distant matches; never count cache hits against budget |
| **#69** | **`[A23]` Previous-season fallback (early season & promoted)** *(Recommended P0)* | `agent:antigravity`, `area:model`, `area:llm` | **Fixes confirmed MW1 crash** (`ValueError` on 0 appearances) + gives MW1–MW9 & promoted clubs tier-tagged prior context + bounds 9-yr-old H2H. *Does not change 2-season outcome backtest (Dixon-Coles + Tier 1+2 Elo already handle it).* | **+108 tok** MW1–MW9 (`+$0.011/1k`); **+0 tok** once `played >= 10` | `matches` 100% (17 seasons T1+T2); `appearances`/`events` `2026-27` only | Must separate Tier-2 stats clearly (`tier: 2, promoted: true`); verify contract compatibility if MW1 `predicted_scorers` is empty |
| **#66** | **`[A20]` Club 15-minute goal-timing profile (last 10 + season + flags)** *(Recommended P1)* | `agent:antigravity`, `area:llm`, `area:model` | **Explanation quality only** (no probability/backtest change): exposes timing patterns Python already computes so LLM can ground early/late scoring narratives | **+272 tok** (`+$0.027/1k`) | **Yes (`2026-27` only)** in `match_events` (1,745 goals) | Small-sample overclaiming → gate flags on `n >= 8` goals + `eval_harness` pass |
| **#68** | **`[A22]` Coach tenure & managerial-change flag + live sync fix** *(Recommended P1)* | `agent:antigravity`, `area:etl`, `area:llm` | **Data-bug fix + explanation quality** (no probability/backtest change): fixes duplicate Di Francesco bug, closes outgoing coaches with `end_date`, surfaces tenure & recent-change flag | **+104 tok** (`+$0.010/1k`) | `start_date` exists for 86/96 clubs, **but frozen May 2026** until `FOOTBALL_DATA_ORG_KEY` is set | False-positive change flags from contract renewals or Transfermarkt scan floor → require live source + `eval_harness` pass |
| **#65** | **`[A19]` `recent_matches` block (last 10 league matches per club)** *(Recommended P2)* | `agent:antigravity`, `area:llm` | **Explanation quality only** (no probability/backtest change): replaces opaque 5-letter W/D/L with real opponents, venues, scores, nullable single-provider xG, and rest days | **+1,096 tok** verbose (`+$0.110/1k`); **~500–650 tok** compact (`+$0.055/1k`) | **100% ready** (`matches`, `clubs`, `match_team_stats`; `xg` nullable for ~3–5d lag) | Prompt bloat / latency → use compact encoding + mandatory `eval_harness` pass (`>=95%` first-try valid, `0` violations, `0` fallbacks) |
| **#67** | **`[A21]` Top-5 attackers last-5 match lines (min, G, A, shots)** *(Recommended P2)* | `agent:antigravity`, `area:llm` | **Explanation quality only** (no probability/backtest change; `scorer_allocator` already uses 10-app rates): gives concrete per-player streaks & shot volume | **+1,604 tok** verbose (`+$0.160/1k`); **~650–850 tok** compact (`+$0.075/1k`) | **Yes (`2026-27` only)** in `appearances` (24,655 rows; no player xG/xA) | Largest token increase (+42% raw) → pair with compact tuples & dedupe `top_scorer_candidates` + mandatory `eval_harness` pass |

### Non-Negotiable Invariants Across All Proposed Issues
1. **Probabilities copied verbatim** from `baseline.probabilities`; `predicted_score` chosen strictly inside `baseline.top_scorelines` (top 5).
2. **Zero bookmaker odds or betting language** in prompts, outputs, or exports.
3. **Single xG provider invariant** (`football_data_co_uk` only in Option 2; mixed providers raise `ValueError`; lagging matches stay `null`).
4. **Honest framing preserved** (`confidence_tier` strictly deterministic, `%` citations, `"illustrative scenario"`, anti-overconfidence guard, no invented data).
5. **Mandatory eval-harness gate:** Every prompt-enrichment PR must measure first-try validity (`>= 95%`), final domain violations (`0`), fallbacks (`0`), latency, and token/USD cost via `touchline.llm.eval_harness` before merge.
