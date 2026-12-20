import { Download } from "lucide-react";
import { KIND_META, artboardImageUrl } from "@/domain/constants";
import type { Artboard } from "@/domain/types";
import { Button } from "@/components/ui/Button";
import { Field, Input } from "@/components/ui/Field";
import { Modal } from "@/components/ui/Modal";

export function InspectArtboardModal({
  open,
  board,
  onClose,
}: {
  open: boolean;
  board: Artboard;
  onClose: () => void;
}) {
  return (
    <Modal open={open} onOpenChange={(v) => !v && onClose()} title={`画板详情与元数据 · ${board.name}`} size="lg">
      <div className="grid grid-cols-2 gap-3">
        <Field label="类型">
          <Input value={KIND_META[board.kind]?.label || board.kind} readOnly />
        </Field>
        <Field label="尺寸 / 画幅">
          <Input value={`${board.width}×${board.height} (${board.aspect_ratio})`} readOnly />
        </Field>
      </div>
      <Field label="底层编译 Prompt 快照">
        <pre className="rounded-xl bg-slate-900 text-slate-100 p-3 text-[11.5px] max-h-48 overflow-auto whitespace-pre-wrap">
          {board.prompt}
        </pre>
      </Field>
      {board.semantic && (
        <Field label="结构化语义元数据 (ArtboardSemantic)">
          <pre className="rounded-xl bg-slate-900 text-slate-100 p-3 text-[11.5px] max-h-56 overflow-auto whitespace-pre-wrap">
            {JSON.stringify(board.semantic, null, 2)}
          </pre>
        </Field>
      )}
      <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
        <a
          href={artboardImageUrl(board.id)}
          download={`${board.name}.png`}
          className="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-[10px] border border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[13px] font-medium text-[var(--text)] hover:bg-[var(--bg-hover)]"
        >
          <Download className="w-3.5 h-3.5" />
          下载原图 PNG
        </a>
        <Button variant="primary" onClick={onClose}>关闭</Button>
      </div>
    </Modal>
  );
}
