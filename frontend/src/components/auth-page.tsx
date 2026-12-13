"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { OnexaLogo, TriBar } from "@/components/brand";

/**
 * Authentication page (login + signup).
 *
 * Layout: a single centered column — brand mark and tagline above a glass
 * authentication card, vertically and horizontally centered on the viewport.
 *
 * This file is presentation only. The auth contract is unchanged: it still
 * calls api.login / api.register, still uses the AuthProvider's signIn, and
 * still honours the ?next= redirect target.
 */
export function AuthPage({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const params = useSearchParams();
  const { signIn } = useAuth();
  const [fullName, setFullName] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<"user" | "admin">("user");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const isLogin = mode === "login";
  const nextPath = params.get("next");
  const target = nextPath?.startsWith("/") && !nextPath.startsWith("//") ? nextPath : "/";
  const switchHref = isLogin
    ? `/signup${nextPath ? `?next=${encodeURIComponent(nextPath)}` : ""}`
    : `/login${nextPath ? `?next=${encodeURIComponent(nextPath)}` : ""}`;

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      if (mode === "signup") {
        const result = await api.register({
          full_name: fullName.trim(),
          username: username.trim(),
          email: email.trim(),
          password,
          role,
        });
        // Every new account waits for an administrator, so never sign in here.
        setMessage(
          result.message ||
            "Registration submitted. An administrator must approve your account before you can sign in.",
        );
        setPassword("");
        return;
      } else {
        await signIn(username.trim(), password);
      }
      router.replace(target);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-screen relative flex min-h-screen flex-col items-center justify-center overflow-hidden px-4 py-10 text-slate-100 sm:px-6">
      {/* ---------------------------------------------------------------
          Ambient background: dark slate base, indigo/violet glow, faint grid.
      ---------------------------------------------------------------- */}
      <div
        className="pointer-events-none absolute inset-0 bg-gradient-to-br from-slate-950 via-indigo-950/40 to-slate-950"
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute left-1/2 top-1/2 h-[34rem] w-[34rem] -translate-x-1/2 -translate-y-1/2 rounded-full bg-indigo-600/15 blur-3xl"
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute -left-24 top-1/4 h-80 w-80 rounded-full bg-violet-600/15 blur-3xl"
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute -right-24 bottom-1/4 h-80 w-80 rounded-full bg-indigo-500/10 blur-3xl"
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute inset-0 opacity-[0.03]"
        aria-hidden="true"
        style={{
          backgroundImage:
            "linear-gradient(rgba(255,255,255,0.8) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.8) 1px, transparent 1px)",
          backgroundSize: "52px 52px",
        }}
      />

      <div className="auth-layout relative w-full max-w-[960px]">
        <div className="auth-aside">
          <p className="auth-kicker">ONEXA INTELLIGENCE</p>
          <h2>Turn market signals<br />into your next move.</h2>
          <p>One workspace for finding the right businesses, understanding their needs, and building thoughtful outreach.</p>
        </div>
        <div className="auth-form-column">
        {/* ONEXA logo, centered above the card. */}
        <div className="mb-6 flex items-center">
          <OnexaLogo className="h-12 w-auto" priority />
        </div>

        {/* Authentication card */}
        <div className="auth-card overflow-hidden rounded-3xl border border-white/10 bg-white/[0.06] shadow-2xl shadow-black/40 backdrop-blur-xl">
          <TriBar className="rounded-none" />
          <div className="p-6 sm:p-8">
            <h1 className="text-2xl font-semibold tracking-tight text-white">
              {isLogin ? "Welcome back" : "Create your account"}
            </h1>
            <p className="mt-2 text-sm leading-6 text-slate-400">
              {isLogin
                ? "Sign in to continue to your workspace."
                : "Create an account to request access. An administrator reviews every new registration before it can sign in."}
            </p>

            <form onSubmit={submit} className="mt-7 space-y-5">
              {!isLogin && (
                <div>
                  <label htmlFor="full_name" className="block text-sm font-medium text-slate-300">
                    Full name
                  </label>
                  <input
                    id="full_name"
                    name="full_name"
                    type="text"
                    autoFocus
                    autoComplete="name"
                    required
                    minLength={2}
                    maxLength={80}
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Ayesha Khan"
                    className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900/60 px-4 py-3 text-sm text-white placeholder:text-slate-500 outline-none transition duration-200 focus:border-indigo-400/60 focus:bg-slate-900/80 focus:ring-4 focus:ring-indigo-500/15"
                  />
                </div>
              )}

              <div>
                <label htmlFor="username" className="block text-sm font-medium text-slate-300">
                  Username
                </label>
                <input
                  id="username"
                  name="username"
                  type="text"
                  autoFocus={isLogin}
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  required
                  minLength={3}
                  maxLength={40}
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="your.username"
                  className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900/60 px-4 py-3 text-sm text-white placeholder:text-slate-500 outline-none transition duration-200 focus:border-indigo-400/60 focus:bg-slate-900/80 focus:ring-4 focus:ring-indigo-500/15"
                />
              </div>

              {!isLogin && (
                <div>
                  <label htmlFor="email" className="block text-sm font-medium text-slate-300">
                    Email
                  </label>
                  <input
                    id="email"
                    name="email"
                    type="email"
                    autoComplete="email"
                    autoCapitalize="none"
                    spellCheck={false}
                    required
                    maxLength={254}
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@company.com"
                    className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900/60 px-4 py-3 text-sm text-white placeholder:text-slate-500 outline-none transition duration-200 focus:border-indigo-400/60 focus:bg-slate-900/80 focus:ring-4 focus:ring-indigo-500/15"
                  />
                </div>
              )}

              <div>
                <label htmlFor="password" className="block text-sm font-medium text-slate-300">
                  Password
                </label>
                <div className="relative mt-2">
                  <input
                    id="password"
                    name="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete={isLogin ? "current-password" : "new-password"}
                    required
                    minLength={isLogin ? 1 : 12}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    aria-describedby={isLogin ? undefined : "password-hint"}
                    placeholder={isLogin ? "Your password" : "At least 12 characters"}
                    className="w-full rounded-xl border border-white/10 bg-slate-900/60 px-4 py-3 pr-12 text-sm text-white placeholder:text-slate-500 outline-none transition duration-200 focus:border-indigo-400/60 focus:bg-slate-900/80 focus:ring-4 focus:ring-indigo-500/15"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((v) => !v)}
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    aria-pressed={showPassword}
                    title={showPassword ? "Hide password" : "Show password"}
                    className="absolute inset-y-0 right-0 flex w-12 items-center justify-center rounded-r-xl text-slate-400 transition duration-200 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-indigo-400/60"
                  >
                    {showPassword ? <EyeOffIcon /> : <EyeIcon />}
                  </button>
                </div>
                {!isLogin && (
                  <p id="password-hint" className="mt-1.5 text-xs text-slate-500">
                    Use at least 12 characters.
                  </p>
                )}
              </div>

              {!isLogin && (
                <div>
                  <label htmlFor="role" className="block text-sm font-medium text-slate-300">
                    Account type
                  </label>
                  <select
                    id="role"
                    name="role"
                    value={role}
                    onChange={(e) => setRole(e.target.value as "user" | "admin")}
                    className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900/60 px-4 py-3 text-sm text-white outline-none transition duration-200 focus:border-indigo-400/60 focus:bg-slate-900/80 focus:ring-4 focus:ring-indigo-500/15"
                  >
                    <option value="user">User</option>
                    <option value="admin">Administrator</option>
                  </select>
                  <p className="mt-1.5 text-xs text-slate-500">
                    Both account types require administrator approval before first sign-in.
                  </p>
                </div>
              )}

              {error && (
                <p
                  role="alert"
                  className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
                >
                  {error}
                </p>
              )}
              {message && (
                <p
                  role="status"
                  className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm leading-5 text-emerald-200"
                >
                  {message}
                </p>
              )}

              <button
                type="submit"
                disabled={busy}
                className="w-full rounded-xl bg-gradient-to-r from-indigo-500 to-violet-500 px-4 py-3 text-sm font-semibold text-white shadow-lg shadow-indigo-950/50 transition duration-200 hover:from-indigo-400 hover:to-violet-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {busy ? "Please wait…" : isLogin ? "Sign in" : "Create account"}
              </button>
            </form>

            <p className="mt-6 text-center text-sm text-slate-400">
              {isLogin ? "New to ONEXA?" : "Already have an account?"}{" "}
              <Link
                href={switchHref}
                className="font-semibold text-indigo-300 transition duration-200 hover:text-indigo-200 hover:underline"
              >
                {isLogin ? "Create account" : "Sign in"}
              </Link>
            </p>
          </div>
        <p className="auth-caption">A focused workspace for modern business development</p>
        </div>
        </div>

        <p className="mt-6 text-center text-xs text-slate-500">Secure sign-in - ONEXA Insight</p>
      </div>
    </main>
  );
}

/* ------------------------------------------------------------------ */
/* Icons (inline SVG — no icon dependency)                             */
/* ------------------------------------------------------------------ */

function iconProps() {
  return {
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    className: "h-5 w-5",
    "aria-hidden": true,
  };
}

function EyeIcon() {
  return (
    <svg {...iconProps()}>
      <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  );
}

function EyeOffIcon() {
  return (
    <svg {...iconProps()}>
      <path d="m3 3 18 18" />
      <path d="M10.6 5.2A10.9 10.9 0 0 1 12 5c6.5 0 10 7 10 7a17.6 17.6 0 0 1-3.2 4.1" />
      <path d="M6.6 6.6A17.4 17.4 0 0 0 2 12s3.5 7 10 7a10.8 10.8 0 0 0 4.4-.9" />
      <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" />
    </svg>
  );
}
