import type { Metadata } from "next";
import { Noto_Sans_SC, JetBrains_Mono } from "next/font/google";
import "./globals.css";

/**
 * Document chrome only: typefaces, global styles, <html> and <body>.
 *
 * It deliberately fetches nothing. Next's error boundary does not wrap the
 * layout in its own segment (error.md:96) and this app has no
 * global-error.tsx, so a throw here during a cold start would land on the
 * framework's built-in 500 page rather than the retry screen written for
 * exactly that moment.
 *
 * The sidebar is not here either. error.tsx and loading.tsx arrive as this
 * layout's `children` (layout.md:58); a sidebar at this level would sit
 * beside those full-page screens instead of being replaced by them.
 * ConsoleShell is rendered by the pages, which have the data it needs.
 */

const sans = Noto_Sans_SC({
  variable: "--font-noto-sans-sc",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
});

const mono = JetBrains_Mono({
  variable: "--font-jetbrains-mono",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
});

export const metadata: Metadata = {
  title: "Positions",
  description: "个人持仓与交易记录的只读控制台。",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      // The interface copy is Chinese; a screen reader picks its
      // pronunciation from this attribute.
      lang="zh-CN"
      className={`${sans.variable} ${mono.variable} h-full antialiased`}
    >
      <body className="min-h-full">{children}</body>
    </html>
  );
}
