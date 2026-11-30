import { cn } from "@/lib/utils";

/**
 * On/off switch. The knob is laid out with flexbox, not absolute positioning: an
 * absolutely placed knob inside a <button> starts from the button's centre in Chrome, which
 * put it on the wrong side and past the track.
 * `tone` colours the "on" state: primary (a setting) or destructive (a failure drill).
 */
export function Switch({
  checked,
  onChange,
  label,
  size = "md",
  tone = "primary",
  disabled,
  className,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  /** accessible name when there is no visible label next to it */
  label?: string;
  size?: "sm" | "md";
  tone?: "primary" | "destructive";
  disabled?: boolean;
  className?: string;
}) {
  const sm = size === "sm";
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "inline-flex shrink-0 items-center rounded-full p-0.5 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 focus-visible:ring-offset-1 disabled:opacity-50",
        sm ? "h-5 w-9" : "h-6 w-11",
        checked
          ? tone === "destructive"
            ? "bg-destructive"
            : "bg-primary"
          : "bg-muted-foreground/30",
        className,
      )}
    >
      <span
        aria-hidden
        className={cn(
          "block rounded-full bg-white shadow-sm transition-transform",
          sm ? "h-4 w-4" : "h-5 w-5",
          checked ? (sm ? "translate-x-4" : "translate-x-5") : "translate-x-0",
        )}
      />
    </button>
  );
}
