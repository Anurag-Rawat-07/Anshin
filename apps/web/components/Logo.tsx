import { cn } from "@/lib/utils";

/**
 * Anshin's mark, "still water": a calm wave under a point of light. Anshin (安心) means
 * peace of mind; the job is a calm voice at the hospital's front desk. The disc takes the
 * current text colour (petrol on light screens), the wave and the light stay white.
 * The same drawing is the favicon (app/icon.svg).
 */
export function LogoMark({ className, label }: { className?: string; label?: string }) {
  return (
    <svg
      viewBox="0 0 32 32"
      className={cn("shrink-0", className)}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      <circle cx="16" cy="16" r="14" fill="currentColor" />
      <circle cx="16" cy="11" r="2.4" fill="#fff" />
      <path
        d="M7 18.8c2.9-2.7 6-2.7 9 0s6.1 2.7 9 0"
        stroke="#fff"
        strokeWidth="2.6"
        fill="none"
        strokeLinecap="round"
      />
    </svg>
  );
}

/** The mark with the name beside it, for the header. */
export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2", className)}>
      <LogoMark className="h-7 w-7 text-primary" />
      <span className="text-[17px] font-semibold tracking-tight text-foreground">Anshin</span>
    </span>
  );
}
