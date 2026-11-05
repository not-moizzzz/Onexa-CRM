"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { accessToken, api, setAccessToken, type AuthUser } from "@/lib/api";
import { APPEARANCE_KEY, applyAppearance, DEFAULT_APPEARANCE } from "@/lib/appearance";

type AuthContextValue = {
  user: AuthUser | null;
  ready: boolean;
  signIn: (username: string, password: string) => Promise<AuthUser>;
  signOut: () => void;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [user, setUser] = useState<AuthUser | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    setSearch(window.location.search);
  }, [pathname]);

  useEffect(() => {
    let cancelled = false;
    if (!accessToken()) {
      setUser(null);
      setReady(true);
      return;
    }
    api.me().then(({ user: current }) => {
      if (!cancelled) {
        setUser(current);
        try {
          const saved = localStorage.getItem(`${APPEARANCE_KEY}.${current.id}`);
          applyAppearance(saved ? { ...DEFAULT_APPEARANCE, ...JSON.parse(saved) } : DEFAULT_APPEARANCE);
        } catch { applyAppearance(DEFAULT_APPEARANCE); }
        if (current.role === "user") applyAppearance(DEFAULT_APPEARANCE);
      }
    }).catch(() => {
      if (!cancelled) {
        setAccessToken(null);
        setUser(null);
      }
    }).finally(() => { if (!cancelled) setReady(true); });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!ready) return;
    const authPage = pathname === "/login" || pathname === "/signup";
    if (!user && !authPage && pathname !== "/unsubscribe") {
      router.replace(`/login?next=${encodeURIComponent(pathname + search)}`);
    } else if (user && authPage) {
      const next = new URLSearchParams(search).get("next");
      router.replace(next?.startsWith("/") && !next.startsWith("//") ? next : "/");
    }
  }, [pathname, ready, user, router, search]);

  const signIn = useCallback(async (username: string, password: string) => {
    const result = await api.login({ username, password });
    setUser(result.user);
    try {
      const saved = localStorage.getItem(`${APPEARANCE_KEY}.${result.user.id}`);
      applyAppearance(saved ? { ...DEFAULT_APPEARANCE, ...JSON.parse(saved) } : DEFAULT_APPEARANCE);
    } catch { applyAppearance(DEFAULT_APPEARANCE); }
    if (result.user.role === "user") applyAppearance(DEFAULT_APPEARANCE);
    return result.user;
  }, []);

  const signOut = useCallback(() => {
    api.logout();
    setUser(null);
    router.replace("/login");
  }, [router]);

  const value = useMemo(() => ({ user, ready, signIn, signOut }), [user, ready, signIn, signOut]);
  const authPage = pathname === "/login" || pathname === "/signup";
  const unsubscribeRoute = pathname.startsWith("/unsubscribe/");
  if (!ready) return <LoadingScreen />;
  if (!user && !authPage && !unsubscribeRoute) return <LoadingScreen />;
  if (user && authPage) return <LoadingScreen />;
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used within AuthProvider");
  return value;
}

function LoadingScreen() {
  return <main className="grid min-h-screen place-items-center bg-slate-50"><div role="status" className="flex items-center gap-3 text-sm text-slate-600"><span className="h-3 w-3 animate-pulse rounded-full bg-emerald-600 motion-reduce:animate-none" />Checking your sign-in…</div></main>;
}
