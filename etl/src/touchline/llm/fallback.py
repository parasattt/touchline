"""Deterministic localized (en / kk / ru) fallback narrative and key-factor generator.

Guarantees that Touchline always produces grounded, fan-readable 2-3 sentence match
explanations and localized key-factor chips directly from the ``MatchFeaturePack`` —
without inventing stats or mentioning odds — whenever ``LLM_API_KEY`` is unset or
an upstream LLM call fails validation after its retry.
"""

from __future__ import annotations

from touchline.llm.schemas import (
    LlmKeyFactor,
    LlmNarrativeOutput,
    LlmProbabilities,
    LlmScore,
    LlmScorerEvent,
    SupportedLang,
)
from touchline.models.feature_pack import MatchFeaturePack


def _form_str(form: tuple[str, ...]) -> str:
    return "-".join(form[:5]) if form else "—"


def _select_key_factors(pack: MatchFeaturePack, lang: SupportedLang) -> list[LlmKeyFactor]:
    probs = pack.baseline["probabilities"]
    xg = pack.baseline["expected_goals"]
    h_name = pack.home.short_name
    a_name = pack.away.short_name

    factors: list[LlmKeyFactor] = []

    # 1. Primary strength / venue factor
    h_p = float(probs["home_win"])
    a_p = float(probs["away_win"])
    if h_p >= a_p + 0.08:
        labels = {
            "en": f"{h_name} home edge",
            "kk": f"{h_name}: өз алаңындағы басымдық",
            "ru": f"Преимущество {h_name} дома",
        }
        factors.append(LlmKeyFactor(id="home_edge", label=labels[lang]))
    elif a_p >= h_p + 0.08:
        labels = {
            "en": f"{a_name} strength edge",
            "kk": f"{a_name}: класс басымдығы",
            "ru": f"Преимущество {a_name} по силе",
        }
        factors.append(LlmKeyFactor(id="away_edge", label=labels[lang]))
    else:
        labels = {
            "en": "Evenly matched contest",
            "kk": "Тең дәрежелі кездесу",
            "ru": "Равный баланс сил",
        }
        factors.append(LlmKeyFactor(id="balanced_matchup", label=labels[lang]))

    # 2. Expected goals tempo factor
    total_xg = float(xg["home"]) + float(xg["away"])
    if total_xg >= 2.85:
        labels = {
            "en": "High expected-goals tempo",
            "kk": "Жоғары xG қарқыны",
            "ru": "Высокий темп по xG",
        }
        factors.append(LlmKeyFactor(id="high_xg_tempo", label=labels[lang]))
    elif total_xg <= 2.15:
        labels = {
            "en": "Tight defensive profile",
            "kk": "Мығым қорғаныс ойыны",
            "ru": "Закрытый оборонительный сценарий",
        }
        factors.append(LlmKeyFactor(id="tight_defence", label=labels[lang]))
    else:
        labels = {
            "en": f"Projected xG {xg['home']:.2f}–{xg['away']:.2f}",
            "kk": f"Болжамды xG {xg['home']:.2f}–{xg['away']:.2f}",
            "ru": f"Ожидаемые голы {xg['home']:.2f}–{xg['away']:.2f}",
        }
        factors.append(LlmKeyFactor(id="projected_xg", label=labels[lang]))

    # 3. Elo or key scorer / absence factor
    if pack.home.elo_rating is not None and pack.away.elo_rating is not None:
        elo_diff = abs(pack.home.elo_rating - pack.away.elo_rating)
        if elo_diff >= 80.0:
            leader = h_name if pack.home.elo_rating > pack.away.elo_rating else a_name
            labels = {
                "en": f"{leader} Elo rating gap",
                "kk": f"{leader}: Эло рейтингіндегі алшақтық",
                "ru": f"Отрыв {leader} по рейтингу Эло",
            }
            factors.append(LlmKeyFactor(id="elo_gap", label=labels[lang]))

    if pack.prediction_feedback is not None and len(factors) < 4:
        h_miss = pack.prediction_feedback.home_club_feedback.recent_misses
        a_miss = pack.prediction_feedback.away_club_feedback.recent_misses
        if h_miss or a_miss:
            labels = {
                "en": "Recent upset calibration check",
                "kk": "Соңғы сенсациялар ескерілді",
                "ru": "Учтены недавние осечки прогнозов",
            }
            factors.append(LlmKeyFactor(id="recent_upset_caution", label=labels[lang]))

    active_abs = [
        ab
        for ab in (*pack.home.absences, *pack.away.absences)
        if ab.category in {"injury", "suspension", "absence_unexplained"}
    ]
    if active_abs and len(factors) < 4:
        labels = {
            "en": "Estimated squad absences",
            "kk": "Құрамдағы болжамды шығындар",
            "ru": "Возможные потери в составах",
        }
        factors.append(LlmKeyFactor(id="squad_absences", label=labels[lang]))
    elif pack.scenario.events and len(factors) < 4:
        lead_scorer = pack.scenario.events[0].player_name
        labels = {
            "en": f"Key threat: {lead_scorer}",
            "kk": f"Негізгі қауіп: {lead_scorer}",
            "ru": f"Главная угроза: {lead_scorer}",
        }
        factors.append(LlmKeyFactor(id="key_scorer", label=labels[lang]))

    return factors[:4]


