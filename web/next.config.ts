import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

// The app is a static export served by `fog open` (FastAPI on :4242).
// In `npm run dev`, /api is proxied to that server instead.
const API = process.env.FOG_API ?? "http://127.0.0.1:4242";

const turbopack: NextConfig["turbopack"] = {
  rules: {
    "*.css": {
      loaders: ["@tailwindcss/turbopack"],
      as: "*.css",
    },
  },
};

export default function config(phase: string): NextConfig {
  if (phase === PHASE_DEVELOPMENT_SERVER) {
    return {
      turbopack,
      async rewrites() {
        return [{ source: "/api/:path*", destination: `${API}/api/:path*` }];
      },
    };
  }
  return { turbopack, output: "export", images: { unoptimized: true } };
}
