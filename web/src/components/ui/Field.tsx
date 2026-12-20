import type { InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";
import { Sparkles } from "lucide-react";
import { cn } from "@/lib/cn";

export function Field({ label, hint, children, className }: {
  label: string;
  hint?: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col gap-1.5", className)}>
      <div className="flex items-center justify-between">
        <label className="text-xs font-semibold text-[var(--text-muted)]">{label}</label>
        {hint && <span className="text-[11px] text-[var(--text-dim)]">{hint}</span>}
      </div>
      {children}
    </div>
  );
}

const BASE_CONTROL =
  "w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-input)] px-3 py-2 text-[13px] text-[var(--text)] outline-none transition focus:border-[var(--accent)] focus:ring-2 focus:ring-indigo-500/20";

export function Input({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={cn(BASE_CONTROL, className)} {...props} />;
}

export function Textarea({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cn(BASE_CONTROL, "resize-y", className)} {...props} />;
}

export function Select({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={cn(BASE_CONTROL, "cursor-pointer", className)} {...props} />;
}

export function AiAssistBanner({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <div className="rounded-xl border border-violet-200/80 dark:border-violet-500/30 bg-gradient-to-r from-violet-50/80 to-indigo-50/70 dark:from-violet-950/45 dark:to-indigo-950/40 p-3.5 space-y-2.5">
      <div className="flex items-center gap-1.5 text-xs font-semibold text-violet-800 dark:text-violet-300">
        <Sparkles className="w-3.5 h-3.5" />
        <span>{title}</span>
      </div>
      {children}
    </div>
  );
}
