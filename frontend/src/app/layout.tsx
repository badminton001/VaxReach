import type { Metadata, Viewport } from "next";

import { Header } from "@/components/header";
import { AppProviders } from "@/components/providers";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "VaxReach", template: "%s · VaxReach" },
  description: "An agentic flu vaccination outreach advisor for community health workers.",
};

export const viewport: Viewport = {
  themeColor: "#0f766e",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col font-sans">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2 focus:shadow"
        >
          Skip to content
        </a>
        <AppProviders>
          <Header />
          <main id="main" className="flex-1">
            {children}
          </main>
        </AppProviders>
      </body>
    </html>
  );
}
