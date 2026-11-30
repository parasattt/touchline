"use client";

import { m } from "framer-motion";
import type { CSSProperties } from "react";
import { motionTokens } from "@/components/design-system";

export type PitchMarker = {
  id: string;
  name: string;
  monogram: string;
  x: number;
  y: number;
};

export function PitchSvg({
  markers,
  ariaLabel,
  accentDark,
  accentLight,
}: {
  markers: PitchMarker[];
  ariaLabel: string;
  accentDark: string;
  accentLight: string;
}) {
  const style = {
    "--pitch-accent-dark": accentDark,
    "--pitch-accent-light": accentLight,
  } as CSSProperties;

  return (
    <svg
      viewBox="0 0 360 224"
      role="img"
      aria-label={ariaLabel}
      className="match-pitch"
      style={style}
    >
      <rect x="0" y="0" width="360" height="224" rx="12" className="pitch-bg" />
      <rect x="0" y="0" width="360" height="38" className="pitch-stripe" />
      <rect x="0" y="76" width="360" height="38" className="pitch-stripe" />
      <rect x="0" y="152" width="360" height="38" className="pitch-stripe" />
      <path d="M12 10h336v204H12z M104 214v-58h152v58 M142 214v-26h76v26 M146 10a34 34 0 0 0 68 0" />
      <circle cx="180" cy="172" r="2" className="pitch-spot" />
      {markers.map((marker, index) => (
        <g key={marker.id} transform={`translate(${marker.x} ${marker.y})`}>
          <title>{marker.name}</title>
          <m.g
            style={{ transformOrigin: "0px 0px" }}
            initial={{ opacity: 0, scale: 0.72 }}
            whileInView={{ opacity: 1, scale: 1 }}
            viewport={{ once: true, amount: "some" }}
            transition={{
              duration: motionTokens.base,
              delay: Math.min(index * 0.032, 0.36),
              ease: motionTokens.easeOut,
            }}
          >
            <circle r="15" className="pitch-node-ring" />
            <circle r="13" className="pitch-node" />
            <text textAnchor="middle" dominantBaseline="central">
              {marker.monogram}
            </text>
          </m.g>
        </g>
      ))}
    </svg>
  );
}
