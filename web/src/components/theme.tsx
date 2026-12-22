"use client";

import { Moon, Sun } from "lucide-react";
import { ThemeProvider, useTheme } from "next-themes";
import { useSyncExternalStore, type ReactNode } from "react";
import { Button } from "@/components/ui/button";

const subscribe = () => () => {};
const getClientSnapshot = () => true;
const getServerSnapshot = () => false;

export function TouchlineTheme({ children }: { children: ReactNode }) {
  return (
    <ThemeProvider
      attribute="class"
      defaultTheme="dark"
      enableSystem={false}
      disableTransitionOnChange
    >
      {children}
    </ThemeProvider>
  );
}

export function ThemeToggle({ label }: { label: string }) {
  const { resolvedTheme, setTheme } = useTheme();
  const interactive = useSyncExternalStore(
    subscribe,
    getClientSnapshot,
    getServerSnapshot,
  );

  return (
    <Button
      aria-label={label}
      disabled={!interactive}
      onClick={() => setTheme(resolvedTheme === "light" ? "dark" : "light")}
      className="group"
    >
      <Sun
        aria-hidden="true"
        className="hidden size-[18px] text-amber-300 transition-transform duration-300 group-hover:rotate-45 dark:block"
      />
      <Moon
        aria-hidden="true"
        className="size-[18px] text-indigo-700 transition-transform duration-300 group-hover:-rotate-12 dark:hidden"
      />
    </Button>
  );
}
