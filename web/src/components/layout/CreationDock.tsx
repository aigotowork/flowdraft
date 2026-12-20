import { Component, LayoutTemplate, Palette, Shapes, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { cn } from "@/lib/cn";
import { useStudioStore } from "@/store/studioStore";

export function CreationDock() {
  const { projectId, snapshot, selectedIds, copilotOpen, setModal, setCopilotOpen } = useStudioStore();
  const activeStyle = snapshot?.styles.find((s) => s.id === snapshot.project.active_style_id) ?? null;

  // Prototype / system / assets inherit the active StyleDNA; without one, guide to the style gate.
  const requireStyle = (open: () => void) => {
    if (activeStyle) {
      open();
      return;
    }
    setModal({ type: "readiness" });
    toast("尚未锚定风格 DNA", {
      description: "先完成探索并锚定，后续生成的原型、系统与素材才会保持统一视觉。",
    });
  };

  const ensureProject = (cb: () => void) => {
    if (!projectId) {
      setModal({ type: "create-project" });
      return;
    }
    cb();
  };

  return (
    <footer aria-label="创建工具" data-testid="creation-dock" className="fixed bottom-4 left-1/2 -translate-x-1/2 z-40 flex w-max max-w-[calc(100vw-1rem)] items-center gap-1 overflow-x-auto px-2 py-1.5 rounded-2xl bg-[var(--bg-panel)] backdrop-blur-xl border border-[var(--border)] shadow-[var(--shadow-float)] max-sm:bottom-[max(0.5rem,env(safe-area-inset-bottom))]">
      <button
        type="button"
        aria-label="4K 方向探索"
        onClick={() => ensureProject(() => setModal({ type: "explore" }))}
        className="flex shrink-0 items-center gap-1.5 h-9 px-3 rounded-xl text-[13px] font-medium text-[var(--text)] hover:bg-[var(--bg-hover)] transition cursor-pointer max-sm:px-2.5"
      >
        <Palette className="w-4 h-4 text-indigo-600" />
        <span className="max-sm:hidden">4K 方向探索</span>
      </button>
      <button
        type="button"
        aria-label="4K 多画板原型"
        onClick={() => ensureProject(() => requireStyle(() => setModal({ type: "prototype" })))}
        className="flex shrink-0 items-center gap-1.5 h-9 px-3 rounded-xl text-[13px] font-medium text-[var(--text)] hover:bg-[var(--bg-hover)] transition cursor-pointer max-sm:px-2.5"
      >
        <LayoutTemplate className="w-4 h-4 text-blue-600" />
        <span className="max-sm:hidden">4K 多画板原型</span>
      </button>
      <button
        type="button"
        aria-label="设计系统"
        onClick={() =>
          ensureProject(() =>
            requireStyle(() => setModal({ type: "system", referenceArtboardIds: selectedIds.slice(0, 4) })),
          )
        }
        className="flex shrink-0 items-center gap-1.5 h-9 px-3 rounded-xl text-[13px] font-medium text-[var(--text)] hover:bg-[var(--bg-hover)] transition cursor-pointer max-sm:px-2.5"
      >
        <Component className="w-4 h-4 text-emerald-600" />
        <span className="max-sm:hidden">设计系统</span>
      </button>
      <button
        type="button"
        aria-label="素材与教学图"
        onClick={() => ensureProject(() => requireStyle(() => setModal({ type: "assets" })))}
        className="flex shrink-0 items-center gap-1.5 h-9 px-3 rounded-xl text-[13px] font-medium text-[var(--text)] hover:bg-[var(--bg-hover)] transition cursor-pointer max-sm:px-2.5"
      >
        <Shapes className="w-4 h-4 text-amber-600" />
        <span className="max-sm:hidden">素材 / 教学图</span>
      </button>

      <div className="hidden sm:block w-px h-5 bg-[var(--border-strong)] mx-1" />

      <button
        type="button"
        title="打开 AI Design Copilot (⌘K)"
        aria-label="Copilot 助手"
        onClick={() => setCopilotOpen(!copilotOpen)}
        className={cn(
          "flex shrink-0 items-center gap-1.5 h-9 px-3.5 rounded-xl text-[13px] font-semibold border transition cursor-pointer max-sm:px-2.5",
          copilotOpen
            ? "bg-indigo-600 text-white border-transparent shadow-sm"
            : "bg-violet-50/90 text-violet-700 border-violet-200/80 hover:bg-violet-100/80",
        )}
      >
        <Sparkles className="w-4 h-4" />
        <span className="max-sm:hidden">Copilot 助手</span>
        <kbd className={cn(
            "max-sm:hidden ml-0.5 text-[10px] px-1.5 py-0.5 rounded font-mono",
            copilotOpen ? "bg-white/20 text-white" : "bg-[var(--bg-panel-solid)] text-violet-600 border border-violet-200",
          )}
        >
          ⌘K
        </kbd>
      </button>
    </footer>
  );
}
