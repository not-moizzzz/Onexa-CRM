// Local helper, so this file has no dependency on ui.tsx.
const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

/** ONEXA logo. */
export function OnexaLogo({ className, priority = false }: { className?: string; priority?: boolean }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src="/onexa-logo.png"
      alt="ONEXA"
      className={cx("h-12 w-auto max-w-full object-contain", className)}
      loading={priority ? "eager" : "lazy"}
    />
  );
}
