"use client";

// Experience A — the cinematic CUIBEX branded opening.
//
// Lifecycle policy (documented, predictable):
//   * The intro plays once per browser *session* (sessionStorage), so a hard
//     refresh replays it but ordinary client-side navigation does not.
//   * An inline script in layout.tsx sets data-intro on <html> before first
//     paint, so first-time visitors never see a flash of the dashboard.
//   * Reduced-motion users skip straight to the CRM.
//   * A "Skip intro" button is always available.
//   * The app underneath is mounted the whole time, so API requests and data
//     loading are never blocked by the animation.

import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import { CuibexMark } from "./brand";
import { cx } from "./ui";

const SESSION_KEY = "cubix.intro.seen";

/** Timeline in ms at speed 1. */
const TIMELINE = {
  logo: 250,
  wordmark: 750,
  tagline: 1150,
  bar: 1500,
  statement: 1750,
  exit: 2800,
} as const;

const EXIT_FADE = 520;

export function IntroGate({ children, speed = 1 }: { children: ReactNode; speed?: number }) {
  const [active, setActive] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
  const finished = useRef(false);

  const clearTimers = useCallback(() => {
    timers.current.forEach(clearTimeout);
    timers.current = [];
  }, []);

  const reveal = useCallback(() => {
    if (finished.current) return;
    finished.current = true;
    clearTimers();
    try {
      sessionStorage.setItem(SESSION_KEY, "1");
    } catch {
      /* storage unavailable: intro simply replays next time */
    }
    document.documentElement.setAttribute("data-intro", "done");
    document.body.classList.remove("intro-active");
    setLeaving(true);
    timers.current.push(setTimeout(() => setActive(false), EXIT_FADE));
  }, [clearTimers]);

  useEffect(() => {
    if (finished.current) return;

    let seen = false;
    try {
      seen = sessionStorage.getItem(SESSION_KEY) === "1";
    } catch {
      /* ignore */
    }
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    if (seen || reduced) {
      document.documentElement.setAttribute("data-intro", "done");
      return;
    }

    setActive(true);
    document.body.classList.add("intro-active");
    timers.current.push(setTimeout(reveal, TIMELINE.exit / speed));

    return () => {
      clearTimers();
      document.body.classList.remove("intro-active");
    };
  }, [reveal, clearTimers, speed]);

  useEffect(() => {
    if (!active) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = previousOverflow; };
  }, [active]);

  return (
    <>
      <div className="app-root">{children}</div>
      {active && <IntroOverlay leaving={leaving} speed={speed} onSkip={reveal} />}
    </>
  );
}

function IntroOverlay({ leaving, speed, onSkip }: { leaving: boolean; speed: number; onSkip: () => void }) {
  const d = (ms: number) => `${Math.round(ms / speed)}ms`;
  if (typeof document === "undefined") return null;
  return createPortal((
    <div
      role="dialog"
      aria-modal="true"
      aria-label="CUIBEX introduction"
      className={cx(
        "fixed inset-0 z-[100] flex items-center justify-center overflow-hidden bg-brand-950 transition-opacity duration-slower ease-exit",
        leaving ? "opacity-0" : "opacity-100",
      )}
    >
      {/* Ambient background: radial depth, faint grid, drifting colour orbs. */}
      <div className="pointer-events-none absolute inset-0" aria-hidden="true">
        <div
          className="absolute inset-0"
          style={{ background: "radial-gradient(60% 55% at 50% 38%, rgba(29,74,128,0.55), transparent 72%)" }}
        />
        <div
          className="absolute inset-0 opacity-[0.05]"
          style={{
            backgroundImage:
              "linear-gradient(rgba(255,255,255,0.7) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.7) 1px, transparent 1px)",
            backgroundSize: "46px 46px",
          }}
        />
        <div className="absolute left-[10%] top-[16%] h-64 w-64 rounded-full bg-cube-green/10 blur-3xl animate-float" />
        <div className="absolute bottom-[12%] right-[8%] h-72 w-72 rounded-full bg-cube-yellow/10 blur-3xl animate-float" style={{ animationDelay: "1.6s" }} />
        <div className="absolute bottom-[6%] left-[42%] h-56 w-56 rounded-full bg-cube-red/10 blur-3xl animate-float" style={{ animationDelay: "3.1s" }} />
      </div>

      {/* Slow light sweep for a sense of depth. */}
      <div
        className="pointer-events-none absolute inset-y-0 left-0 w-1/3 bg-gradient-to-r from-transparent via-white/[0.06] to-transparent animate-sweep"
        aria-hidden="true"
      />

      <div className="relative flex flex-col items-center px-6 text-center">
        <div className="relative animate-logo-reveal" style={{ animationDelay: d(TIMELINE.logo) }}>
          <span className="absolute inset-0 -z-10 rounded-full bg-cube-green/25 blur-2xl animate-pulse-soft" aria-hidden="true" />
          <CuibexMark className="h-24 w-24 drop-shadow-2xl sm:h-28 sm:w-28" />
        </div>

        <p
          className="mt-7 text-3xl font-semibold tracking-[0.34em] text-white animate-fade-up sm:text-4xl"
          style={{ animationDelay: d(TIMELINE.wordmark) }}
        >
          CUIBEX
        </p>
        <p
          className="mt-3 text-[11px] font-medium tracking-[0.28em] text-brand-200 animate-fade-up"
          style={{ animationDelay: d(TIMELINE.tagline) }}
        >
          INNOVATION. STRATEGY. PRECISION
        </p>

        <div className="mt-6 flex h-1 w-44 overflow-hidden rounded-full animate-fade-in" style={{ animationDelay: d(TIMELINE.bar) }} aria-hidden="true">
          <span className="flex-1 bg-cube-green" />
          <span className="flex-1 bg-cube-red" />
          <span className="flex-1 bg-cube-yellow" />
        </div>

        <p
          className="mt-6 max-w-md text-base leading-relaxed text-brand-100/90 animate-fade-up"
          style={{ animationDelay: d(TIMELINE.statement) }}
        >
          Intelligent Lead Management. Smarter Business Growth.
        </p>
      </div>

      <button
        type="button"
        onClick={onSkip}
        autoFocus
        className="absolute bottom-6 right-6 rounded-lg px-3 py-1.5 text-xs font-medium text-brand-200 ring-1 ring-white/20 transition hover:bg-white/10 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white/60"
      >
        Skip intro
      </button>
    </div>
  ), document.body);
}
