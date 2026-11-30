import { getTranslations } from "next-intl/server";
import { AnimatedBarSegment, Card, Pill } from "@/components/design-system";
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
      <Card className="p-4 sm:p-5">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-display text-base font-bold text-foreground">
            {title}
          </h3>
          {partial && <Pill tone="neutral">{t("partial")}</Pill>}
        </div>
        {values ? (
          <dl className="match-metric">
            {(["home", "away"] as const).map((side) => (
              <div key={side}>
                <dt className="flex items-baseline justify-between gap-2">
                  <span>{match[side].short_name}</span>
                  <strong className="font-display text-sm text-foreground">
                    {format.format(values[side])}
                  </strong>
                </dt>
                <dd>
                  <div aria-hidden="true" className="match-metric-track">
                    <AnimatedBarSegment
                      share={(100 * values[side]) / scale}
                      className={
                        side === "home"
                          ? "block h-full rounded-full bg-[var(--prob-home)]"
                          : "block h-full rounded-full bg-[var(--prob-away)]"
                      }
                    />
                  </div>
                </dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="empty-detail">{f("unavailable")}</p>
        )}
      </Card>
    );
  }

  function playerMetrics(title: string, coverage: typeof playerXg) {
    return (
      <Card className="p-4 sm:p-5">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-display text-base font-bold text-foreground">
            {title}
          </h3>
          {coverage.availability === "partial" && (
            <Pill tone="neutral">{t("partial")}</Pill>
          )}
        </div>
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
      </Card>
    );
  }

  function absences(title: string, coverage: typeof injuries) {
    return (
      <Card className="p-4 sm:p-5">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-display text-base font-bold text-foreground">
            {title}
          </h3>
          {coverage.availability === "estimated" && (
            <Pill tone="low">{t("estimated")}</Pill>
          )}
          {coverage.availability === "partial" && (
            <Pill tone="neutral">{t("partial")}</Pill>
          )}
        </div>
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
      </Card>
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