def _build_why_text(pack: MatchFeaturePack, lang: SupportedLang) -> str:
    h = pack.home
    a = pack.away
    probs = pack.baseline["probabilities"]
    sc = pack.baseline["predicted_score"]
    xg = pack.baseline["expected_goals"]

    h_pct = round(float(probs["home_win"]) * 100)
    d_pct = round(float(probs["draw"]) * 100)
    a_pct = round(float(probs["away_win"]) * 100)
    score_txt = f"{sc['home']}–{sc['away']}"
    xg_h = f"{float(xg['home']):.2f}"
    xg_a = f"{float(xg['away']):.2f}"

    top_scorer = pack.scenario.events[0].player_name if pack.scenario.events else None
    h_form = _form_str(h.last_5_form)
    a_form = _form_str(a.last_5_form)

    abs_names = [
        ab.player_name
        for ab in (*h.absences, *a.absences)
        if ab.category in {"injury", "suspension", "absence_unexplained"}
    ]
    recent_miss_note: tuple[str, str, str] | None = None
    if pack.prediction_feedback is not None:
        h_misses = pack.prediction_feedback.home_club_feedback.recent_misses
        a_misses = pack.prediction_feedback.away_club_feedback.recent_misses
        if h_misses:
            m0 = h_misses[0]
            recent_miss_note = (
                f" Recent upset caution: {h.short_name} dropped a {m0.actual_score} result vs "
                f"{m0.opponent_name} despite a {m0.predicted_score} forecast.",
                f" Сақтық белгісі: {h.short_name} {m0.opponent_name} клубына қарсы "
                f"{m0.predicted_score} болжамына қарамастан {m0.actual_score} нәтижесімен "
                "күтпеген нәтиже тіркеді.",
                f" Поправка на недавнюю осечку: {h.short_name} сыграл {m0.actual_score} с "
                f"{m0.opponent_name} при прогнозе {m0.predicted_score}.",
            )
        elif a_misses:
            m0 = a_misses[0]
            recent_miss_note = (
                f" Recent upset caution: {a.short_name} posted {m0.actual_score} vs "
                f"{m0.opponent_name} against a {m0.predicted_score} forecast.",
                f" Сақтық белгісі: {a.short_name} {m0.opponent_name} клубына қарсы "
                f"{m0.predicted_score} болжамына қарамастан {m0.actual_score} нәтижесін көрсетті.",
                f" Поправка на недавнюю осечку: {a.short_name} сыграл {m0.actual_score} с "
                f"{m0.opponent_name} при прогнозе {m0.predicted_score}.",
            )

    if lang == "en":
        if h_pct >= a_pct + 8:
            s1 = (
                f"{h.club_name} hold a {h_pct}% home win probability against {a.club_name} "
                f"({d_pct}% draw, {a_pct}% away), with expected goals at {xg_h}–{xg_a}."
            )
        elif a_pct >= h_pct + 8:
            s1 = (
                f"{a.club_name} hold a {a_pct}% away win probability over {h.club_name} "
                f"({d_pct}% draw, {h_pct}% home), with expected goals at {xg_a}–{xg_h}."
            )
        else:
            s1 = (
                f"Little separates {h.club_name} ({h_pct}%) and {a.club_name} ({a_pct}%), "
                f"with expected goals at {xg_h}–{xg_a} and a {d_pct}% draw probability."
            )
        s2 = (
            f"Recent league form ({h.short_name}: {h_form}; {a.short_name}: {a_form}) points "
            f"to {score_txt} as the projected scoreline, with scorers and minutes shown as an "
            "illustrative scenario."
        )
        if recent_miss_note is not None:
            s3 = recent_miss_note[0]
        elif top_scorer:
            s3 = f" {top_scorer} leads the projected attacking threat"
            if abs_names:
                s3 += f", with estimated squad availability flagging {abs_names[0]} as a doubt."
            else:
                s3 += " across the expected starting XIs."
        elif abs_names:
            s3 = f" Estimated squad availability notes {abs_names[0]} as a potential absence."
        else:
            s3 = ""
        return (s1 + " " + s2 + s3)[:640].strip()

    if lang == "kk":
        if h_pct >= a_pct + 8:
            s1 = (
                f"{h.club_name} өз алаңында {a.club_name} клубына қарсы {h_pct}% жеңіс "
                f"ықтималдығына ие (тең ойын {d_pct}%, қонақтар {a_pct}%; xG: {xg_h}–{xg_a})."
            )
        elif a_pct >= h_pct + 8:
            s1 = (
                f"{a.club_name} сырт алаңда {h.club_name} командасына қарсы {a_pct}% жеңіс "
                f"ықтималдығына ие (тең ойын {d_pct}%, алаң иелері {h_pct}%; xG: {xg_h}–{xg_a})."
            )
        else:
            s1 = (
                f"{h.club_name} ({h_pct}%) мен {a.club_name} ({a_pct}%) арасындағы тепе-теңдік "
                f"өте жақын: күтілетін голдар {xg_h}–{xg_a}, тең ойын ықтималдығы {d_pct}%."
            )
        s2 = (
            f"Соңғы лига нәтижелері ({h.short_name}: {h_form}; {a.short_name}: {a_form}) "
            f"{score_txt} есебін көрсетеді; гол авторлары мен минуттары иллюстративті сценарий "
            "ретінде берілген."
        )
        if recent_miss_note is not None:
            s3 = recent_miss_note[1]
        elif top_scorer:
            s3 = f" Шабуылдағы негізгі қауіп {top_scorer} тарапынан күтіледі."
        elif abs_names:
            s3 = f" Болжамды құрамда {abs_names[0]} қатысуы күмәнді."
        else:
            s3 = ""
        return (s1 + " " + s2 + s3)[:640].strip()

    # Russian ('ru')
    if h_pct >= a_pct + 8:
        s1 = (
            f"{h.club_name} имеет {h_pct}% вероятности победы дома против {a.club_name} "
            f"(ничья {d_pct}%, гости {a_pct}%) при ожидаемых голах {xg_h}–{xg_a}."
        )
    elif a_pct >= h_pct + 8:
        s1 = (
            f"{a.club_name} имеет {a_pct}% вероятности победы в гостях над {h.club_name} "
            f"(ничья {d_pct}%, хозяева {h_pct}%) при ожидаемых голах {xg_a}–{xg_h}."
        )
    else:
        s1 = (
            f"{h.club_name} ({h_pct}%) и {a.club_name} ({a_pct}%) подходят к встрече с "
            f"близкими шансами (xG {xg_h}–{xg_a}, вероятность ничьей {d_pct}%)."
        )
    s2 = (
        f"Форма в лиге ({h.short_name}: {h_form}; {a.short_name}: {a_form}) выделяет "
        f"счёт {score_txt}, а авторы и минуты голов приведены как иллюстративный сценарий."
    )
    if recent_miss_note is not None:
        s3 = recent_miss_note[2]
    elif top_scorer:
        s3 = f" Основная угроза в атаке связана с {top_scorer}."
    elif abs_names:
        s3 = f" По оценке доступности состава под вопросом участие {abs_names[0]}."
    else:
        s3 = ""
    return (s1 + " " + s2 + s3)[:640].strip()


def build_deterministic_fallback(pack: MatchFeaturePack, lang: SupportedLang) -> LlmNarrativeOutput:
    """Build a fully validated localized prediction directly from ``MatchFeaturePack``."""
    base_score = pack.baseline["predicted_score"]
    base_probs = pack.baseline["probabilities"]

    scorers = [
        LlmScorerEvent(
            player_id=e.player_id,
            player_name=e.player_name,
            team=e.team,
            minute=e.minute,
            added_time=e.added_time,
            confidence=e.confidence,
        )
        for e in pack.scenario.events
    ]
    return LlmNarrativeOutput(
        predicted_score=LlmScore(home=int(base_score["home"]), away=int(base_score["away"])),
        probabilities=LlmProbabilities(
            home_win=float(base_probs["home_win"]),
            draw=float(base_probs["draw"]),
            away_win=float(base_probs["away_win"]),
        ),
        predicted_scorers=scorers,
        key_factors=_select_key_factors(pack, lang),
        why=_build_why_text(pack, lang),
    )
