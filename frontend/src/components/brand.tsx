// Local helper (ui.tsx imports this file, so don't import from it).
const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

/**
 * The CUIBEX cube mark (green top, red left, yellow right), drawn as SVG
 * so it stays sharp at any size and works on dark backgrounds.
 * The full logo image lives in /public/cuibex-logo.png.
 */
export function CuibexMark({ className }: { className?: string }) {
  const face = (outer: string, inner: string, light: string, dark: string) => (
    <>
      <polygon points={outer} fill={light} stroke={light} strokeWidth={7} strokeLinejoin="round" />
      <polygon points={inner} fill={dark} stroke={dark} strokeWidth={5} strokeLinejoin="round" />
    </>
  );
  return (
    <svg viewBox="0 0 100 100" className={cx("h-10 w-10", className)} aria-hidden="true">
      {/* top (green) */}
      {face("50,10 84,29 50,47 16,29", "50,17 74,30 50,43 26,30", "#4caf5f", "#1e7b3f")}
      {/* left (red) */}
      {face("12,37 45,55 45,91 12,72", "18,45 45,59 45,84 18,69", "#e5434f", "#c42531")}
      {/* right (yellow) */}
      {face("88,37 55,55 55,91 88,72", "82,45 55,59 55,84 82,69", "#f8db58", "#f2c20f")}
    </svg>
  );
}

export function CuibexWordmark({ dark = false, tagline = true }: { dark?: boolean; tagline?: boolean }) {
  return (
    <div className="min-w-0 leading-none">
      <p className={cx("text-xl font-semibold tracking-[0.18em]", dark ? "text-white" : "text-brand-800")}>CUIBEX</p>
      {tagline && (
        <p className={cx("mt-1 truncate text-[10.5px] font-medium tracking-wide", dark ? "text-brand-200" : "text-brand-600")}>
          Innovation. Strategy. Precision
        </p>
      )}
    </div>
  );
}

/** Three-colour accent strip in the cube's colours. */
export function TriBar({ className }: { className?: string }) {
  return (
    <div className={cx("flex h-1 overflow-hidden rounded-full", className)} aria-hidden="true">
      <span className="flex-1 bg-cube-green" />
      <span className="flex-1 bg-cube-red" />
      <span className="flex-1 bg-cube-yellow" />
    </div>
  );
}
