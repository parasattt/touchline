"""Probable Starting XI builder with formation, pitch (line, slot), and start probabilities.

Builds contract-compliant 11-player lineups (matching ``contracts/match.schema.json``):
- Uses confirmed lineups verbatim (``lineup_status="confirmed"``, ``start_probability=1.0``)
  whenever official match starters are already persisted.
- Otherwise constructs a probable XI from recent ESPN league appearances, excluding
  confirmed/estimated injuries and suspensions (and heavily penalizing unexplained
  consecutive squad absences), and assigns players optimally to the club's modal
  formation's ``(line, slot)`` coordinates via linear sum assignment.
- Never invents players: returns ``None`` cleanly when fewer than 11 real squad players
  exist in history.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from touchline.db.store import TouchlineStore
from touchline.models.form_rating import (
    AppearanceRecord,
    PlayerFormRating,
    PositionGroup,
    resolve_player_position,
)


def _hungarian_min_assignment(cost: Sequence[Sequence[float]]) -> tuple[list[int], list[int]]:
    """Exact Kuhn-Munkres (Hungarian) minimum-cost assignment for rectangular matrices.

    Supports ``n_rows >= n_cols`` (here ``n_candidates >= 11`` slots) in ``O(n_cols^2 * n_rows)``
    time with zero external dependencies. Returns ``(row_indices, col_indices)`` of length
    ``n_cols``, where each column ``j`` is matched to a unique row ``row_indices[j]``.
    """
    n_rows = len(cost)
    n_cols = len(cost[0]) if n_rows > 0 else 0
    if n_cols == 0:
        return [], []
    # Transpose so the algorithm operates on `m <= n` (slots x candidates)
    m, n = n_cols, n_rows
    mat = [[float(cost[r][c]) for r in range(n)] for c in range(m)]

    u = [0.0] * (m + 1)
    v = [0.0] * (n + 1)
    p = [0] * (n + 1)
    way = [0] * (n + 1)
    inf = float("inf")

    for i in range(1, m + 1):
        p[0] = i
        j0 = 0
        minv = [inf] * (n + 1)
        used = [False] * (n + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = inf
            j1 = 0
            row_i0 = mat[i0 - 1]
            for j in range(1, n + 1):
                if not used[j]:
                    cur = row_i0[j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(n + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    col_to_row = [0] * m
    for j in range(1, n + 1):
        if p[j] > 0:
            col_to_row[p[j] - 1] = j - 1
    return col_to_row, list(range(m))


FORMATION_RE = re.compile(r"^[1-9][0-9]?(?:-[1-9][0-9]?){1,4}$")
DEFAULT_FORMATION = "4-2-3-1"

LineupStatus = Literal["confirmed", "probable"]


@dataclass(frozen=True)
class PitchSlot:
    """Single tactical slot on the pitch graphic."""

    line: int  # 0 = GK, 1..5 = outfield tactical lines
    slot: int  # 1..line_count (left-to-right)
    expected_position: PositionGroup
    espn_formation_place: int


@dataclass(frozen=True)
class AbsenceRecord:
    """Confirmed or inferred injury/suspension/absence record."""

    club_id: str
    player_id: str
    category: str  # 'injury' | 'suspension' | 'card_risk' | 'absence_unexplained'
    status_flag: str  # 'confirmed' | 'estimated'


@dataclass(frozen=True)
class ClubMatchHistory:
    """Minimal recent match metadata for formation selection."""

    match_id: str
    match_date: str
    formation: str | None
    season_id: str | None = None


@dataclass(frozen=True)
class LineupPlayer:
    """Single player placed in a confirmed or probable starting XI."""

    player_id: str
    player_name: str
    position: PositionGroup
    line: int
    slot: int
    start_probability: float
    form_rating: float | None

    def to_contract_dict(self) -> dict[str, Any]:
        return {
            "player": {"id": self.player_id, "name": self.player_name},
            "position": self.position,
            "line": self.line,
            "slot": self.slot,
            "start_probability": self.start_probability,
            "form_rating": self.form_rating,
        }


@dataclass(frozen=True)
class ProbableLineup:
    """Contract-aligned 11-player lineup with formation, pitch coordinates, and metadata."""

    club_id: str
    formation: str
    lineup_status: LineupStatus
    players: tuple[LineupPlayer, ...]
    excluded_player_ids: tuple[str, ...]

    def to_contract_dict(self) -> dict[str, Any]:
        return {
            "formation": self.formation,
            "players": [p.to_contract_dict() for p in self.players],
        }


@dataclass(frozen=True)
class ProbableXIConfig:
    """Hyperparameters for recent-match formation and starting XI estimation."""

    recent_matches_window: int = 8
    formation_decay: float = 0.85
    start_decay: float = 0.80
    prior_season_decay: float = 0.65
    unexplained_absence_penalty: float = 0.05
    min_start_prob: float = 0.05
    max_start_prob: float = 0.98


# Explicit ESPN formationPlace -> (line, slot, expected_position) templates for top formations.
# Left-to-right pitch slots (slot=1 left, slot=N right), verified against ESPN 2026/27 rosters.
_KNOWN_FORMATION_TEMPLATES: dict[str, tuple[tuple[int, int, PositionGroup, int], ...]] = {
    "4-2-3-1": (
        (0, 1, "GK", 1),
        (1, 1, "DF", 3),
        (1, 2, "DF", 6),
        (1, 3, "DF", 5),
        (1, 4, "DF", 2),
        (2, 1, "MF", 8),
        (2, 2, "MF", 4),
        (3, 1, "MF", 11),
        (3, 2, "MF", 10),
        (3, 3, "MF", 7),
        (4, 1, "FW", 9),
    ),
    "4-3-3": (
        (0, 1, "GK", 1),
        (1, 1, "DF", 3),
        (1, 2, "DF", 6),
        (1, 3, "DF", 5),
        (1, 4, "DF", 2),
        (2, 1, "MF", 8),
        (2, 2, "MF", 4),
        (2, 3, "MF", 7),
        (3, 1, "FW", 11),
        (3, 2, "FW", 9),
        (3, 3, "FW", 10),
    ),
    "4-4-2": (
        (0, 1, "GK", 1),
        (1, 1, "DF", 3),
        (1, 2, "DF", 6),
        (1, 3, "DF", 5),
        (1, 4, "DF", 2),
        (2, 1, "MF", 11),
        (2, 2, "MF", 8),
        (2, 3, "MF", 4),
        (2, 4, "MF", 7),
        (3, 1, "FW", 10),
        (3, 2, "FW", 9),
    ),
    "3-4-2-1": (
        (0, 1, "GK", 1),
        (1, 1, "DF", 6),
        (1, 2, "DF", 5),
        (1, 3, "DF", 4),
        (2, 1, "MF", 3),
        (2, 2, "MF", 8),
        (2, 3, "MF", 7),
        (2, 4, "MF", 2),
        (3, 1, "FW", 11),
        (3, 2, "FW", 10),
        (4, 1, "FW", 9),
    ),
    "3-5-2": (
        (0, 1, "GK", 1),
        (1, 1, "DF", 6),
        (1, 2, "DF", 5),
        (1, 3, "DF", 4),
        (2, 1, "MF", 3),
        (2, 2, "MF", 11),
        (2, 3, "MF", 8),
        (2, 4, "MF", 7),
        (2, 5, "MF", 2),
        (3, 1, "FW", 10),
        (3, 2, "FW", 9),
    ),
    "3-4-3": (
        (0, 1, "GK", 1),
        (1, 1, "DF", 6),
        (1, 2, "DF", 5),
        (1, 3, "DF", 4),
        (2, 1, "MF", 3),
        (2, 2, "MF", 8),
        (2, 3, "MF", 7),
        (2, 4, "MF", 2),
        (3, 1, "FW", 11),
        (3, 2, "FW", 9),
        (3, 3, "FW", 10),
    ),
    "4-1-4-1": (
        (0, 1, "GK", 1),
        (1, 1, "DF", 3),
        (1, 2, "DF", 6),
        (1, 3, "DF", 5),
        (1, 4, "DF", 2),
        (2, 1, "MF", 4),
        (3, 1, "MF", 11),
        (3, 2, "MF", 8),
        (3, 3, "MF", 10),
        (3, 4, "MF", 7),
        (4, 1, "FW", 9),
    ),
    "5-4-1": (
        (0, 1, "GK", 1),
        (1, 1, "DF", 3),
        (1, 2, "DF", 6),
        (1, 3, "DF", 5),
        (1, 4, "DF", 4),
        (1, 5, "DF", 2),
        (2, 1, "MF", 11),
        (2, 2, "MF", 8),
        (2, 3, "MF", 10),
        (2, 4, "MF", 7),
        (3, 1, "FW", 9),
    ),
    "5-3-2": (
        (0, 1, "GK", 1),
        (1, 1, "DF", 3),
        (1, 2, "DF", 6),
        (1, 3, "DF", 5),
        (1, 4, "DF", 4),
        (1, 5, "DF", 2),
        (2, 1, "MF", 11),
        (2, 2, "MF", 8),
        (2, 3, "MF", 7),
        (3, 1, "FW", 10),
        (3, 2, "FW", 9),
    ),
}


def is_valid_formation(formation: str | None) -> bool:
    """Check whether a formation string obeys contracts/match.schema.json and sums to 10."""
    if not formation or not FORMATION_RE.match(formation):
        return False
    parts = [int(p) for p in formation.split("-")]
    return sum(parts) == 10 and 2 <= len(parts) <= 5


def formation_slots(formation: str) -> tuple[PitchSlot, ...]:
    """Expand a valid formation string into 11 unique ``PitchSlot`` pitch coordinates."""
    if not is_valid_formation(formation):
        formation = DEFAULT_FORMATION
    if formation in _KNOWN_FORMATION_TEMPLATES:
        return tuple(
            PitchSlot(line=ln, slot=sl, expected_position=pos, espn_formation_place=fp)
            for ln, sl, pos, fp in _KNOWN_FORMATION_TEMPLATES[formation]
        )

    parts = [int(p) for p in formation.split("-")]
    slots: list[PitchSlot] = [
        PitchSlot(line=0, slot=1, expected_position="GK", espn_formation_place=1)
    ]
    next_fp = 2
    n_lines = len(parts)
    for idx, count in enumerate(parts):
        line_num = idx + 1
        if idx == 0:
            exp_pos: PositionGroup = "DF"
        elif idx == n_lines - 1:
            exp_pos = "FW"
        else:
            exp_pos = "MF"
        for slot_idx in range(1, count + 1):
            slots.append(
                PitchSlot(
                    line=line_num,
                    slot=slot_idx,
                    expected_position=exp_pos,
                    espn_formation_place=next_fp,
                )
            )
            next_fp += 1
    return tuple(slots)


def _absence_multiplier(
    absences: Sequence[AbsenceRecord], config: ProbableXIConfig
) -> tuple[float, bool]:
    """Compute availability multiplier and exclusion flag for a player's active absence records."""
    mult = 1.0
    excluded = False
    for ab in absences:
        if ab.category in {"injury", "suspension"}:
            # Both confirmed injuries/suspensions and estimated red/yellow-threshold bans exclude
            return 0.0, True
        if ab.category == "absence_unexplained":
            if ab.status_flag == "confirmed":
                return 0.0, True
            mult = min(mult, config.unexplained_absence_penalty)
            excluded = True
        # 'card_risk' (1 yellow away from ban) remains eligible to start
    return mult, excluded


