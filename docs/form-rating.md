# Touchline Form Rating (0–10) & Probable Starting XI Specification

> **Modules:** [`etl/src/touchline/models/form_rating.py`](../etl/src/touchline/models/form_rating.py), [`etl/src/touchline/models/probable_xi.py`](../etl/src/touchline/models/probable_xi.py)  
> **Data basis:** Observable Option 2 ESPN league appearances and match results (`appearances`, `matches`, `injuries`). No invented player xG/xA or proprietary external ratings.

---

## 1. Form Rating (0–10) Formula

No free public football API provides reliable player match ratings across all five leagues. Touchline computes a transparent, reproducible **position-peer z-score Form Rating** on a `[0.0, 10.0]` scale (centered at `6.50` for an average Top-5 league starter) strictly from appearances prior to `as_of_date` (`match_date < as_of_date`, zero temporal leakage).

### 1.1 Eligibility & Position Resolution
- **Window:** A player's **last $W = 10$ completed league appearances with `minutes_played > 0`** before `as_of_date`, indexed $i = 0$ (most recent) to $n - 1$ (oldest).
- **No invented ratings:** Players with **0 played minutes** in the window receive `form_rating = null`.
- **Position cohort ($p \in \{\text{GK}, \text{DF}, \text{MF}, \text{FW}\}$):** Resolved as the player's modal position across **started** appearances (`started = 1`, with `formation_place = 1 → GK`), falling back to recorded saves / `primary_position` only when a player has zero starts. This prevents bench-substitute labels from misclassifying outfield players.

### 1.2 Recency & Minutes Weighting
For each appearance $i \in \{0, \dots, n-1\}$ in the player's window:
- **Exponential recency weight:** $r_i = \gamma^i$ with $\gamma = 0.85$ (latest match $= 1.00$, 5th most recent $= 0.52$, 10th $= 0.23$).
- **Effective minutes & 90-minute equivalents:**
  $$M_{\text{eff}} = \sum_{i=0}^{n-1} r_i \cdot \text{minutes}_i, \qquad N_{90} = \frac{M_{\text{eff}}}{90}$$
- **Weighted per-90 rate** for any counting statistic $x_i$:
  $$\hat{x}_{90} = \frac{\sum_{i=0}^{n-1} r_i \cdot x_i}{N_{90}}$$
- **Team-level defensive/impact stats** (`team_goals_against`, `team_goal_diff`) are prorated by $\text{minutes}_i / 90$ per appearance; **clean-sheet rate** credits appearances with $\ge 45$ minutes where `team_goals_against = 0`, weighted by $r_i \cdot \text{minutes}_i / M_{\text{eff}}$.
- **Goalkeeper save percentage** is computed over recency-weighted totals $\frac{\sum r_i \cdot \text{saves}_i}{\sum r_i \cdot (\text{saves}_i + \text{conceded}_i)}$ (neutral prior `0.70` if zero shots faced).

### 1.3 Position-Specific Metric Weights
Weights sum to $\sum_m |w_{p, m}| = 1.0$ within every position group. Positive weights reward higher values; negative weights reward lower values:

| Position | Metric | Weight | Polarity |
|---|---|---:|---|
| **GK** | `saves_p90` | `+0.30` | Higher is better |
| **GK** | `save_pct` | `+0.25` | Higher is better |
| **GK** | `gk_conceded_p90` | `-0.25` | Lower is better |
| **GK** | `clean_sheet_rate` | `+0.15` | Higher is better |
| **GK** | `discipline_p90` (`YC + 3×RC`) | `-0.05` | Lower is better |
| **DF** | `team_conceded_p90` | `-0.30` | Lower is better |
| **DF** | `clean_sheet_rate` | `+0.20` | Higher is better |
| **DF** | `team_gd_p90` | `+0.20` | Higher is better |
| **DF** | `goal_contrib_p90` (`G + A`) | `+0.12` | Higher is better |
| **DF** | `sot_p90` (shots on target) | `+0.05` | Higher is better |
| **DF** | `fouls_suffered_p90` | `+0.05` | Higher is better |
| **DF** | `discipline_p90` | `-0.08` | Lower is better |
| **MF** | `goals_p90` | `+0.22` | Higher is better |
| **MF** | `assists_p90` | `+0.22` | Higher is better |
| **MF** | `team_gd_p90` | `+0.16` | Higher is better |
| **MF** | `sot_p90` | `+0.14` | Higher is better |
| **MF** | `fouls_suffered_p90` | `+0.10` | Higher is better |
| **MF** | `shots_p90` | `+0.08` | Higher is better |
| **MF** | `discipline_p90` | `-0.08` | Lower is better |
| **FW** | `goals_p90` | `+0.36` | Higher is better |
| **FW** | `assists_p90` | `+0.18` | Higher is better |
| **FW** | `sot_p90` | `+0.18` | Higher is better |
| **FW** | `shots_p90` | `+0.10` | Higher is better |
| **FW** | `team_gd_p90` | `+0.08` | Higher is better |
| **FW** | `fouls_suffered_p90` | `+0.06` | Higher is better |
| **FW** | `discipline_p90` | `-0.04` | Lower is better |

