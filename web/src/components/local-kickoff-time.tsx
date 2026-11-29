"use client";

import { useId, useSyncExternalStore } from "react";
import { formatLocalizedDay } from "@/lib/date-groups";

const subscribe = () => () => {};
const getLocalZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;
const getServerZone = () => "UTC";

export function LocalKickoffTime({
  value,
  locale,
  utc,
}: {
  value: string;
  locale: string;
  utc: string;
}) {
  const tooltipId = useId();
  const timeZone = useSyncExternalStore(subscribe, getLocalZone, getServerZone);
  // Use the same formatted UTC string on the server and during hydration.
  const date = new Date(value);
  const local =
    timeZone === "UTC"
      ? utc
      : locale === "kk"
        ? `${formatLocalizedDay(date, "kk", timeZone, false)}, ${new Intl.DateTimeFormat(
            "ru-RU",
            { hour: "2-digit", minute: "2-digit", timeZone },
          ).format(date)}`
        : new Intl.DateTimeFormat(locale, {
            dateStyle: "medium",
            timeStyle: "short",
            timeZone,
          }).format(date);

  return (
    <span className="kickoff">
      <time dateTime={value} tabIndex={0} aria-describedby={tooltipId}>
        {local}
      </time>
      <span id={tooltipId} role="tooltip" className="kickoff-tooltip">
        {utc}
      </span>
    </span>
  );
}
