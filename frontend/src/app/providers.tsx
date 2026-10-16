"use client";

import type { ReactNode } from "react";
import { AppStateProvider } from "@/lib/app-state";
import { AppShell } from "@/components/shell";
import { IntroGate } from "@/components/intro";
import { ToastProvider } from "@/components/toast";

export default function Providers({ children }: { children: ReactNode }) {
  return (
    <AppStateProvider>
      <ToastProvider>
        {/* IntroGate sits inside the provider so data loading starts immediately,
            and outside the shell so it can reveal the whole app at once. */}
        <IntroGate>
          <AppShell>{children}</AppShell>
        </IntroGate>
      </ToastProvider>
    </AppStateProvider>
  );
}
