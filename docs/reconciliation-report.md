# Phase 1 Entity Reconciliation & Unmatched-Entities Report

- **Generated (UTC)**: `2026-11-28T19:20:29.373084+00:00`
- **Resolved club lookups**: `141890`
- **Dynamic Tier-2 Elo-only clubs**: `0`
- **Resolved matches**: `70829`
- **Unmatched clubs (Tier 1 blocking)**: `0`
- **Unmatched matches (blocking)**: `0`

## Known Collision Traps Audit

| Case | Input String | Expected Canonical ID | Resolved ID | Status |
|---|---|---|---|---|
| Paris FC (Ligue 1) | `Paris FC` | `paris-fc` | `paris-fc` | **PASS** |
| Paris SG (FDCU) | `Paris SG` | `paris-sg` | `paris-sg` | **PASS** |
| Paris Saint-Germain FC (openfootball) | `Paris Saint-Germain FC` | `paris-sg` | `paris-sg` | **PASS** |
| AC Milan (ESPN/openfootball) | `AC Milan` | `ac-milan` | `ac-milan` | **PASS** |
| Milan (FDCU) | `Milan` | `ac-milan` | `ac-milan` | **PASS** |
| FC Internazionale Milano (openfootball) | `FC Internazionale Milano` | `inter-milan` | `inter-milan` | **PASS** |
| Internazionale (ESPN) | `Internazionale` | `inter-milan` | `inter-milan` | **PASS** |
| Inter (FDCU) | `Inter` | `inter-milan` | `inter-milan` | **PASS** |
| FC Cologne (ESPN exonym) | `FC Cologne` | `fc-koln` | `fc-koln` | **PASS** |
| 1. FC Köln (openfootball) | `1. FC Köln` | `fc-koln` | `fc-koln` | **PASS** |
| FC Koln (FDCU) | `FC Koln` | `fc-koln` | `fc-koln` | **PASS** |
| Deportivo A Coruña (FotMob Galician) | `Deportivo A Coruña` | `deportivo-la-coruna` | `deportivo-la-coruna` | **PASS** |
| La Coruna (FDCU) | `La Coruna` | `deportivo-la-coruna` | `deportivo-la-coruna` | **PASS** |
| RC Deportivo La Coruña (openfootball) | `RC Deportivo La Coruña` | `deportivo-la-coruna` | `deportivo-la-coruna` | **PASS** |
| Deportivo (ESPN) | `Deportivo` | `deportivo-la-coruna` | `deportivo-la-coruna` | **PASS** |
| Deportivo Alavés (distinct club!) | `Deportivo Alavés` | `deportivo-alaves` | `deportivo-alaves` | **PASS** |
| Alaves (FDCU) | `Alaves` | `deportivo-alaves` | `deportivo-alaves` | **PASS** |

## Unmatched Clubs

None (0 unmatched clubs across all Tier-1 sources and seasons).

## Unmatched Matches

None (0 unmatched league matches).

## Database Row Counts

| Table | Rows |
|---|---:|
| `competitions` | 10 |
| `seasons` | 17 |
| `clubs` | 326 |
| `club_aliases` | 866 |
| `club_source_map` | 553 |
| `players` | 2,762 |
| `matches` | 64,985 |
| `match_team_stats` | 58,920 |
| `match_events` | 9,279 |
| `appearances` | 24,402 |
| `shots` | 0 |
| `club_elo_daily` | 127,835 |
| `coaches` | 119 |
| `injuries` | 190 |
| `match_odds_offline` | 29,441 |