def _select_modal_formation(
    match_history: Sequence[ClubMatchHistory],
    config: ProbableXIConfig,
    *,
    current_season: str | None = None,
) -> str:
    """Pick the club's recency-weighted modal valid formation over recent matches."""
    recent = sorted(match_history, key=lambda m: (m.match_date, m.match_id), reverse=True)[
        : config.recent_matches_window
    ]
    scores: dict[str, float] = defaultdict(float)
    for i, m in enumerate(recent):
        if m.formation and is_valid_formation(m.formation):
            season_mult = (
                config.prior_season_decay
                if (
                    current_season is not None
                    and m.season_id is not None
                    and m.season_id != current_season
                )
                else 1.0
            )
            scores[m.formation] += (config.formation_decay**i) * season_mult
    if not scores:
        return DEFAULT_FORMATION
    return max(scores.items(), key=lambda item: (item[1], item[0]))[0]


def build_confirmed_lineup(
    *,
    club_id: str,
    formation: str | None,
    confirmed_starters: Sequence[AppearanceRecord],
    form_ratings: Mapping[str, PlayerFormRating],
) -> ProbableLineup | None:
    """Convert 11 confirmed match starters into a contract-compliant ``ProbableLineup``."""
    starters = [s for s in confirmed_starters if s.started]
    if len(starters) != 11:
        return None
    clean_form = (
        formation
        if (formation is not None and is_valid_formation(formation))
        else DEFAULT_FORMATION
    )
    slots = formation_slots(clean_form)

    # Match confirmed starters to slots using exact espn_formation_place first, then position
    n = 11
    cost: list[list[float]] = [[0.0] * n for _ in range(n)]
    for r_idx, st in enumerate(starters):
        st_pos = resolve_player_position([st])
        for c_idx, sl in enumerate(slots):
            score = 0.0
            if st.formation_place == sl.espn_formation_place:
                score += 100.0
            if st_pos == sl.expected_position:
                score += 20.0
            elif sl.expected_position == "GK" or st_pos == "GK":
                score -= 200.0
            cost[r_idx][c_idx] = -score

    row_ind, col_ind = _hungarian_min_assignment(cost)
    placed: list[LineupPlayer] = []
    for r_i, c_i in zip(row_ind, col_ind, strict=True):
        st = starters[r_i]
        sl = slots[c_i]
        fr = form_ratings.get(st.player_id)
        pos = fr.position if fr is not None else resolve_player_position([st])
        placed.append(
            LineupPlayer(
                player_id=st.player_id,
                player_name=st.player_name,
                position=pos,
                line=sl.line,
                slot=sl.slot,
                start_probability=1.0,
                form_rating=fr.form_rating if fr is not None else None,
            )
        )
    placed.sort(key=lambda p: (p.line, p.slot))
    return ProbableLineup(
        club_id=club_id,
        formation=clean_form,
        lineup_status="confirmed",
        players=tuple(placed),
        excluded_player_ids=(),
    )


