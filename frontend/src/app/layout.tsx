import type { Metadata } from "next";
import type { ReactNode } from "react";
//@ts-ignore
import "./globals.css";
import Providers from "./providers";
import { THEME_BOOT_SCRIPT } from "@/lib/theme";

export const metadata: Metadata = {
  title: "ONEXA Insight",
  description: "Find businesses and run personalised outreach.",
  applicationName: "ONEXA Insight",
  icons: {
    icon: "/onexa-logo.png",
    shortcut: "/onexa-logo.png",
    apple: "/onexa-logo.png",
  },
  openGraph: {
    title: "ONEXA Insight",
    description: "Find businesses and run personalised outreach.",
    siteName: "ONEXA Insight",
    type: "website",
  },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    // Browser extensions can add root attributes before hydration.
    <html lang="en" data-theme="navy" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOT_SCRIPT }} />
      </head>
      <body cz-shortcut-listen="true" suppressHydrationWarning>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
