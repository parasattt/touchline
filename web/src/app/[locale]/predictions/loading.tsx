export default function PredictionsLoading() {
  return (
    <div
      className="editorial-page space-y-6"
      aria-busy="true"
      aria-live="polite"
    >
      <div className="h-36 rounded-3xl border border-border bg-card/70 p-6">
        <div className="h-3 w-28 animate-pulse rounded bg-muted" />
        <div className="mt-3 h-9 w-64 animate-pulse rounded bg-muted" />
        <div className="mt-3 h-4 w-96 max-w-full animate-pulse rounded bg-muted" />
      </div>

      <div className="h-32 rounded-2xl border border-border bg-card/70 p-5">
        <div className="flex flex-wrap gap-2">
          {Array.from({ length: 6 }).map((_, index) => (
            <div
              key={index}
              className="h-10 w-24 animate-pulse rounded-full bg-muted"
            />
          ))}
        </div>
        <div className="mt-4 h-11 w-full animate-pulse rounded-xl bg-muted" />
      </div>

      <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
        {Array.from({ length: 6 }).map((_, index) => (
          <div
            key={index}
            className="h-56 rounded-2xl border border-border bg-card/70 p-4"
          >
            <div className="flex justify-between">
              <div className="h-5 w-24 animate-pulse rounded-full bg-muted" />
              <div className="h-5 w-14 animate-pulse rounded bg-muted" />
            </div>
            <div className="mt-4 space-y-3">
              <div className="h-8 w-3/4 animate-pulse rounded-lg bg-muted" />
              <div className="h-8 w-3/4 animate-pulse rounded-lg bg-muted" />
            </div>
            <div className="mt-5 h-2.5 w-full animate-pulse rounded-full bg-muted" />
            <div className="mt-4 h-6 w-28 animate-pulse rounded-full bg-muted" />
          </div>
        ))}
      </div>
    </div>
  );
}
