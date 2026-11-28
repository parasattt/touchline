"use client";

import { useId, useSyncExternalStore } from "react";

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
  const local =
    timeZone === "UTC"
      ? utc
      : new Intl.DateTimeFormat(locale, {
          dateStyle: "medium",
          timeStyle: "short",
          timeZone,
        }).format(new Date(value));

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
