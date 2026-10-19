"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { CuibexMark, CuibexWordmark, TriBar } from "@/components/brand";

export function AuthPage({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const params = useSearchParams();
  const { signIn } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<"user" | "admin">("user");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const nextPath = params.get("next");
  const target = nextPath?.startsWith("/") && !nextPath.startsWith("//") ? nextPath : "/";

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(""); setMessage("");
    try {
      if (mode === "signup") {
        await api.register({ username: username.trim(), password, role });
        if (role === "admin") {
          setMessage("Admin request submitted. An active administrator must approve it before you can sign in.");
          setPassword("");
          return;
        }
        await signIn(username.trim(), password);
      } else {
        await signIn(username.trim(), password);
      }
      router.replace(target);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally { setBusy(false); }
  }

  return <main className="flex min-h-screen items-center justify-center bg-gradient-to-br from-brand-950 via-brand-900 to-brand-800 px-4 py-10">
    <section className="w-full max-w-md overflow-hidden rounded-2xl bg-white shadow-2xl shadow-black/20">
      <TriBar className="rounded-none" />
      <div className="p-7 sm:p-9">
        <div className="mb-8 flex items-center gap-3"><CuibexMark className="h-12 w-12" /><CuibexWordmark /></div>
        <p className="text-xs font-bold uppercase tracking-[0.16em] text-brand-600">CUIBEX CRM</p>
        <h1 className="mt-1 text-2xl font-bold text-brand-950">{mode === "login" ? "Welcome back" : "Create your account"}</h1>
        <p className="mt-2 text-sm leading-6 text-slate-600">{mode === "login" ? "Sign in to continue to your workspace." : "User accounts are ready immediately. Admin accounts require approval."}</p>

        <form onSubmit={submit} className="mt-7 space-y-4">
          <label className="block text-sm font-medium text-slate-700">Username
            <input autoFocus autoComplete="username" required minLength={3} maxLength={40} value={username} onChange={(e) => setUsername(e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5 outline-none transition focus:border-brand-500 focus:ring-2 focus:ring-brand-100" />
          </label>
          <label className="block text-sm font-medium text-slate-700">Password
            <input type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} required minLength={mode === "signup" ? 12 : 1} value={password} onChange={(e) => setPassword(e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5 outline-none transition focus:border-brand-500 focus:ring-2 focus:ring-brand-100" />
            {mode === "signup" && <span className="mt-1 block text-xs text-slate-500">Use at least 12 characters.</span>}
          </label>
          {mode === "signup" && <label className="block text-sm font-medium text-slate-700">Account type
            <select value={role} onChange={(e) => setRole(e.target.value as "user" | "admin")} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100"><option value="user">User</option><option value="admin">Request administrator access</option></select>
          </label>}
          {error && <p role="alert" className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}
          {message && <p role="status" className="rounded-lg bg-emerald-50 px-3 py-2 text-sm leading-5 text-emerald-800">{message}</p>}
          <button disabled={busy} className="w-full rounded-lg bg-brand-800 px-4 py-3 text-sm font-semibold text-white transition hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-60">{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}</button>
        </form>

        <p className="mt-6 text-center text-sm text-slate-600">{mode === "login" ? "New to CUIBEX?" : "Already have an account?"} <Link href={mode === "login" ? `/signup${nextPath ? `?next=${encodeURIComponent(nextPath)}` : ""}` : `/login${nextPath ? `?next=${encodeURIComponent(nextPath)}` : ""}`} className="font-semibold text-brand-700 hover:underline">{mode === "login" ? "Create account" : "Sign in"}</Link></p>
      </div>
    </section>
  </main>;
}