def build_probable_xi(
    *,
    club_id: str,
    match_history: Sequence[ClubMatchHistory],
    club_appearances: Sequence[AppearanceRecord],
    absences: Sequence[AbsenceRecord],
    form_ratings: Mapping[str, PlayerFormRating],
    as_of_date: str | None = None,
    current_season: str | None = None,
    config: ProbableXIConfig = ProbableXIConfig(),
) -> ProbableLineup | None:
    """Construct a probable starting XI with pitch ``(line, slot)`` and start probabilities.

    Returns ``None`` if fewer than 11 eligible squad players exist in recent history.
    When ``current_season`` is given, prior-season matches in the window are smoothly
    decayed via ``config.prior_season_decay`` so returning clubs maintain MW1–MW4
    continuity while current-season selections dominate once played.
    """
    hist = [m for m in match_history if as_of_date is None or m.match_date < as_of_date]
    hist.sort(key=lambda m: (m.match_date, m.match_id), reverse=True)
    recent_matches = hist[: config.recent_matches_window]
    if not recent_matches:
        return None

    match_weight_by_id: dict[str, float] = {}
    for idx, m in enumerate(recent_matches):
        season_mult = (
            config.prior_season_decay
            if (
                current_season is not None
                and m.season_id is not None
                and m.season_id != current_season
            )
            else 1.0
        )
        match_weight_by_id[m.match_id] = (config.start_decay**idx) * season_mult
    total_match_weight = sum(match_weight_by_id.values())

    apps_in_window = [
        a
        for a in club_appearances
        if a.club_id == club_id
        and (as_of_date is None or a.match_date < as_of_date)
        and a.match_id in match_weight_by_id
    ]
    if not apps_in_window:
        return None

    by_player_all: dict[str, list[AppearanceRecord]] = defaultdict(list)
    for a in club_appearances:
        if a.club_id == club_id and (as_of_date is None or a.match_date < as_of_date):
            by_player_all[a.player_id].append(a)

    by_player_recent: dict[str, list[AppearanceRecord]] = defaultdict(list)
    for a in apps_in_window:
        by_player_recent[a.player_id].append(a)

    abs_by_player: dict[str, list[AbsenceRecord]] = defaultdict(list)
    for ab in absences:
        if ab.club_id == club_id:
            abs_by_player[ab.player_id].append(ab)

    formation = _select_modal_formation(recent_matches, config, current_season=current_season)
    slots = formation_slots(formation)

    # Score every candidate player in the squad
    candidates: list[tuple[str, str, PositionGroup, float, float, dict[int, float]]] = []
    excluded_ids: list[str] = []

    for pid, all_recs in by_player_all.items():
        all_recs.sort(key=lambda r: (r.match_date, r.match_id))
        pname = all_recs[-1].player_name
        fr = form_ratings.get(pid)
        pos = fr.position if fr is not None else resolve_player_position(all_recs)

        mult, is_excl = _absence_multiplier(abs_by_player.get(pid, ()), config)
        if is_excl:
            excluded_ids.append(pid)
        if mult <= 0.0:
            # Confirmed/estimated injury or suspension -> hard exclude
            continue

        rec_apps = by_player_recent.get(pid, [])
        weighted_starts = 0.0
        weighted_minutes = 0.0
        fp_weights: dict[int, float] = defaultdict(float)
        for a in rec_apps:
            w = match_weight_by_id[a.match_id]
            weighted_minutes += w * (a.minutes_played / 90.0)
            if a.started:
                weighted_starts += w
                if a.formation_place is not None:
                    fp_weights[a.formation_place] += w

        # Smoothed recency start probability (Laplace prior avoids degenerate 0/1 estimates)
        raw_prob = (weighted_starts + 0.35) / (total_match_weight + 0.70)
        start_prob = max(config.min_start_prob, min(config.max_start_prob, raw_prob * mult))

        # Overall selection score prioritizes recent starts, minutes share, and mild form tie-break
        form_bonus = ((fr.form_rating - 6.5) * 0.05) if (fr and fr.form_rating is not None) else 0.0
        sel_score = (
            (weighted_starts / max(total_match_weight, 1e-6)) * 6.0
            + (weighted_minutes / max(total_match_weight, 1e-6)) * 2.5
            + form_bonus
        ) * mult

        candidates.append((pid, pname, pos, start_prob, sel_score, fp_weights))

    if len(candidates) < 11:
        return None

    # Build optimal rectangular assignment matrix: len(candidates) x 11 slots
    n_cand = len(candidates)
    cost: list[list[float]] = [[0.0] * 11 for _ in range(n_cand)]
    pos_compat: dict[tuple[PositionGroup, PositionGroup], float] = {
        ("GK", "GK"): 15.0,
        ("DF", "DF"): 4.0,
        ("MF", "MF"): 4.0,
        ("FW", "FW"): 4.0,
        ("MF", "FW"): 1.8,
        ("FW", "MF"): 1.8,
        ("DF", "MF"): 1.0,
        ("MF", "DF"): 1.0,
        ("DF", "FW"): -2.0,
        ("FW", "DF"): -2.0,
    }

    for r_idx, (_, _, pos, _, sel_score, fp_weights) in enumerate(candidates):
        total_fp_w = sum(fp_weights.values())
        for c_idx, sl in enumerate(slots):
            if (sl.expected_position == "GK") != (pos == "GK"):
                score = -100.0 + sel_score
            else:
                fp_affinity = (
                    (fp_weights.get(sl.espn_formation_place, 0.0) / total_fp_w) * 3.5
                    if total_fp_w > 0.0
                    else 0.0
                )
                p_bonus = pos_compat.get((pos, sl.expected_position), 0.0)
                score = sel_score + p_bonus + fp_affinity
            cost[r_idx][c_idx] = -score

    row_ind, col_ind = _hungarian_min_assignment(cost)
    placed: list[LineupPlayer] = []
    for r_i, c_i in zip(row_ind, col_ind, strict=True):
        pid, pname, pos, start_prob, _, _ = candidates[r_i]
        sl = slots[c_i]
        fr = form_ratings.get(pid)
        placed.append(
            LineupPlayer(
                player_id=pid,
                player_name=pname,
                position=pos,
                line=sl.line,
                slot=sl.slot,
                start_probability=round(start_prob, 3),
                form_rating=fr.form_rating if fr is not None else None,
            )
        )

    placed.sort(key=lambda p: (p.line, p.slot))
    return ProbableLineup(
        club_id=club_id,
        formation=formation,
        lineup_status="probable",
        players=tuple(placed),
        excluded_player_ids=tuple(sorted(set(excluded_ids))),
    )


