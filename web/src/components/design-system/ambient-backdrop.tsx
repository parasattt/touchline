"use client";

import { useEffect, useState } from "react";

export function AmbientBackdrop() {
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    function sync() {
      const hidden = document.visibilityState === "hidden";
      const scrolledPast = window.scrollY > window.innerHeight * 0.9;
      setPaused(hidden || scrolledPast);
    }

    sync();
    document.addEventListener("visibilitychange", sync);
    window.addEventListener("scroll", sync, { passive: true });
    return () => {
      document.removeEventListener("visibilitychange", sync);
      window.removeEventListener("scroll", sync);
    };
  }, []);

  return (
    <div
      aria-hidden="true"
      className="ambient-backdrop"
      data-paused={paused ? "true" : undefined}
    >
      <div className="ambient-beams" />
      <div className="ambient-grain" />
    </div>
  );
}
