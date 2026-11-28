import { getTranslations } from "next-intl/server";

export default async function LeagueLoading() {
  const t = await getTranslations("History");
  return (
    <div className="editorial-page" role="status">
      <span className="sr-only">{t("loading")}</span>
      <div
        aria-hidden="true"
        className="grid gap-4 animate-pulse motion-reduce:animate-none"
      >
        <div className="h-12 w-3/5 rounded-lg bg-muted" />
        <div className="h-16 rounded-lg bg-muted" />
        {[1, 2, 3].map((row) => (
          <div key={row} className="h-20 rounded-lg bg-card" />
        ))}
      </div>
    </div>
  );
}
