"use client";

import type { ReactNode } from "react";
import { AppStateProvider } from "@/lib/app-state";
import { AppShell } from "@/components/shell";

export default function Providers({ children }: { children: ReactNode }) {
  return (
    <AppStateProvider>
      <AppShell>{children}</AppShell>
    </AppStateProvider>
  );
}
