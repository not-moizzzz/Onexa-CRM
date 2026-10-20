"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { CuibexMark, CuibexWordmark, TriBar } from "@/components/brand";

/**
 * Authentication landing page (login + signup).
 *
 * Layout: 60/40 split on desktop — brand story on the left, the auth card on
 * the right. On mobile the brand panel collapses to a compact header and the
 * card takes the full width.
 *
 * This file is presentation only. The auth contract is unchanged: it still
 * calls api.login / api.register, still uses the AuthProvider's signIn, and
 * still honours the ?next= redirect target.
 */
export function AuthPage({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const params = useSearchParams();
  const { signIn } = useAuth();
  const [username, setUsername] = useState("");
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
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="min-h-screen bg-slate-950 text-slate-100 lg:grid lg:grid-cols-[3fr_2fr]">
      {/* ---------------------------------------------------------------
          Left panel (60%): brand, headline and value propositions.
          Hidden on small screens; a compact brand header appears instead.
      ---------------------------------------------------------------- */}
      <section className="relative hidden overflow-hidden lg:flex lg:flex-col lg:justify-between lg:p-12 xl:p-16">
        <div
          className="pointer-events-none absolute inset-0 bg-gradient-to-br from-slate-950 via-indigo-950/50 to-slate-950"
          aria-hidden="true"
        />
        <div
          className="pointer-events-none absolute -left-32 top-1/4 h-[28rem] w-[28rem] rounded-full bg-indigo-600/20 blur-3xl"
          aria-hidden="true"
        />
        <div
          className="pointer-events-none absolute -right-24 bottom-0 h-96 w-96 rounded-full bg-violet-600/20 blur-3xl"
          aria-hidden="true"
        />
        <div
          className="pointer-events-none absolute inset-0 opacity-[0.035]"
          aria-hidden="true"
          style={{
            backgroundImage:
              "linear-gradient(rgba(255,255,255,0.8) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.8) 1px, transparent 1px)",
            backgroundSize: "52px 52px",
          }}
        />

        <div className="relative flex items-center gap-3">
          <CuibexMark className="h-11 w-11 drop-shadow-lg" />
          <CuibexWordmark dark />
        </div>

        <div className="relative max-w-xl py-12">
          <p className="text-xs font-semibold uppercase tracking-[0.22em] text-indigo-300/80">CUIBEX CRM</p>
          <h1 className="mt-4 text-4xl font-semibold leading-[1.1] tracking-tight text-white xl:text-5xl">
            Intelligent lead management.
            <span className="mt-1 block bg-gradient-to-r from-indigo-300 via-violet-300 to-indigo-200 bg-clip-text text-transparent">
              Smarter business growth.
            </span>
          </h1>
          <p className="mt-5 max-w-lg text-base leading-relaxed text-slate-300/90">
            Find the right businesses, qualify them with AI, and send outreach that reads like you wrote it — all from
            one workspace.
          </p>

          <ul className="mt-10 grid gap-4 sm:grid-cols-2">
            {VALUE_PROPS.map((item) => (
              <li
                key={item.title}
                className="rounded-2xl border border-white/10 bg-white/[0.04] p-4 backdrop-blur-sm transition duration-300 hover:border-indigo-400/30 hover:bg-white/[0.07]"
              >
                <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-500/15 text-indigo-300 ring-1 ring-inset ring-indigo-400/20">
                  {item.icon}
                </span>
                <p className="mt-3 text-sm font-semibold text-white">{item.title}</p>
                <p className="mt-1 text-[13px] leading-relaxed text-slate-400">{item.body}</p>
              </li>
            ))}
          </ul>
        </div>

        <div className="relative flex items-center gap-3 text-xs text-slate-500">
          <TriBar className="w-16" />
          <span>Innovation. Strategy. Precision.</span>
        </div>
      </section>

      {/* ---------------------------------------------------------------
          Right panel (40%): the authentication card.
      ---------------------------------------------------------------- */}
      <section className="relative flex min-h-screen items-center justify-center px-4 py-10 sm:px-8">
        <div
          className="pointer-events-none absolute inset-0 bg-gradient-to-b from-slate-950 via-slate-950 to-indigo-950/40"
          aria-hidden="true"
        />
        <div
          className="pointer-events-none absolute left-1/2 top-0 h-72 w-72 -translate-x-1/2 rounded-full bg-indigo-600/10 blur-3xl"
          aria-hidden="true"
        />

        <div className="relative w-full max-w-md">
          {/* Compact brand header for mobile / tablet */}
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <CuibexMark className="h-10 w-10" />
            <CuibexWordmark dark />
          </div>

          <div className="overflow-hidden rounded-3xl border border-white/10 bg-white/[0.06] shadow-2xl shadow-black/40 backdrop-blur-xl">
            <TriBar className="rounded-none" />
            <div className="p-6 sm:p-8">
              <h2 className="text-2xl font-semibold tracking-tight text-white">
                {isLogin ? "Welcome back" : "Create your account"}
              </h2>
              <p className="mt-2 text-sm leading-6 text-slate-400">
                {isLogin
                  ? "Sign in to continue to your workspace."
                  : "User accounts are ready immediately. Admin accounts require approval."}
              </p>

              <form onSubmit={submit} className="mt-7 space-y-5">
                <div>
                  <label htmlFor="username" className="block text-sm font-medium text-slate-300">
                    Username
                  </label>
                  <input
                    id="username"
                    name="username"
                    type="text"
                    autoFocus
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
                      <option value="admin">Request administrator access</option>
                    </select>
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
                {isLogin ? "New to CUIBEX?" : "Already have an account?"}{" "}
                <Link
                  href={switchHref}
                  className="font-semibold text-indigo-300 transition duration-200 hover:text-indigo-200 hover:underline"
                >
                  {isLogin ? "Create account" : "Sign in"}
                </Link>
              </p>
            </div>
          </div>

          <p className="mt-6 text-center text-xs text-slate-500">Secure sign-in · CUIBEX CRM</p>
        </div>
      </section>
    </main>
  );
}

