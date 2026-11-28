import { LocalKickoffTime } from "./local-kickoff-time";

export function LocalKickoff({
  value,
  locale,
}: {
  value: string;
  locale: string;
}) {
  const utc = new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  }).format(new Date(value));

  return <LocalKickoffTime value={value} locale={locale} utc={`${utc} UTC`} />;
}
