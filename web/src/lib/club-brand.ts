export const clubSurfaces = { dark: "#1a231e", light: "#fcfcf6" } as const;

type RGB = [number, number, number];
const black: RGB = [0, 0, 0];
const white: RGB = [255, 255, 255];
const aaTextContrast = 4.5;

function rgb(hex: string): RGB {
  if (hex.length !== 7 || !/^#[0-9a-f]{6}$/i.test(hex)) {
    throw new Error("Expected a six-digit club color");
  }
  return [
    Number.parseInt(hex.slice(1, 3), 16),
    Number.parseInt(hex.slice(3, 5), 16),
    Number.parseInt(hex.slice(5, 7), 16),
  ];
}

function hex([red, green, blue]: RGB) {
  return `#${[red, green, blue].map((channel) => channel.toString(16).padStart(2, "0")).join("")}`;
}

function luminance(color: RGB) {
  const linear = (channel: number) => {
    const srgb = channel / 255;
    return srgb <= 0.04045 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
  };
  return (
    0.2126 * linear(color[0]) +
    0.7152 * linear(color[1]) +
    0.0722 * linear(color[2])
  );
}

function contrast(first: RGB, second: RGB) {
  const a = luminance(first) + 0.05;
  const b = luminance(second) + 0.05;
  return Math.max(a, b) / Math.min(a, b);
}

export function contrastRatio(first: string, second: string) {
  return contrast(rgb(first), rgb(second));
}

export function clubAccent(primaryColor: string, backgroundColor: string) {
  const source = rgb(primaryColor);
  const background = rgb(backgroundColor);
  if (contrast(source, background) >= aaTextContrast) return primaryColor;

  const target =
    contrast(black, background) > contrast(white, background) ? black : white;
  const blend = (amount: number): RGB => [
    Math.round(source[0] + (target[0] - source[0]) * amount),
    Math.round(source[1] + (target[1] - source[1]) * amount),
    Math.round(source[2] + (target[2] - source[2]) * amount),
  ];

  let low = 0;
  let high = 1;
  // Keep the closest passing tint or shade. Check the rounded output channels.
  for (let step = 0; step < 12; step += 1) {
    const mid = (low + high) / 2;
    if (contrast(blend(mid), background) < aaTextContrast) low = mid;
    else high = mid;
  }
  return hex(blend(high));
}

export function clubMonogram(name: string) {
  const words =
    name
      .normalize("NFC")
      .toUpperCase()
      .match(/(?:[\p{L}\p{N}]\p{M}*)+/gu) ?? [];
  const graphemes = new Intl.Segmenter(undefined, { granularity: "grapheme" });
  if (words.length === 1) {
    return [...graphemes.segment(words[0])]
      .slice(0, 3)
      .map(({ segment }) => segment)
      .join("");
  }
  return words
    .slice(0, 3)
    .map((word) => [...graphemes.segment(word)][0].segment)
    .join("");
}
