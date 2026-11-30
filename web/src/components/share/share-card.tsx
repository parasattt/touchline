import "server-only";

import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { ImageResponse } from "next/og";
import type { ReactElement, ReactNode } from "react";
import { clubAccent, clubMonogram, clubSurfaces } from "@/lib/club-brand";
import type { ClubRef } from "@/lib/data/types";

export const shareSize = { width: 1200, height: 630 };

async function shareFonts() {
  const subsets = ["latin", "latin-ext", "cyrillic", "cyrillic-ext"];
  return Promise.all(
    subsets.map(async (subset) => ({
      name: "Inter",
      data: await readFile(
        join(
          process.cwd(),
          `node_modules/@fontsource/inter/files/inter-${subset}-600-normal.woff`,
        ),
      ),
      weight: 600 as const,
    })),
  );
}

export async function shareImage(children: ReactElement) {
  return new ImageResponse(children, {
    ...shareSize,
    fonts: await shareFonts(),
    // Predictions and standings can change at this URL after a data refresh.
    headers: { "Cache-Control": "public, max-age=300, s-maxage=300" },
  });
}

export function ShareCard({
  league,
  context,
  badge,
  children,
}: {
  league: string;
  context?: string;
  badge?: string;
  children: ReactNode;
}) {
  return (
    <div
      style={{
        position: "relative",
        display: "flex",
        flexDirection: "column",
        width: "100%",
        height: "100%",
        padding: "42px 64px",
        background: "linear-gradient(145deg, #10233B, #080C14 66%)",
        color: "#F5F8FC",
        fontFamily: "Inter",
        fontWeight: 600,
      }}
    >
      <div
        style={{
          position: "absolute",
          top: 20,
          bottom: 20,
          left: 20,
          right: 20,
          border: "1px solid #26384D",
          borderRadius: 32,
        }}
      />
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
        }}
      >
        <span style={{ color: "#55EABB", fontSize: 28 }}>Touchline</span>
        <span style={{ color: "#CEDAF0", fontSize: 24 }}>{league}</span>
      </div>
      <div
        style={{
          flex: 1,
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
        }}
      >
        {children}
      </div>
      {context && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            minHeight: 48,
          }}
        >
          <span style={{ color: "#CEDAF0", fontSize: 23 }}>{context}</span>
          {badge && (
            <div
              style={{
                display: "flex",
                padding: "12px 20px",
                borderRadius: 28,
                color: "#55EABB",
                background: "#12332F",
                fontSize: 21,
              }}
            >
              {badge}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function ShareBadge({ club }: { club: ClubRef }) {
  const background = clubSurfaces.dark;
  const accent = clubAccent(club.primary_color, background);
  return (
    <div
      style={{
        display: "flex",
        flexShrink: 0,
        justifyContent: "center",
        alignItems: "center",
        width: 112,
        height: 112,
        borderRadius: 28,
        border: `3px solid ${accent}`,
        color: accent,
        background,
        fontSize: 40,
      }}
    >
      {clubMonogram(club.short_name) || clubMonogram(club.name)}
    </div>
  );
}
