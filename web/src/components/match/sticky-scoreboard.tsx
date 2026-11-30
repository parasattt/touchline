"use client";

import { AnimatePresence, m } from "framer-motion";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import { ClubBadge } from "@/components/club-badge";
import { motionTokens } from "@/components/design-system";
import { Link } from "@/i18n/navigation";
import type { ClubRef } from "@/lib/data/types";

type NavLinkTarget = {
  href: string | { pathname: string; query: Record<string, string | number> };
  ariaLabel: string;
};

export function StickyScoreboard({
  sentinelId,
  home,
  away,
  scoreText,
  scoreLabel,
  regionLabel,
  prev,
  next,
}: {
  sentinelId: string;
  home: ClubRef;
  away: ClubRef;
  scoreText: string;
  scoreLabel: string;
  regionLabel: string;
  prev: NavLinkTarget | null;
  next: NavLinkTarget | null;
}) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const sentinel = document.getElementById(sentinelId);
    if (!sentinel || typeof IntersectionObserver === "undefined") return;

    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries[0];
        if (!entry) return;
        setVisible(!entry.isIntersecting && entry.boundingClientRect.top < 80);
      },
      { rootMargin: "-72px 0px 0px 0px", threshold: 0 },
    );

    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [sentinelId]);

  return (
    <AnimatePresence>
      {visible && (
        <m.div
          role="region"
          aria-label={regionLabel}
          initial={{ opacity: 0, y: -12 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -10 }}
          transition={{
            duration: motionTokens.fast,
            ease: motionTokens.easeOut,
          }}
          className="sticky-scoreboard"
        >
          <div className="site-width flex items-center justify-between gap-2 py-2">
            {prev ? (
              <Link
                href={prev.href}
                aria-label={prev.ariaLabel}
                className="inline-flex size-9 shrink-0 items-center justify-center rounded-full border border-border bg-card/85 text-muted-foreground transition-colors hover:border-primary hover:text-primary"
              >
                <ChevronLeft size={16} aria-hidden="true" />
              </Link>
            ) : (
              <span className="size-9 shrink-0" aria-hidden="true" />
            )}

            <div className="flex min-w-0 items-center justify-center gap-2.5 sm:gap-4">
              <div className="flex min-w-0 items-center gap-2">
                <ClubBadge
                  club={home}
                  decorative
                  className="size-7 rounded-lg text-[10px]"
                />
                <span className="truncate text-xs font-semibold text-foreground sm:text-sm">
                  {home.short_name}
                </span>
              </div>

              <div className="flex shrink-0 flex-col items-center rounded-xl border border-border bg-surface/90 px-2.5 py-1 text-center">
                <span className="font-display text-sm leading-none font-bold text-primary sm:text-base">
                  {scoreText}
                </span>
                <span className="mt-0.5 text-[10px] leading-none text-muted-foreground">
                  {scoreLabel}
                </span>
              </div>

              <div className="flex min-w-0 items-center gap-2">
                <span className="truncate text-xs font-semibold text-foreground sm:text-sm">
                  {away.short_name}
                </span>
                <ClubBadge
                  club={away}
                  decorative
                  className="size-7 rounded-lg text-[10px]"
                />
              </div>
            </div>

            {next ? (
              <Link
                href={next.href}
                aria-label={next.ariaLabel}
                className="inline-flex size-9 shrink-0 items-center justify-center rounded-full border border-border bg-card/85 text-muted-foreground transition-colors hover:border-primary hover:text-primary"
              >
                <ChevronRight size={16} aria-hidden="true" />
              </Link>
            ) : (
              <span className="size-9 shrink-0" aria-hidden="true" />
            )}
          </div>
        </m.div>
      )}
    </AnimatePresence>
  );
}
