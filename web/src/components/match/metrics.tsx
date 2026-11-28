import { getTranslations } from "next-intl/server";
import type { Match } from "@/lib/data/types";

export async function MatchMetrics({
  match,
  locale,
}: {
  match: Match;
  locale: string;
}) {
  const [t, f] = await Promise.all([
    getTranslations({ locale, namespace: "Match" }),
    getTranslations({ locale, namespace: "Fixture" }),
  ]);
  const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 });
  const {
    shot_xg: shots,
    player_xg: playerXg,
    player_xa: playerXa,
    injuries,
    suspensions,
  } = match.observations;
  const shotTotals = shots.values?.reduce(
    (total, shot) => {
      total[shot.team] += shot.xg;
      return total;
    },
    { home: 0, away: 0 },
  );
  const expected = match.prediction?.expected_goals;
  const scale = Math.max(
    1,
    expected?.home ?? 0,
    expected?.away ?? 0,
    shotTotals?.home ?? 0,
    shotTotals?.away ?? 0,
  );

  function bars(
    title: string,
    values?: { home: number; away: number },
    partial = false,
  ) {
    return (
      <div className="score-panel">
        <h3 className="font-semibold">{title}</h3>
        {partial && <p className="empty-detail">{t("partial")}</p>}
        {values ? (
          <dl className="match-metric">
            {(["home", "away"] as const).map((side) => (
              <div key={side}>
                <dt>{match[side].short_name}</dt>
                <dd>
                  {format.format(values[side])}
                  <div aria-hidden="true" className="match-metric-track">
                    <span
                      style={{ width: `${(100 * values[side]) / scale}%` }}
                    />
                  </div>
                </dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="empty-detail">{f("unavailable")}</p>
        )}
      </div>
    );
  }

  function playerMetrics(title: string, coverage: typeof playerXg) {
    return (
      <div className="score-panel">
        <h3 className="font-semibold">{title}</h3>
        {coverage.availability === "partial" && (
          <p className="empty-detail">{t("partial")}</p>
        )}
        {coverage.values?.length ? (
          <ul className="match-players">
            {coverage.values.map(({ player, team, value }) => (
              <li key={`${team}-${player.id}`}>
                <span>
                  {player.name} <small>{match[team].short_name}</small>
                </span>
                <span className="match-stat">{format.format(value)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="empty-detail">
            {coverage.values ? t("noPlayers") : f("unavailable")}
          </p>
        )}
      </div>
    );
  }

  function absences(title: string, coverage: typeof injuries) {
    return (
      <div className="score-panel">
        <h3 className="font-semibold">{title}</h3>
        {coverage.availability === "estimated" && (
          <p className="match-chip">{t("estimated")}</p>
        )}
        {coverage.availability === "partial" && (
          <p className="empty-detail">{t("partial")}</p>
        )}
        {coverage.values?.length ? (
          <ul className="match-players">
            {coverage.values.map(({ player, team }) => (
              <li key={`${team}-${player.id}`}>
                <span>{player.name}</span>
                <small>{match[team].short_name}</small>
              </li>
            ))}
          </ul>
        ) : (
          <p className="empty-detail">
            {coverage.values ? t("noPlayers") : f("unavailable")}
          </p>
        )}
      </div>
    );
  }

  return (
    <>
      <section className="detail-section" aria-labelledby="match-xg">
        <h2 id="match-xg">{t("xg")}</h2>
        <div className="match-grid">
          {bars(t("forecastXg"), expected)}
          {bars(t("shotXg"), shotTotals, shots.availability === "partial")}
          {playerMetrics(t("playerXg"), playerXg)}
          {playerMetrics(t("playerXa"), playerXa)}
        </div>
      </section>
      <section className="detail-section" aria-labelledby="match-availability">
        <h2 id="match-availability">{t("availability")}</h2>
        <div className="match-grid">
          {absences(t("injuries"), injuries)}
          {absences(t("suspensions"), suspensions)}
        </div>
      </section>
    </>
  );
}
