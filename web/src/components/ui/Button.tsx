import type { ButtonHTMLAttributes } from "react";
import { cn } from "@/lib/cn";

export type ButtonVariant = "primary" | "ai" | "proto" | "secondary" | "ghost" | "danger";
export type ButtonSize = "sm" | "md" | "icon";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  active?: boolean;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-[var(--accent)] text-white hover:bg-[var(--accent-hover)] border-transparent shadow-xs",
  ai:
    "bg-gradient-to-br from-violet-600 to-indigo-600 text-white hover:brightness-105 border-transparent shadow-xs",
  proto:
    "bg-gradient-to-br from-blue-600 to-indigo-600 text-white hover:brightness-105 border-transparent shadow-xs",
  secondary:
    "bg-[var(--bg-elevated)] text-[var(--text)] border-[var(--border-strong)] hover:bg-[var(--bg-hover)]",
  ghost:
    "bg-transparent text-[var(--text-muted)] border-transparent hover:bg-[var(--bg-hover)] hover:text-[var(--text)]",
  danger:
    "bg-red-50 text-red-700 border-red-200 hover:bg-red-100 dark:bg-red-950/50 dark:text-red-300 dark:border-red-500/30 dark:hover:bg-red-950/80",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "h-8 px-2.5 text-xs gap-1.5 rounded-lg",
  md: "h-9 px-3.5 text-[13px] gap-1.5 rounded-[10px]",
  icon: "h-8 w-8 p-0 rounded-lg justify-center",
};

export function Button({
  variant = "secondary",
  size = "md",
  active = false,
  className,
  type = "button",
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex items-center font-medium border transition-colors cursor-pointer select-none whitespace-nowrap disabled:opacity-50 disabled:pointer-events-none",
        VARIANT_CLASSES[variant],
        SIZE_CLASSES[size],
        active && "bg-[var(--accent-soft)] text-[var(--accent)] border-indigo-200 dark:border-indigo-500/40",
        className,
      )}
      {...props}
    />
  );
}
