import type { Metadata } from "next";
import type { ReactNode } from "react";
import Script from "next/script";
//@ts-ignore
import "./globals.css";
import Providers from "./providers";

export const metadata: Metadata = {
  title: "ONEXA Insight",
  description: "AI-Powered Business Automation Intelligence",
  applicationName: "ONEXA Insight",
  icons: {
    icon: "/onexa-logo.png",
    shortcut: "/onexa-logo.png",
    apple: "/onexa-logo.png",
  },
  openGraph: {
    title: "ONEXA Insight",
    description: "AI-Powered Business Automation Intelligence",
    siteName: "ONEXA Insight",
    type: "website",
  },
};

// Runs before first paint so the intro never flashes the dashboard.
// Sets data-intro on <html>; a 6s safety net reveals the app if React fails.
const INTRO_BOOT = `(function(){try{var s=sessionStorage.getItem('onexa.intro.seen')==='1'||sessionStorage.getItem('cubix.intro.seen')==='1';if(s)sessionStorage.setItem('onexa.intro.seen','1');var r=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;var skip=s||r;document.documentElement.setAttribute('data-intro',skip?'skip':'play');if(!skip){setTimeout(function(){if(document.documentElement.getAttribute('data-intro')==='play'){document.documentElement.setAttribute('data-intro','done');}},6000);}}catch(e){document.documentElement.setAttribute('data-intro','skip');}})();`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    // INTRO_BOOT and browser extensions can add root attributes before hydration.
    <html lang="en" suppressHydrationWarning>
      <body cz-shortcut-listen="true" suppressHydrationWarning>
        <Script id="intro-boot" strategy="beforeInteractive" dangerouslySetInnerHTML={{ __html: INTRO_BOOT }} />
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
