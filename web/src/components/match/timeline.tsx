import { getTranslations } from "next-intl/server";
import type { Match } from "@/lib/data/types";

type Event = NonNullable<Match["events"]["values"]>[number];
type Marker = {
  minute: number;
  added_time: number | null;
  kind: string;
  label: string;
  team: string;
};

export async function MatchTimeline({
  match,
  locale,
  showUnvalidatedScorers,
}: {
  match: Match;
  locale: string;
  showUnvalidatedScorers: boolean;
}) {
  const [t, f, model] = await Promise.all([
    getTranslations({ locale, namespace: "Match" }),
    getTranslations({ locale, namespace: "Fixture" }),
    getTranslations({ locale, namespace: "Model" }),
  ]);
  const format = new Intl.NumberFormat(locale);
  const missing = f("unavailable");

  function describe(event: Event) {
    switch (event.type) {
      case "goal":
        return t(
          event.goal_type === "penalty" || event.goal_type === "own_goal"
            ? event.goal_type
            : "goal",
          { player: event.player?.name ?? missing },
        );
      case "card":
        return t(event.card === "unknown" ? "card" : event.card, {
          player: event.player?.name ?? missing,
        });
      case "substitution":
        return t("substitution", {
          on: event.player_in?.name ?? missing,
          off: event.player_out?.name ?? missing,
        });
    }
  }

  function timeline(
    title: string,
    markers: Marker[] | null,
    coverage?: string,
  ) {
    const sorted = markers?.toSorted(
      (a, b) =>
        a.minute - b.minute || (a.added_time ?? 0) - (b.added_time ?? 0),
    );
    return (
      <div className="score-panel">
        <h3 className="font-semibold">{title}</h3>
        {coverage && (
          <p className="text-sm text-muted-foreground">{coverage}</p>
        )}
        {sorted?.length ? (
          <>
            <div className="match-axis" aria-hidden="true">
              <div className="match-axis-track">
                {sorted.map((marker, index) => (
                  <i
                    key={index}
                    data-kind={marker.kind}
                    style={{ left: `${(marker.minute / 90) * 100}%` }}
                  />
                ))}
              </div>
              <div className="flex justify-between text-xs text-muted-foreground">
                <span>{format.format(0)}′</span>
                <span>{format.format(45)}′</span>
                <span>{format.format(90)}+′</span>
              </div>
            </div>
            <ol className="match-events">
              {sorted.map((marker, index) => (
                <li key={index}>
                  <span className="text-primary">
                    {format.format(marker.minute)}
                    {marker.added_time
                      ? `+${format.format(marker.added_time)}`
                      : ""}
                    ′
                  </span>
                  <span>
                    {marker.label}
                    <small>{marker.team}</small>
                  </span>
                </li>
              ))}
            </ol>
          </>
        ) : (
          <p className="empty-detail">{sorted ? t("noEvents") : missing}</p>
        )}
      </div>
    );
  }

  const recorded =
    match.events.values?.map((event) => ({
      ...event,
      kind: event.type,
      label: describe(event),
      team: match[event.team].short_name,
    })) ?? null;
  const forecast =
    match.prediction?.predicted_scorers?.map((goal) => ({
      ...goal,
      kind: "goal",
      label: t("predictedGoal", { player: goal.player.name }),
      team: match[goal.team].short_name,
    })) ?? null;

  return (
    <section className="detail-section" aria-labelledby="match-timeline">
      <h2 id="match-timeline">{t("timeline")}</h2>
      <div className="match-grid">
        {timeline(
          t("recordedEvents"),
          recorded,
          match.events.availability === "partial" ? t("partial") : undefined,
        )}
        {timeline(
          t("predictedGoals"),
          forecast,
          showUnvalidatedScorers ? model("illustrative") : undefined,
        )}
      </div>
    </section>
  );
}
