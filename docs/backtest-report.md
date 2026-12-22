# Touchline Phase 2 — Statistical Baseline & Walk-Forward Backtest Report

> **Evaluation window:** `2024-25, 2025-26` (strict out-of-sample walk-forward, n = **3,504** Top-5 domestic league matches)  
> **Refit cadence:** weekly (`7` days), strictly `match_date < forecast_date`  
> **xG provider rule:** Single-provider invariant enforced (`football_data_co_uk` `HxG`/`AxG` only; historical `2024-25` and `2025-26` CSVs do not include xG, so the backtest uses goals + Elo only — never invented or mixed).

---

## 1. Executive Summary

- **Touchline Hybrid Baseline** (time-decayed `penaltyblog` Dixon-Coles blended in log-rate space with a Tier 1 + Tier 2 chronological Elo goal-rate prior) beats the **Plain Elo Baseline**, **Pure Dixon-Coles**, and **Bivariate Poisson** on every proper scoring rule across both completed test seasons (`2024-25` and `2025-26`):
  - **Log Loss:** `0.98856` vs Plain Elo `0.99058` (`-0.00202`), Pure DC `0.99514` (`-0.00658`), Bivariate Poisson `0.99667`.
  - **Ranked Probability Score (RPS):** `0.20134` vs Plain Elo `0.20199` (`-0.00065`), Pure DC `0.20291` (`-0.00157`), Bivariate Poisson `0.20303`.
  - **Multi-class Brier Score:** `0.58928` vs Plain Elo `0.59082`.
  - **Calibration ECE:** `0.0097` (vs Plain Elo `0.0112`).
- **Offline market closing-odds benchmark** (strictly offline reference from `match_odds_offline`, never displayed or exported): Log Loss `0.96910`, RPS `0.19552`, Brier `0.57638`.
- **Honest expectation baseline (`data/exports/model-card.json`, zero odds):** Across `n = 3,504` matches, the model predicts the match outcome correctly **52.54%** of the time (vs **43.01%** for always picking the home team; outcome-aligned headline scorelines hit **52.00%** score-implied outcome accuracy vs 40.72% under the old unconstrained `1-1`-heavy grid mode), hits the exact top-1 scoreline **11.67%** of the time (~1 in 9), and includes the exact scoreline in its top-3 **32.76%** of the time (~1 in 3). Scorer/minute timelines are **not** backtested (`scorer_minute_validated = false` because historical `match_events`/`appearances` exist only for `2026-27`, not `2024-25`–`2025-26`) and are framed strictly as an illustrative scenario.

![Calibration Reliability and League RPS Comparison](calibration-plot.png)

---

## 2. Overall Out-of-Sample Results (`2024-25` + `2025-26`)

| Model | Matches | Log Loss ↓ | RPS ↓ | Brier ↓ | Outcome Acc ↑ | Exact Score ↑ | ECE ↓ |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Touchline Hybrid DC (v1 baseline)** | 3,504 | **0.98856** | **0.20134** | 0.58928 | 52.54% | 11.67% | 0.0097 |
| Plain Elo Baseline (tuned) | 3,504 | **0.99058** | **0.20199** | 0.59082 | 51.94% | 12.16% | 0.0112 |
| Pure Dixon-Coles (`penaltyblog`) | 3,504 | **0.99514** | **0.20291** | 0.59273 | 52.14% | 12.24% | 0.0098 |
| Bivariate Poisson (`penaltyblog`) | 3,504 | **0.99667** | **0.20303** | 0.59300 | 52.03% | 11.82% | 0.0125 |
| *Offline Market Closing Odds (ceiling ref)* | 3,504 | **0.96910** | **0.19552** | 0.57638 | 54.11% | — | 0.0096 |

### 2.1 Calibration Buckets & Deterministic Confidence Tiers (`model-card.json`)

Top-outcome probability buckets (`[lo, hi)`) across `n = 3,504` walk-forward matches (`2024-08-15` to `2026-05-24`):

| Predicted Top-Outcome Bucket | Matches (`n`) | Mean Predicted Prob | Observed Hit Rate |
|---|---:|---:|---:|
| `<45%` | 1,153 | 40.41% | 41.46% |
| `45–55%` | 1,043 | 49.65% | 48.23% |
| `55–65%` | 708 | 59.66% | 58.33% |
| `65–75%` | 400 | 69.06% | 71.00% |
| `>=75%` | 200 | 80.50% | 81.50% |

