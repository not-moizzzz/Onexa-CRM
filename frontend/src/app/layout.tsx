import type { Metadata } from "next";
import type { ReactNode } from "react";
//@ts-ignore
import "./globals.css";
import Providers from "./providers";

export const metadata: Metadata = {
  title: "CUIBEX CRM",
  description: "CUIBEX — Innovation. Strategy. Precision. Lead Management & Email Automation",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body cz-shortcut-listen="true">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
