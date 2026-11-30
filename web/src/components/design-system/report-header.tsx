import type { ReactNode } from "react";

export function ReportHeader({
  title,
  description,
  icon,
  children,
}: {
  title: string;
  description: string;
  icon: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="report-header ds-card">
      <span className="report-header-icon" aria-hidden="true">
        {icon}
      </span>
      <div className="relative min-w-0 space-y-3">
        <h1>{title}</h1>
        <p className="max-w-[60ch] leading-relaxed text-muted-foreground">
          {description}
        </p>
        {children}
      </div>
    </header>
  );
}