Deterministic confidence tiers are computed strictly by the statistical layer (`touchline.models.confidence.classify_confidence_tier`, never set or overridden by the LLM) from `(top_outcome_prob, scoreline_entropy)`:
- **`high`**: `top_prob >= 0.62` and `scoreline_entropy <= 3.05` → `n = 610`, observed hit rate **72.13%**
- **`medium`**: `top_prob >= 0.48` and `scoreline_entropy <= 3.15` → `n = 1,277`, observed hit rate **53.64%**
- **`low`**: all remaining fixtures → `n = 1,617`, observed hit rate **44.28%**

Exact-score top-1 (outcome-aligned headline scoreline via `select_outcome_aligned_scoreline`: preserves a draw mode when `|home_win - away_win| <= 0.04` and `draw >= 0.25`, otherwise selects the highest-probability cell in `top_scorelines` matching `argmax(probabilities)`, reducing draw over-prediction from `60.9%` to `6.7%` and lifting score-implied outcome accuracy from `40.72%` to `52.00%`) vs top-3 hit rate and always-home-win context by league (`2024-25` + `2025-26`):

| League | Matches | Outcome Acc | Always-Home Acc | Exact Top-1 | Exact Top-3 |
|---|---:|---:|---:|---:|---:|
| **PL** | 760 | 50.66% | 41.71% | 9.74% | 31.84% |
| **PD** | 760 | 53.16% | 46.71% | 14.61% | 39.47% |
| **BL1** | 612 | 52.61% | 41.18% | 8.82% | 24.51% |
| **SA** | 760 | 52.24% | 39.34% | 13.03% | 36.84% |
| **FL1** | 612 | 54.41% | 46.41% | 11.60% | 28.76% |
| **All Top-5** | **3,504** | **52.54%** | **43.01%** | **11.67%** | **32.76%** |

---

## 3. Season-by-Season Breakdown

| Season | Model | Matches | Log Loss ↓ | RPS ↓ | Brier ↓ | Outcome Acc ↑ | ECE ↓ |
|---|---|---:|---:|---:|---:|---:|---:|
| `2024-25` | **Touchline Hybrid DC** | 1,752 | 0.98263 | 0.20011 | 0.58564 | 52.80% | 0.0097 |
| `2024-25` | Plain Elo Baseline | 1,752 | 0.98549 | 0.20086 | 0.58795 | 52.40% | 0.0114 |
| `2024-25` | Pure Dixon-Coles | 1,752 | 0.98776 | 0.20159 | 0.58871 | 52.63% | 0.0070 |
| `2024-25` | Bivariate Poisson | 1,752 | 0.98778 | 0.20163 | 0.58870 | 52.57% | 0.0125 |
| `2024-25` | *Offline Market Close* | 1,752 | 0.96076 | 0.19350 | 0.57071 | 54.74% | 0.0109 |
| `2025-26` | **Touchline Hybrid DC** | 1,752 | 0.99449 | 0.20257 | 0.59291 | 52.28% | 0.0120 |
| `2025-26` | Plain Elo Baseline | 1,752 | 0.99568 | 0.20311 | 0.59369 | 51.48% | 0.0118 |
| `2025-26` | Pure Dixon-Coles | 1,752 | 1.00253 | 0.20423 | 0.59675 | 51.66% | 0.0146 |
| `2025-26` | Bivariate Poisson | 1,752 | 1.00555 | 0.20443 | 0.59731 | 51.48% | 0.0153 |
| `2025-26` | *Offline Market Close* | 1,752 | 0.97744 | 0.19754 | 0.58204 | 53.48% | 0.0121 |

---

## 4. League-by-League Breakdown (`2024-25` + `2025-26`)

| League | Matches | Hybrid DC LL | Elo LL | Pure DC LL | Hybrid DC RPS | Elo RPS | Pure DC RPS | Market RPS (offline) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **PL** (Premier League) | 760 | **1.00558** | 1.01843 | 1.00775 | **0.20555** | 0.20928 | 0.20569 | 0.20030 |
| **PD** (La Liga) | 760 | **0.97443** | 0.97165 | 0.98012 | **0.19754** | 0.19719 | 0.19905 | 0.19164 |
| **BL1** (Bundesliga) | 612 | **0.99517** | 0.98993 | 1.01016 | **0.20284** | 0.20211 | 0.20549 | 0.19584 |
| **SA** (Serie A) | 760 | **0.98348** | 0.98768 | 0.98966 | **0.19563** | 0.19655 | 0.19765 | 0.19013 |
| **FL1** (Ligue 1) | 612 | **0.98467** | 0.98379 | 0.98993 | **0.20641** | 0.20552 | 0.20820 | 0.20077 |

---

## 5. Promoted-Club Cold-Start Segment