/* ------------------------------------------------------------------ */
/* Value propositions                                                  */
/* ------------------------------------------------------------------ */

const VALUE_PROPS: { title: string; body: string; icon: React.ReactNode }[] = [
  {
    title: "Find the right businesses",
    body: "Search by service, state and county, then score every lead before you spend a minute on it.",
    icon: <SearchIcon />,
  },
  {
    title: "AI outreach that sounds human",
    body: "Proposals written from each prospect's own website, in your voice, ready for review.",
    icon: <SparkIcon />,
  },
  {
    title: "Deliverability guardrails",
    body: "Suppression lists, sending limits and warm-up pacing keep your domain out of trouble.",
    icon: <ShieldIcon />,
  },
  {
    title: "One workspace for the pipeline",
    body: "Campaigns, drafts, analytics and reports live together instead of in five tabs.",
    icon: <LayersIcon />,
  },
];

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

function SearchIcon() {
  return (
    <svg {...iconProps()}>
      <circle cx="11" cy="11" r="7" />
      <path d="m20 20-3.5-3.5" />
    </svg>
  );
}

function SparkIcon() {
  return (
    <svg {...iconProps()}>
      <path d="M12 3v3.5M12 17.5V21M3 12h3.5M17.5 12H21M5.6 5.6l2.5 2.5M15.9 15.9l2.5 2.5M18.4 5.6l-2.5 2.5M8.1 15.9l-2.5 2.5" />
    </svg>
  );
}

function ShieldIcon() {
  return (
    <svg {...iconProps()}>
      <path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6l7-3Z" />
      <path d="m9 12 2 2 4-4" />
    </svg>
  );
}

function LayersIcon() {
  return (
    <svg {...iconProps()}>
      <path d="m12 3 9 5-9 5-9-5 9-5Z" />
      <path d="m3 13 9 5 9-5" />
    </svg>
  );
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
