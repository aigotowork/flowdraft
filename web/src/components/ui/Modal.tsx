import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface ModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  subtitle?: string;
  size?: "md" | "lg" | "xl";
  children: ReactNode;
}

const SIZE_CLASS = {
  md: "max-w-[540px]",
  lg: "max-w-[780px]",
  xl: "max-w-[980px]",
};

export function Modal({ open, onOpenChange, title, subtitle, size = "md", children }: ModalProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-[var(--bg-overlay)] backdrop-blur-[3px] animate-in fade-in duration-150" />
        <Dialog.Content
          className={cn(
            "fixed left-1/2 top-1/2 z-50 -translate-x-1/2 -translate-y-1/2 w-[92vw] max-h-[88vh] flex flex-col",
            "bg-[var(--bg-panel-solid)] border border-[var(--border-strong)] rounded-2xl shadow-[var(--shadow-float)] outline-none",
            SIZE_CLASS[size],
          )}
        >
          <div className="flex items-start justify-between gap-3 px-5 py-4 border-b border-[var(--border)]">
            <div className="min-w-0">
              <Dialog.Title className="text-[15px] font-semibold text-[var(--text)] truncate">
                {title}
              </Dialog.Title>
              {subtitle && (
                <Dialog.Description className="text-xs text-[var(--text-dim)] mt-0.5">
                  {subtitle}
                </Dialog.Description>
              )}
            </div>
            <Dialog.Close asChild>
              <button
                type="button"
                aria-label="关闭"
                className="h-7 w-7 inline-flex items-center justify-center rounded-lg text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text)] cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </Dialog.Close>
          </div>
          <div className="p-5 overflow-y-auto space-y-4 select-text">{children}</div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
