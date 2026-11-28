import { getTranslations } from "next-intl/server";
import { clubMonogram } from "@/lib/club-brand";
import type { ClubRef, Match } from "@/lib/data/types";

type Lineup = NonNullable<NonNullable<Match["prediction"]>["lineups"]["home"]>;
type Player = Lineup["players"][number];

function getPitchMarkers(players: Player[]) {
  const lines = new Map<number, Player[]>();
  for (const player of players) {
    if (player.line === null || player.slot === null) continue;
    const line = lines.get(player.line) ?? [];
    line.push(player);
    lines.set(player.line, line);
  }
  return [...lines.entries()]
    .sort(([a], [b]) => a - b)
    .flatMap(([, line], index) =>
      line
        .sort((a, b) => (a.slot ?? 0) - (b.slot ?? 0))
        .map((player, slot) => ({
          player: player.player,
          x: (360 * (slot + 1)) / (line.length + 1),
          y: 190 - (155 * index) / Math.max(1, lines.size - 1),
        })),
    );
}

export async function MatchLineups({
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
  const prediction = match.prediction;
  const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });

  function teamLineup(club: ClubRef, lineup: Lineup | null | undefined) {
    const markers = lineup ? getPitchMarkers(lineup.players) : [];
    return (
      <div className="score-panel">
        <h3 className="mb-3 flex items-baseline justify-between gap-2 font-semibold">
          {club.name}
          <span className="text-sm text-muted-foreground">
            {lineup?.formation ?? ""}
          </span>
        </h3>
        {lineup?.players.length ? (
          <>
            {markers.length > 0 && (
              <svg
                viewBox="0 0 360 224"
                role="img"
                aria-label={t("pitch", { club: club.name })}
                className="match-pitch"
              >
                <path d="M10 10h340v204H10z M105 214v-58h150v58 M145 214v-25h70v25 M150 10a30 30 0 0 0 60 0" />
                {markers.map(({ player, x, y }) => (
                  <g key={player.id} transform={`translate(${x} ${y})`}>
                    <title>{player.name}</title>
                    <circle r="14" />
                    <text textAnchor="middle" dominantBaseline="central">
                      {clubMonogram(player.name)}
                    </text>
                  </g>
                ))}
              </svg>
            )}
            <ul className="match-players">
              {lineup.players.map(
                ({ player, position, form_rating: rating }) => (
                  <li key={player.id}>
                    <span>
                      {player.name} {position && <small>{t(position)}</small>}
                    </span>
                    <span className="match-stat">
                      {rating === null
                        ? f("unavailable")
                        : t("rating", { rating: format.format(rating) })}
                    </span>
                  </li>
                ),
              )}
            </ul>
          </>
        ) : (
          <p className="empty-detail">{f("unavailable")}</p>
        )}
      </div>
    );
  }

  return (
    <section className="detail-section" aria-labelledby="match-lineups">
      <h2 id="match-lineups">{t("lineups")}</h2>
      {prediction?.lineup_status && (
        <p className="match-chip">{t(prediction.lineup_status)}</p>
      )}
      <div className="match-grid">
        {teamLineup(match.home, prediction?.lineups.home)}
        {teamLineup(match.away, prediction?.lineups.away)}
      </div>
    </section>
  );
}
