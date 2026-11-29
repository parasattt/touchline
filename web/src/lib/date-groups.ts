import type { UpcomingPredictionItem } from "./predictions-core";

export type DateGroup = {
  key: string;
  label: string;
  sublabel: string | null;
  items: UpcomingPredictionItem[];
};

const kkWeekdays: Record<string, string> = {
  Mon: "дс",
  Tue: "сс",
  Wed: "ср",
  Thu: "бс",
  Fri: "жм",
  Sat: "сб",
  Sun: "жс",
};

const kkMonths: Record<string, string> = {
  Jan: "қаң.",
  Feb: "ақп.",
  Mar: "нау.",
  Apr: "сәу.",
  May: "мам.",
  Jun: "мау.",
  Jul: "шіл.",
  Aug: "там.",
  Sep: "қыр.",
  Oct: "қаз.",
  Nov: "қар.",
  Dec: "жел.",
};

function dayKeyInTimeZone(date: Date, timeZone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(date);
  const year = parts.find((part) => part.type === "year")?.value ?? "0000";
  const month = parts.find((part) => part.type === "month")?.value ?? "01";
  const day = parts.find((part) => part.type === "day")?.value ?? "01";
  return `${year}-${month}-${day}`;
}

export function formatLocalizedDay(
  date: Date,
  locale: string,
  timeZone: string,
  includeWeekday: boolean,
): string {
  if (locale === "kk") {
    // Chromium builds often lack Kazakh ICU month/weekday tables and fall back to "M12".
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone,
      weekday: "short",
      month: "short",
      day: "numeric",
    }).formatToParts(date);
    const weekdayEn = parts.find((p) => p.type === "weekday")?.value ?? "";
    const monthEn = parts.find((p) => p.type === "month")?.value ?? "";
    const dayNum = parts.find((p) => p.type === "day")?.value ?? "";
    const monthKk = kkMonths[monthEn] ?? monthEn;
    if (!includeWeekday) return `${dayNum} ${monthKk}`;
    const weekdayKk = kkWeekdays[weekdayEn] ?? weekdayEn;
    return `${weekdayKk}, ${dayNum} ${monthKk}`;
  }

  return new Intl.DateTimeFormat(
    locale,
    includeWeekday
      ? { timeZone, weekday: "short", month: "short", day: "numeric" }
      : { timeZone, month: "short", day: "numeric" },
  ).format(date);
}

export function groupFixturesByLocalDate(
  items: UpcomingPredictionItem[],
  {
    locale,
    timeZone,
    now,
    todayLabel,
    tomorrowLabel,
    tbdLabel,
  }: {
    locale: string;
    timeZone: string;
    now: Date;
    todayLabel: string;
    tomorrowLabel: string;
    tbdLabel: string;
  },
): DateGroup[] {
  const todayKey = dayKeyInTimeZone(now, timeZone);
  const tomorrowDate = new Date(now.getTime() + 24 * 60 * 60 * 1_000);
  const tomorrowKey = dayKeyInTimeZone(tomorrowDate, timeZone);

  const groups = new Map<string, DateGroup>();

  for (const item of items) {
    if (!item.kickoff_utc) {
      const existing = groups.get("tbd");
      if (existing) {
        existing.items.push(item);
      } else {
        groups.set("tbd", {
          key: "tbd",
          label: tbdLabel,
          sublabel: null,
          items: [item],
        });
      }
      continue;
    }

    const kickoffDate = new Date(item.kickoff_utc);
    const key = dayKeyInTimeZone(kickoffDate, timeZone);
    const existing = groups.get(key);
    if (existing) {
      existing.items.push(item);
      continue;
    }

    let label: string;
    let sublabel: string | null = null;
    if (key === todayKey) {
      label = todayLabel;
      sublabel = formatLocalizedDay(kickoffDate, locale, timeZone, false);
    } else if (key === tomorrowKey) {
      label = tomorrowLabel;
      sublabel = formatLocalizedDay(kickoffDate, locale, timeZone, false);
    } else {
      label = formatLocalizedDay(kickoffDate, locale, timeZone, true);
    }

    groups.set(key, {
      key,
      label,
      sublabel,
      items: [item],
    });
  }

  return [...groups.values()];
}
