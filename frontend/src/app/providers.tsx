"use client";

import { useEffect } from "react";
import type { ReactNode } from "react";
import { usePathname } from "next/navigation";
import { AppStateProvider } from "@/lib/app-state";
import { AppShell } from "@/components/shell";
import { ToastProvider } from "@/components/toast";
import { AuthProvider } from "@/components/auth-provider";
import { applyTheme, storedTheme } from "@/lib/theme";

export default function Providers({ children }: { children: ReactNode }) {
  return (
    <AuthProvider>
      <Frame>{children}</Frame>
    </AuthProvider>
  );
}

/**
 * Auth screens are full-bleed: no sidebar, no intro, and no AppStateProvider.
 * That last part matters — AppStateProvider loads protected endpoints
 * (/api/stats, /api/jobs) on mount, which would 401 and bounce a signed-out
 * visitor straight back to /login in a loop.
 */
function Frame({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";

  // Re-apply the saved theme after navigation between auth and app screens.
  useEffect(() => { applyTheme(storedTheme()); }, [pathname]);

  if (pathname === "/login" || pathname === "/signup") return <>{children}</>;

  return (
    <AppStateProvider>
      <ToastProvider>
        <AppShell>{children}</AppShell>
      </ToastProvider>
    </AppStateProvider>
  );
}
