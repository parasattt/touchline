import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

export function Button({
  className,
  type = "button",
  ...props
}: ComponentProps<"button">) {
  return (
    <button
      type={type}
      className={cn(
        "btn-3d-icon inline-flex size-11 shrink-0 items-center justify-center rounded-full text-foreground",
        "focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-primary",
        "disabled:pointer-events-none disabled:opacity-50 motion-reduce:transition-none",
        className,
      )}
      {...props}
    />
  );
}
