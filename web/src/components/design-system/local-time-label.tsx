"use client";

import { Clock } from "lucide-react";
import { useSyncExternalStore } from "react";
import { formatLocalizedDay } from "@/lib/date-groups";

const subscribe = () => () => {};
const getLocalZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;
const getServerZone = () => "UTC";

const timeFormatCache = new Map<string, Intl.DateTimeFormat>();

function getTimeFormatter(locale: string, timeZone: string) {
  const timeLocale = locale === "kk" ? "ru-RU" : locale;
  const key = `${timeLocale}|${timeZone}`;
  let formatter = timeFormatCache.get(key);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat(timeLocale, {
      hour: "2-digit",
      minute: "2-digit",
      timeZone,
    });
    timeFormatCache.set(key, formatter);
  }
  return formatter;
}

export function LocalTimeLabel({
  value,
  locale,
  mode = "time",
}: {
  value: string;
  locale: string;
  mode?: "time" | "datetime";
}) {
  const timeZone = useSyncExternalStore(subscribe, getLocalZone, getServerZone);
  const date = new Date(value);

  const formattedTime = getTimeFormatter(locale, timeZone).format(date);
  const formatted =
    mode === "time"
      ? formattedTime
      : `${formatLocalizedDay(date, locale, timeZone, false)}, ${formattedTime}`;

  const label = timeZone === "UTC" ? `${formatted} UTC` : formatted;

  return (
    <span className="inline-flex items-center gap-1 text-xs font-medium text-muted-foreground">
      <Clock size={12} aria-hidden="true" className="shrink-0" />
      <time dateTime={value}>{label}</time>
    </span>
  );
}