def load_club_history_and_absences_from_store(
    store: TouchlineStore,
    *,
    club_id: str,
    as_of_date: str | None = None,
) -> tuple[list[ClubMatchHistory], list[AbsenceRecord]]:
    """Load recent finished league formations and active injury/suspension entries for a club."""
    sql = """
        SELECT match_id, match_date, season_id,
               CASE WHEN home_club_id = ? THEN home_formation ELSE away_formation END AS formation
        FROM matches
        WHERE status = 'FINISHED'
          AND (home_club_id = ? OR away_club_id = ?)
    """
    params: list[str] = [club_id, club_id, club_id]
    if as_of_date is not None:
        sql += " AND match_date < ?"
        params.append(as_of_date)
    sql += " ORDER BY match_date DESC, kickoff_utc DESC"

    m_rows = store.conn.execute(sql, params).fetchall()
    history = [
        ClubMatchHistory(
            match_id=str(r["match_id"]),
            match_date=str(r["match_date"]),
            formation=str(r["formation"]) if r["formation"] is not None else None,
            season_id=str(r["season_id"]) if r["season_id"] is not None else None,
        )
        for r in m_rows
    ]

    inj_rows = store.conn.execute(
        """
        SELECT club_id, player_id, category, status_flag
        FROM injuries
        WHERE club_id = ?
          AND player_id IS NOT NULL
        """,
        (club_id,),
    ).fetchall()
    absences = [
        AbsenceRecord(
            club_id=str(r["club_id"]),
            player_id=str(r["player_id"]),
            category=str(r["category"]),
            status_flag=str(r["status_flag"]),
        )
        for r in inj_rows
    ]
    return history, absences