### 1.4 Peer Standardization, Empirical Bayes Shrinkage & 0–10 Scaling
1. **Cohort distribution:** For each position group $p$ and metric $m$, compute mean $\mu_{p, m}$ and standard deviation $\sigma_{p, m}$ across all peers in $p$ with at least `min_peer_minutes = 180` raw minutes in the window, winsorized at the 2nd–98th percentiles to prevent extreme outliers from distorting the cohort scale.
2. **Clipped metric z-scores & raw composite:**
   $$z_{i, m} = \operatorname{clip}\!\left(\frac{\hat{x}_{i, m} - \mu_{p, m}}{\max(\sigma_{p, m}, 10^{-4})},\ -3.0,\ +3.0\right), \qquad z_{\text{raw}, i} = \sum_m w_{p, m} \cdot z_{i, m}$$
3. **Position-level dispersion equalization:** Divide by the qualified peer standard deviation $\sigma_{\text{comp}, p} = \max(\operatorname{std}(z_{\text{raw}} \mid p),\ 0.25)$ so `GK`, `DF`, `MF`, and `FW` share the exact same rating spread ($z_{\text{std}, i} = z_{\text{raw}, i} / \sigma_{\text{comp}, p}$).
4. **Empirical Bayes minutes shrinkage:** Pull small-sample cameos smoothly toward the peer mean ($M_0 = 270$ minutes, i.e., 3 full matches):
   $$s_i = \frac{M_{\text{eff}, i}}{M_{\text{eff}, i} + 270.0}, \qquad z_{\text{final}, i} = s_i \cdot z_{\text{std}, i}$$
5. **Bounded 0–10 score:**
   $$\text{FormRating}_i = \operatorname{round}\!\left(\operatorname{clip}\!\left(6.50 + 0.95 \cdot z_{\text{final}, i},\ 0.0,\ 10.0\right),\ 2\right)$$

---

## 2. Live `2026-27` Distribution Snapshot (as of `2026-11-29`)

Computed across `23,989` finished Top-5 appearances (`2,305` rated players, `456` unrated 0-minute squad players):

| Position | Players (`>=270m`) | Mean | Std Dev | Range | Top Rated (2026/27 Snapshot) |
|---|---:|---:|---:|---|---|
| **GK** | 116 | `6.52` | `0.55` | `5.16 – 7.93` | Ángel Fortuño (`7.93`), Dennis Seimen (`7.63`), Egil Selvik (`7.52`) |
| **DF** | 511 | `6.53` | `0.51` | `5.35 – 7.87` | Alejandro Grimaldo (`7.87`), Ben White (`7.85`), Aitor Paredes (`7.77`) |
| **MF** | 615 | `6.51` | `0.51` | `5.51 – 8.55` | Antonio Nusa (`8.55`), Christopher Nkunku (`8.44`), Michael Olise (`8.38`) |
| **FW** | 273 | `6.55` | `0.50` | `5.58 – 8.40` | Donyell Malen (`8.40`), Lamine Yamal (`7.94`), Kylian Mbappé (`7.86`) |

---

## 3. Probable Starting XI Builder

1. **Confirmed override:** Whenever official confirmed starters exist for a match (`lineup_status = "confirmed"`), `build_confirmed_lineup` emits those exact 11 starters with `start_probability = 1.0`, preserving their pitch `(line, slot)` coordinates and pre-match `form_rating`.
2. **Preferred formation:** Over a club's last $K = 8$ completed league matches prior to `as_of_date`, compute the recency-weighted ($\gamma = 0.85$) modal valid formation (`^[1-9][0-9]?(?:-[1-9][0-9]?){1,4}$`, outfield sum $= 10$; fallback `4-2-3-1`).
3. **Pitch `(line, slot)` templates:** Map tactical lines (`line = 0` for GK, `1..K` for defensive/midfield/attack lines; left-to-right `slot = 1..count`) and align ESPN's `formationPlace` indices (`1..11`) directly onto each tactical slot. Every generated XI guarantees 11 unique players and 11 unique `(line, slot)` coordinates matching `contracts/match.schema.json`.
4. **Availability filtering (`injuries` table):**
   - `injury` and `suspension` (both `confirmed` and `estimated` red/yellow-threshold suspensions) are **excluded** (`multiplier = 0.0`).
   - `absence_unexplained` (`estimated`, absent from last 2 consecutive matchday squads) receives `multiplier = 0.05` so active deputies start ahead of missing players.
   - `card_risk` (1 yellow away from suspension threshold) remains **eligible** (`multiplier = 1.0`).
5. **Start probability & optimal assignment:**
   - Candidate recency-weighted start probability uses Laplace smoothing over the last $K = 8$ matches ($\gamma = 0.80$):
     $$p_{\text{start}} = \operatorname{clip}\!\left(\frac{\sum \gamma^i \cdot \mathbb{I}(\text{started}_i) + 0.35}{\sum \gamma^i + 0.70} \cdot \text{mult},\ 0.05,\ 0.98\right)$$
   - Candidates are matched to the 11 formation slots via exact Kuhn-Munkres (Hungarian) linear sum assignment combining start rate, minutes share, historical `formationPlace` affinity, position compatibility (with a hard GK guard on `(line=0, slot=1)`), and a mild form tie-breaker.
6. **Graceful degradation:** If fewer than 11 real squad players exist in history, `build_probable_xi` returns `None` rather than fabricating players. Verified **96/96** active `2026-27` Top-5 clubs produce valid contract-compliant Probable XIs.
