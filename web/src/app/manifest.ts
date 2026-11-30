import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "Touchline",
    short_name: "Touchline",
    start_url: "/en",
    scope: "/",
    display: "standalone",
    background_color: "#080C14",
    theme_color: "#10B981",
  };
}
