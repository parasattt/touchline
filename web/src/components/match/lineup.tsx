import { Users } from "lucide-react";
import { getTranslations } from "next-intl/server";
import { ClubBadge } from "@/components/club-badge";
import { Card, Pill } from "@/components/design-system";
import { clubAccent, clubMonogram, clubSurfaces } from "@/lib/club-brand";
import type { ClubRef, Match } from "@/lib/data/types";
import { PitchSvg, type PitchMarker } from "./pitch-svg";

type Lineup = NonNullable<NonNullable<Match["prediction"]>["lineups"]["home"]>;
type Player = Lineup["players"][number];

function getPitchMarkers(players: Player[]): PitchMarker[] {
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
          id: player.player.id,
          name: player.player.name,
          monogram: clubMonogram(player.player.name),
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
    const accentDark = clubAccent(club.primary_color, clubSurfaces.dark);
    const accentLight = clubAccent(club.primary_color, clubSurfaces.light);

    return (
      <Card className="p-4 sm:p-5">
        <h3 className="mb-3.5 flex items-center justify-between gap-2 font-display text-base font-bold text-foreground">
          <span className="flex min-w-0 items-center gap-2.5">
            <ClubBadge
              club={club}
              decorative
              className="size-8 rounded-lg text-[10px]"
            />
            <span className="truncate">{club.name}</span>
          </span>
          {lineup?.formation && (
            <Pill tone="neutral" className="shrink-0 font-mono text-[11px]">
              {lineup.formation}
            </Pill>
          )}
        </h3>
        {lineup?.players.length ? (
          <>
            {markers.length > 0 && (
              <PitchSvg
                markers={markers}
                ariaLabel={t("pitch", { club: club.name })}
                accentDark={accentDark}
                accentLight={accentLight}
              />
            )}
            <ul className="match-players">
              {lineup.players.map(
                ({ player, position, form_rating: rating }) => (
                  <li key={player.id}>
                    <span className="flex min-w-0 items-center gap-2">
                      {position && (
                        <small className="inline-flex min-w-8 justify-center rounded bg-muted px-1 py-0.5 font-mono text-[10px] font-bold text-muted-foreground">
                          {t(position)}
                        </small>
                      )}
                      <span className="truncate font-medium text-foreground">
                        {player.name}
                      </span>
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
      </Card>
    );
  }

  return (
    <section className="detail-section" aria-labelledby="match-lineups">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h2 id="match-lineups" className="!mb-0">
          {t("lineups")}
        </h2>
        {prediction?.lineup_status && (
          <Pill tone="neutral" icon={<Users size={12} />}>
            {t(prediction.lineup_status)}
          </Pill>
        )}
      </div>
      <div className="match-grid">
        {teamLineup(match.home, prediction?.lineups.home)}
        {teamLineup(match.away, prediction?.lineups.away)}
      </div>
    </section>
  );
}
