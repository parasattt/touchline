"use client";

import { AlertTriangle, RotateCcw } from "lucide-react";
import { useParams } from "next/navigation";

const errorCopy = {
  en: {
    title: "Unable to load predictions",
    description:
      "Something went wrong while loading upcoming match predictions.",
    retry: "Try again",
  },
  kk: {
    title: "Болжамдарды жүктеу мүмкін болмады",
    description: "Алдағы матч болжамдарын көрсету кезінде қате орын алды.",
    retry: "Қайта көру",
  },
  ru: {
    title: "Не удалось загрузить прогнозы",
    description:
      "Произошла ошибка при загрузке прогнозов на предстоящие матчи.",
    retry: "Повторить",
  },
} as const;

export default function PredictionsError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const params = useParams<{ locale?: string }>();
  const locale =
    params?.locale === "kk" || params?.locale === "ru" ? params.locale : "en";
  const copy = errorCopy[locale];

  return (
    <section
      role="alert"
      className="editorial-page flex items-center justify-center"
    >
      <div className="ds-card max-w-md space-y-4 p-6 text-center">
        <div className="mx-auto inline-flex size-12 items-center justify-center rounded-2xl border border-border bg-muted text-primary">
          <AlertTriangle size={22} aria-hidden="true" />
        </div>
        <h1 className="font-display text-2xl font-bold">{copy.title}</h1>
        <p className="text-sm text-muted-foreground">{copy.description}</p>
        <button
          type="button"
          onClick={reset}
          className="inline-flex min-h-11 items-center gap-2 rounded-full bg-primary px-5 text-sm font-semibold text-primary-foreground"
        >
          <RotateCcw size={15} aria-hidden="true" />
          <span>{copy.retry}</span>
        </button>
      </div>
    </section>
  );
}
