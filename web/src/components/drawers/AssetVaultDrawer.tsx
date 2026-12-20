import { Download, Grid, Package, Wand2, X } from "lucide-react";
import { toast } from "sonner";
import { assetImageUrl } from "@/domain/constants";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";

export function AssetVaultDrawer() {
  const { projectId, snapshot, vaultOpen, setVaultOpen, setBusy, loadSnapshot } = useStudioStore();
  const assets = snapshot?.assets ?? [];

  const handleRemat = async (assetId: string) => {
    try {
      setBusy("正在重新去背...");
      await studioApi.invoke("studio.matting", { asset: assetId, tolerance: 32 });
      await loadSnapshot();
      toast.success("去背已更新");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleExport = async (format: "bundle" | "sprite") => {
    if (!projectId) return;
    try {
      setBusy(format === "bundle" ? "正在打包透明 PNG ZIP..." : "正在生成精灵图集...");
      const res = await studioApi.invoke<{ download_url: string; count?: number; frames?: unknown[] }>(
        "studio.export",
        { project: projectId, format },
      );
      window.open(res.download_url, "_blank");
      toast.success(
        format === "bundle"
          ? `已导出 ${res.count ?? assets.length} 个素材 ZIP 包`
          : `精灵图集已生成 (${res.frames?.length ?? 0} 帧)`,
      );
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <aside
      aria-hidden={!vaultOpen}
      aria-label="素材库与交付导出"
      data-testid="asset-vault-drawer"
      className={cn(
        "fixed top-[74px] right-3.5 bottom-4 w-[390px] max-w-[92vw] z-45 flex flex-col max-sm:top-[68px] max-sm:inset-x-2 max-sm:bottom-2 max-sm:w-auto max-sm:max-w-none max-sm:translate-x-0",
        "bg-[var(--bg-panel-solid)] border border-[var(--border-strong)] rounded-2xl shadow-[var(--shadow-float)]",
        "transition-transform duration-200 ease-out",
        vaultOpen ? "translate-x-0" : "translate-x-[430px] pointer-events-none",
        !vaultOpen && "max-sm:invisible",
        !vaultOpen && "max-sm:invisible",
      )}
    >
      <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--border)]">
        <div>
          <h2 className="text-[14px] font-semibold text-[var(--text)]">素材库 & 交付导出</h2>
          <p className="text-[11px] text-[var(--text-dim)] mt-0.5">自动切割与去背后的透明 PNG 素材</p>
        </div>
        <Button variant="ghost" size="icon" onClick={() => setVaultOpen(false)}>
          <X className="w-4 h-4" />
        </Button>
      </div>

      <div className="flex items-center gap-2 px-3.5 py-2.5 border-b border-[var(--border)] bg-[var(--bg-elevated)]">
        <Button variant="primary" size="sm" disabled={!assets.length} onClick={() => void handleExport("bundle")}>
          <Package className="w-3.5 h-3.5" />
          打包透明 PNG (ZIP)
        </Button>
        <Button variant="secondary" size="sm" disabled={!assets.length} onClick={() => void handleExport("sprite")}>
          <Grid className="w-3.5 h-3.5" />
          精灵图集
        </Button>
      </div>

      <div className="flex-1 overflow-y-auto p-3.5 grid grid-cols-2 gap-3 content-start">
        {assets.length === 0 ? (
          <div className="col-span-2 text-center py-10 text-xs text-[var(--text-muted)]">
            暂无提取素材。
            <br />
            点击底部「素材 / 教学图」或在画板上执行切割。
          </div>
        ) : (
          assets.map((a) => {
            const url = assetImageUrl(a.id, true, a.transparent_path || a.raw_path);
            return (
              <div
                key={a.id}
                className="rounded-xl border border-[var(--border)] bg-[var(--bg-panel-solid)] overflow-hidden flex flex-col"
              >
                <div className="h-28 p-2 flex items-center justify-center checkerboard-bg">
                  <img src={url} alt={a.name} className="max-h-full max-w-full object-contain" />
                </div>
                <div className="p-2.5 space-y-1.5 border-t border-[var(--border)]">
                  <div className="text-xs font-semibold text-[var(--text)] truncate" title={a.name}>
                    {a.name}
                  </div>
                  <div className="flex items-center justify-between text-[10.5px] text-[var(--text-dim)]">
                    <span>
                      {a.width}×{a.height}
                    </span>
                    <span>{a.transparent_path ? "透明 PNG" : "原图"}</span>
                  </div>
                  <div className="flex items-center gap-1 pt-0.5">
                    <button
                      type="button"
                      onClick={() => void handleRemat(a.id)}
                      className="flex-1 h-6 inline-flex items-center justify-center gap-1 rounded-md border border-[var(--border)] bg-[var(--bg-elevated)] text-[11px] text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer"
                    >
                      <Wand2 className="w-3 h-3" />
                      重抠
                    </button>
                    <a
                      href={url}
                      download={`${a.name}.png`}
                      className="flex-1 h-6 inline-flex items-center justify-center gap-1 rounded-md border border-[var(--border)] bg-[var(--bg-elevated)] text-[11px] text-[var(--text-muted)] hover:text-[var(--text)]"
                    >
                      <Download className="w-3 h-3" />
                      下载
                    </a>
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
}
