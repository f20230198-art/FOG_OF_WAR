import type { Metadata } from "next";
import { Barlow, JetBrains_Mono, Spectral, Spectral_SC } from "next/font/google";
import "./globals.css";

// Survey-map type system:
//   Spectral SC  - wordmark and map regions, tracked capitals like a topographic sheet
//   Spectral     - italic file names on the map only (cartographic convention for secondary features)
//   Barlow       - all interface text; a sober grotesk drawn from road-sign lettering
//   JetBrains Mono - code, values from the trace, and numeric data
const barlow = Barlow({ variable: "--font-barlow", weight: ["400", "500", "600"], subsets: ["latin"] });
const mono = JetBrains_Mono({ variable: "--font-jetbrains", subsets: ["latin"] });
const spectral = Spectral({ variable: "--font-spectral", weight: "400", style: "italic", subsets: ["latin"] });
const spectralSC = Spectral_SC({ variable: "--font-spectral-sc", weight: ["500", "600"], subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Fog of War",
  description: "See which parts of your codebase you actually understand.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${barlow.variable} ${mono.variable} ${spectral.variable} ${spectralSC.variable} h-full antialiased`}
    >
      <body className="h-full overflow-hidden">{children}</body>
    </html>
  );
}
