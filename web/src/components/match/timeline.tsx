import { AlertCircle } from "lucide-react";
import { getTranslations } from "next-intl/server";
import { Card, Pill } from "@/components/design-system";
import type { Match } from "@/lib/data/types";
import {
  AnimatedTimelineTrack,
  type TimelineMarker,
} from "./timeline-animated";

type Event = NonNullable<Match["events"]["values"]>[number];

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

  function formatMinute(minute: number, added: number | null) {
    return `${format.format(minute)}${added ? `+${format.format(added)}` : ""}′`;
  }

  function timelineCard(
    title: string,
    markers: TimelineMarker[] | null,
    badge?: { text: string; tone: "low" | "neutral" },
  ) {
    const sorted = markers?.toSorted(
      (a, b) =>
        a.minute - b.minute || (a.added_time ?? 0) - (b.added_time ?? 0),
    );
    return (
      <Card className="p-4 sm:p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-display text-base font-bold text-foreground">
            {title}
          </h3>
          {badge && (
            <Pill
              tone={badge.tone}
              wrap
              icon={
                badge.tone === "low" ? <AlertCircle size={12} /> : undefined
              }
            >
              {badge.text}
            </Pill>
          )}
        </div>
        {sorted?.length ? (
          <AnimatedTimelineTrack
            markers={sorted}
            zeroLabel={`${format.format(0)}′`}
            halfLabel={`${format.format(45)}′`}
            fullLabel={`${format.format(90)}+′`}
          />
        ) : (
          <p className="empty-detail">{sorted ? t("noEvents") : missing}</p>
        )}
      </Card>
    );
  }

  const recorded: TimelineMarker[] | null =
    match.events.values?.map((event) => ({
      minute: event.minute,
      added_time: event.added_time,
      kind: event.type,
      label: describe(event),
      team: match[event.team].short_name,
      minuteText: formatMinute(event.minute, event.added_time),
    })) ?? null;

  const forecast: TimelineMarker[] | null =
    match.prediction?.predicted_scorers?.map((goal) => ({
      minute: goal.minute,
      added_time: goal.added_time,
      kind: "goal",
      label: t("predictedGoal", { player: goal.player.name }),
      team: match[goal.team].short_name,
      minuteText: formatMinute(goal.minute, goal.added_time),
    })) ?? null;

  return (
    <section className="detail-section" aria-labelledby="match-timeline">
      <h2 id="match-timeline">{t("timeline")}</h2>
      <div className="match-grid">
        {timelineCard(
          t("recordedEvents"),
          recorded,
          match.events.availability === "partial"
            ? { text: t("partial"), tone: "neutral" }
            : undefined,
        )}
        {timelineCard(
          t("predictedGoals"),
          forecast,
          showUnvalidatedScorers
            ? { text: model("illustrative"), tone: "low" }
            : undefined,
        )}
      </div>
    </section>
  );
}
