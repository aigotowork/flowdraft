import { Loader2 } from "lucide-react";
import { useEffect } from "react";
import { Toaster } from "sonner";
import { ContextBar } from "@/components/canvas/ContextBar";
import { InfiniteCanvas } from "@/components/canvas/InfiniteCanvas";
import { AssetVaultDrawer } from "@/components/drawers/AssetVaultDrawer";
import { CopilotDrawer } from "@/components/drawers/CopilotDrawer";
import { SiteMapDrawer } from "@/components/drawers/SiteMapDrawer";
import { CreationDock } from "@/components/layout/CreationDock";
import { JobProgressBar } from "@/components/layout/JobProgressBar";
import { TopBar } from "@/components/layout/TopBar";
import { ModalHost } from "@/components/modals/ModalHost";
import { PrototypePlayer } from "@/components/player/PrototypePlayer";
import { useStudioStore } from "@/store/studioStore";

export function App() {
  const { boot, busyLabel, resolvedTheme, syncSystemTheme } = useStudioStore();

  useEffect(() => {
    void boot();
  }, [boot]);

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => syncSystemTheme();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [syncSystemTheme]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        const s = useStudioStore.getState();
        s.setCopilotOpen(!s.copilotOpen);
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key === ",") {
        e.preventDefault();
        const s = useStudioStore.getState();
        s.setModal(s.modal?.type === "settings" ? null : { type: "settings" });
        return;
      }
      if (e.key === "Escape") {
        const s = useStudioStore.getState();
        if (s.modal) s.setModal(null);
        else if (s.proto.open) s.closePrototypePlayer();
        else if (s.copilotOpen) s.setCopilotOpen(false);
        else if (s.vaultOpen) s.setVaultOpen(false);
        else if (s.sitemapOpen) s.setSitemapOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  return (
    <div className="relative w-screen h-screen overflow-hidden" data-testid="flowdraft-studio">
      <TopBar />
      <SiteMapDrawer />
      <InfiniteCanvas />
      <ContextBar />
      <CreationDock />
      <JobProgressBar />
      <CopilotDrawer />
      <AssetVaultDrawer />
      <ModalHost />
      <PrototypePlayer />

      {busyLabel && (
        <div className="fixed bottom-20 left-1/2 -translate-x-1/2 z-50 flex items-center gap-2 px-4 py-2 rounded-full bg-slate-900/92 text-white text-xs font-medium shadow-xl backdrop-blur-md">
          <Loader2 className="w-3.5 h-3.5 animate-spin text-indigo-400" />
          <span>{busyLabel}</span>
        </div>
      )}

      <Toaster position="bottom-right" theme={resolvedTheme} richColors closeButton />
    </div>
  );
}
