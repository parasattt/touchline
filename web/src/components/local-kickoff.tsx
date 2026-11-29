import { formatLocalizedDay } from "@/lib/date-groups";
import { LocalKickoffTime } from "./local-kickoff-time";

export function LocalKickoff({
  value,
  locale,
}: {
  value: string;
  locale: string;
}) {
  const date = new Date(value);
  const utc =
    locale === "kk"
      ? `${formatLocalizedDay(date, "kk", "UTC", false)}, ${new Intl.DateTimeFormat(
          "ru-RU",
          { hour: "2-digit", minute: "2-digit", timeZone: "UTC" },
        ).format(date)}`
      : new Intl.DateTimeFormat(locale, {
          dateStyle: "medium",
          timeStyle: "short",
          timeZone: "UTC",
        }).format(date);

  return <LocalKickoffTime value={value} locale={locale} utc={`${utc} UTC`} />;
}
