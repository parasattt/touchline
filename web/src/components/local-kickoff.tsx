"use client";

import { useId, useSyncExternalStore } from "react";

const subscribe = () => () => {};
const getLocalZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;
const getServerZone = () => "UTC";

export function LocalKickoff({
  value,
  locale,
}: {
  value: string;
  locale: string;
}) {
  const tooltipId = useId();
  const timeZone = useSyncExternalStore(subscribe, getLocalZone, getServerZone);
  const date = new Date(value);
  const local = new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone,
  }).format(date);
  const utc = new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  }).format(date);

  return (
    <span className="kickoff">
      <time dateTime={value} tabIndex={0} aria-describedby={tooltipId}>
        {local}
        {timeZone === "UTC" ? " UTC" : ""}
      </time>
      <span id={tooltipId} role="tooltip" className="kickoff-tooltip">
        {utc} UTC
      </span>
    </span>
  );
}
