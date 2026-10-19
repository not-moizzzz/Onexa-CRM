"use client";

import type { ReactNode } from "react";
import { AppStateProvider } from "@/lib/app-state";
import { AppShell } from "@/components/shell";
import { IntroGate } from "@/components/intro";
import { ToastProvider } from "@/components/toast";
import { AuthProvider } from "@/components/auth-provider";

export default function Providers({ children }: { children: ReactNode }) {
  return (
    <AppStateProvider>
      <ToastProvider>
        <AuthProvider>
          {/* IntroGate wraps only the authenticated CRM shell; login and signup
              remain separate screens before any workspace UI is shown. */}
          <IntroGate>
            <AppShell>{children}</AppShell>
          </IntroGate>
        </AuthProvider>
      </ToastProvider>
    </AppStateProvider>
  );
}
