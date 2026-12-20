import { X } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { artboardImageUrl } from "@/domain/constants";
import type { Artboard, BoundingBox } from "@/domain/types";
import { Button } from "@/components/ui/Button";
import { Field, Select } from "@/components/ui/Field";
import { Modal } from "@/components/ui/Modal";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";

export function ExtractInspectorModal({
  open,
  board,
  onClose,
}: {
  open: boolean;
  board: Artboard;
  onClose: () => void;
}) {
  const { setBusy, loadSnapshot, setVaultOpen } = useStudioStore();
  const defaultTarget = board.kind === "flow_sheet" || board.kind === "explore_sheet" ? "artboards" : "assets";
  const [tolerance, setTolerance] = useState(24);
  const [target, setTarget] = useState<"artboards" | "assets">(defaultTarget);
  const [removeBg, setRemoveBg] = useState(defaultTarget === "assets");
  const [boxes, setBoxes] = useState<BoundingBox[]>([]);
  const [dims, setDims] = useState({ w: board.width, h: board.height });

  const runDetect = async (tol: number) => {
    try {
      const res = await studioApi.invoke<{ boxes: BoundingBox[]; width?: number; height?: number }>(
        "studio.detect",
        { artboard: board.id, tolerance: tol },
      );
      setBoxes(res.boxes || []);
      if (res.width && res.height) setDims({ w: res.width, h: res.height });
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  useEffect(() => {
    if (open) void runDetect(24);
  }, [open, board.id]);

  const handleExtract = async () => {
    if (!boxes.length) {
      toast.error("没有可提取的区域");
      return;
    }
    try {
      onClose();
      setBusy("正在裁切并入库...");
      await studioApi.invoke("studio.extract", { artboard: board.id, target, boxes, remove_bg: removeBg });
      await loadSnapshot();
      if (target === "assets") setVaultOpen(true);
      toast.success(`已成功提取 ${boxes.length} 项`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <Modal open={open} onOpenChange={(v) => !v && onClose()} title={`智能视觉切割 · ${board.name}`} size="lg">
      <div className="rounded-xl bg-[var(--bg-subtle)] border border-[var(--border)] p-3 flex justify-center">
        <div className="relative inline-block">
          <img src={artboardImageUrl(board.id)} alt={board.name} className="block max-h-[340px] w-auto rounded" />
          {boxes.map((b, i) => (
            <div
              key={i}
              style={{
                left: `${(b.x / Math.max(1, dims.w)) * 100}%`,
                top: `${(b.y / Math.max(1, dims.h)) * 100}%`,
                width: `${(b.width / Math.max(1, dims.w)) * 100}%`,
                height: `${(b.height / Math.max(1, dims.h)) * 100}%`,
              }}
              className="absolute border-2 border-indigo-600 bg-indigo-500/12 pointer-events-none"
            >
              <span className="absolute -top-5 left-0 px-1.5 py-0.5 rounded bg-indigo-600 text-white text-[10px] whitespace-nowrap">
                {b.name}
              </span>
            </div>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3">
        <Field label={`背景色容差 (${tolerance})`}>
          <input
            type="range"
            min={6}
            max={70}
            value={tolerance}
            onChange={(e) => {
              const v = Number(e.target.value);
              setTolerance(v);
              void runDetect(v);
            }}
            className="w-full accent-indigo-600"
          />
        </Field>
        <Field label="切割目标">
          <Select value={target} onChange={(e) => setTarget(e.target.value as "artboards" | "assets")}>
            <option value="artboards">切割为独立页面画板</option>
            <option value="assets">切割为独立素材入库</option>
          </Select>
        </Field>
      </div>

      <label className="flex items-center gap-2 text-xs text-[var(--text-muted)] cursor-pointer">
        <input type="checkbox" checked={removeBg} onChange={(e) => setRemoveBg(e.target.checked)} className="accent-indigo-600" />
        提取后自动执行本地去背（透明 PNG）
      </label>

      <Field label={`已检测区域 (${boxes.length}，可改名或移除)`}>
        <div className="flex flex-wrap gap-2">
          {boxes.map((b, i) => (
            <span key={i} className="inline-flex items-center gap-1.5 px-2 py-1 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-elevated)] text-xs">
              <input
                value={b.name}
                onChange={(e) =>
                  setBoxes((prev) => prev.map((it, idx) => (idx === i ? { ...it, name: e.target.value } : it)))
                }
                className="w-24 bg-transparent outline-none font-medium"
              />
              <span className="text-[10.5px] text-[var(--text-dim)]">{b.width}×{b.height}</span>
              <button
                type="button"
                onClick={() => setBoxes((prev) => prev.filter((_, idx) => idx !== i))}
                className="text-slate-400 hover:text-red-600 cursor-pointer"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </span>
          ))}
        </div>
      </Field>

      <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
        <Button variant="ghost" onClick={onClose}>取消</Button>
        <Button variant="primary" onClick={() => void handleExtract()}>确认提取 ({boxes.length} 项)</Button>
      </div>
    </Modal>
  );
}
