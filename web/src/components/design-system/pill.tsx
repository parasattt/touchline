import { SignalHigh, SignalLow, SignalMedium } from "lucide-react";
import type { CSSProperties, ReactNode } from "react";
import type { ConfidenceTier, LeagueCode } from "@/lib/data/types";
import { leagueStyleVars } from "@/lib/league-theme";
import { cn } from "@/lib/utils";

export type PillTone =
  "neutral" | "primary" | "high" | "medium" | "low" | "template" | "league";

const toneClasses: Record<PillTone, string> = {
  neutral: "ds-pill-neutral",
  primary: "ds-pill-primary",
  high: "ds-pill-high",
  medium: "ds-pill-medium",
  low: "ds-pill-low",
  template: "ds-pill-template",
  league: "ds-pill-league",
};

export function Pill({
  children,
  tone = "neutral",
  icon,
  league,
  wrap = false,
  className,
}: {
  children: ReactNode;
  tone?: PillTone;
  icon?: ReactNode;
  league?: LeagueCode;
  wrap?: boolean;
  className?: string;
}) {
  const style = league ? (leagueStyleVars(league) as CSSProperties) : undefined;
  return (
    <span
      className={cn(
        "ds-pill",
        toneClasses[tone],
        league && "league-themed",
        className,
      )}
      style={style}
    >
      {icon && (
        <span className="inline-flex shrink-0 items-center" aria-hidden="true">
          {icon}
        </span>
      )}
      <span className={wrap ? "min-w-0 wrap-anywhere" : "truncate"}>
        {children}
      </span>
    </span>
  );
}

export function ConfidencePill({
  tier,
  label,
  className,
}: {
  tier: ConfidenceTier | null;
  label: string;
  className?: string;
}) {
  const icon =
    tier === "high" ? (
      <SignalHigh size={13} />
    ) : tier === "low" ? (
      <SignalLow size={13} />
    ) : (
      <SignalMedium size={13} />
    );

  const tone: PillTone = tier ?? "neutral";
  return (
    <Pill tone={tone} icon={icon} className={className}>
      {label}
    </Pill>
  );
}
