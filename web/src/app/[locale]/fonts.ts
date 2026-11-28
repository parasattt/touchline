import localFont from "next/font/local";

export const editorial = localFont({
  src: "../../../node_modules/@fontsource-variable/playfair-display/files/playfair-display-latin-wght-normal.woff2",
  weight: "400 900",
  variable: "--type-editorial",
  display: "swap",
  adjustFontFallback: false,
});

export const ui = localFont({
  src: "../../../node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2",
  weight: "100 900",
  variable: "--type-ui",
  display: "swap",
  adjustFontFallback: false,
});

export const uiCyrillic = localFont({
  src: "../../../node_modules/@fontsource-variable/inter/files/inter-cyrillic-wght-normal.woff2",
  weight: "100 900",
  variable: "--type-ui-cyrillic",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
});

export const uiCyrillicExtended = localFont({
  src: "../../../node_modules/@fontsource-variable/inter/files/inter-cyrillic-ext-wght-normal.woff2",
  weight: "100 900",
  variable: "--type-ui-cyrillic-ext",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
});