Matches involving at least one newly promoted club (not in the prior Tier-1 season): **n = 902**. Because our Elo engine runs chronologically across both Tier 1 (`E0, SP1, D1, I1, F1`) and Tier 2 (`E1, SP2, D2, I2, F2`), promoted clubs enter the top flight with earned ratings rather than league-average cold starts:

| Model | Matches | Log Loss ↓ | RPS ↓ | Brier ↓ | ECE ↓ |
|---|---:|---:|---:|---:|---:|
| **Touchline Hybrid DC** | 902 | **0.97778** | **0.19270** | 0.58396 | 0.0212 |
| Plain Elo Baseline (Tier 1+2) | 902 | 0.97774 | 0.19264 | 0.58443 | 0.0218 |
| Pure Dixon-Coles (no Tier-2 prior) | 902 | 1.00026 | 0.19801 | 0.59509 | 0.0279 |

---

## 6. Pre-Test Elo Hyperparameter Tuning (`2021-22`–`2023-24`, Zero Test Leakage)

Chronological Tier 1 + Tier 2 Elo warm-up began in `2010-11`; ordered-logit W/D/L mapping was fit on `2014-15`–`2020-21` and hyperparameters were selected exclusively on `2021-22`–`2023-24` (n = `5,407` Tier-1 matches, strictly before `2024-25` and `2025-26`):

- **Selected Elo config:** `k_factor = 14.0`, `home_advantage = 45.0`, `season_reversion = 0.05`.
- **Selected Hybrid DC config:** `xi = 0.0025` (~277 day half-life), `lookback_days = 1095`, `max_dc_weight = 0.65`, `dc_shrink_matches = 14.0`, `max_xg_weight = 0.35` (when single-provider xG exists).

| Rank | K-factor | Home Adv | Season Reversion | Val Log Loss (`2021-24`) ↓ | Val RPS (`2021-24`) ↓ |
|---:|---:|---:|---:|---:|---:|
| 1 | 14.0 | 45.0 | 0.05 | 0.98526 | 0.19939 |
| 2 | 14.0 | 55.0 | 0.05 | 0.98526 | 0.19940 |
| 3 | 14.0 | 65.0 | 0.05 | 0.98527 | 0.19940 |
| 4 | 16.0 | 65.0 | 0.05 | 0.98529 | 0.19940 |
| 5 | 16.0 | 55.0 | 0.05 | 0.98529 | 0.19940 |
| 6 | 16.0 | 45.0 | 0.05 | 0.98530 | 0.19940 |
| *Phase 1 default* | 20.0 | 65.0 | 0.20 | 0.98723 | 0.19996 |

---

## 7. Live `2026-27` Single-Provider xG Ablation (`football_data_co_uk` `HxG`/`AxG`)

Starting in `2026-27`, `football-data.co.uk` Top-5 CSVs provide Opta-aligned `HxG`/`AxG` (verified against FotMob xG with MAE 0.026 in `docs/data-sources.md`). Because `penaltyblog.models.DixonColesGoalModel` truncates targets to integers internally, continuous team xG is modelled by `XgRateModel` (L2-regularized time-decayed quasi-Poisson MLE) and blended in log-rate space only when single-provider `xg_source` data exists. Strictly chronological walk-forward check on `2026-27` matches on/after `2026-09-25` (n = **314** matches after initial xG warm-up):

| Variant (`2026-27` in-season) | Matches | Log Loss ↓ | RPS ↓ | Brier ↓ | Outcome Acc ↑ |
|---|---:|---:|---:|---:|---:|
| **Hybrid DC + `football_data_co_uk` xG** | 314 | **0.93802** | **0.19337** | 0.55353 | 59.24% |
| Hybrid DC (goals + Elo only) | 314 | 0.94401 | 0.19524 | 0.55772 | 59.24% |
| Plain Elo Baseline | 314 | 0.94237 | 0.19402 | 0.55670 | 58.60% |
| *Offline Market Close (ref)* | 298 | 0.92716 | 0.18991 | 0.54527 | 59.40% |

---

## 8. Data Hygiene & Non-Export Guarantees

- **Zero leakage:** `TouchlineDixonColesModel.fit`, `EloOutcomeModel.fit`, and `XgRateModel.fit` explicitly raise `ValueError` if any training match has `match_date >= as_of_date`.
- **Single-provider xG invariant:** `validate_single_xg_source` raises `ValueError` if more than one `xg_source` appears in a feature set.
- **Offline odds isolation:** Closing odds from `match_odds_offline` are computed strictly offline for this backtest report and are never written to `data/exports/` or shown on the site.
