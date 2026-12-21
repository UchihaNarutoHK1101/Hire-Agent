import type { Metadata } from "next";
import { Suspense } from "react";
import localFont from "next/font/local";
import { Alerts } from "@/components/alerts";
import { LlmBanner } from "@/components/llm-status";
import { Sidebar } from "@/components/nav";
import { Providers } from "./providers";
import "./globals.css";

// Be Vietnam Pro is drawn for Vietnamese: every stacked diacritic comes from the same font.
// The files live in the repo (Latin + Vietnamese subset, OFL licence in app/fonts) so the
// build never needs to reach Google Fonts.
const sans = localFont({
  variable: "--font-be-vietnam",
  src: [
    { path: "./fonts/BeVietnamPro-Regular.woff2", weight: "400", style: "normal" },
    { path: "./fonts/BeVietnamPro-Medium.woff2", weight: "500", style: "normal" },
    { path: "./fonts/BeVietnamPro-SemiBold.woff2", weight: "600", style: "normal" },
    { path: "./fonts/BeVietnamPro-Bold.woff2", weight: "700", style: "normal" },
  ],
  display: "swap",
});

export const metadata: Metadata = {
  title: "HireAgent",
  description: "Sàng lọc CV theo rubric, có người duyệt trước mọi hành động gửi ra ngoài",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="vi" className={`${sans.variable} h-full antialiased`}>
      <body className="h-full bg-canvas text-ink">
        <Providers>
          <div className="flex min-h-full">
            <Suspense fallback={<div className="w-60 shrink-0 border-r border-line bg-white" />}>
              <Sidebar />
            </Suspense>
            <main className="min-w-0 flex-1 px-8 py-7">
              <div className="mx-auto max-w-7xl">
                <LlmBanner />
                {children}
              </div>
            </main>
          </div>
          <Alerts />
        </Providers>
      </body>
    </html>
  );
}
