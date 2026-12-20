import { Download, ExternalLink } from "lucide-react";
import type { FlowAuditIssue, FlowAuditReport, PrototypeExportResult } from "@/domain/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Field } from "@/components/ui/Field";
import { Modal } from "@/components/ui/Modal";

export { InspectArtboardModal } from "./ArtboardInspectModal";
export { ExtractInspectorModal } from "./ExtractModal";
export { SemanticInspectorModal } from "./SemanticInspectorModal";

export function AuditReportModal({
  open,
  report,
  onClose,
}: {
  open: boolean;
  report: FlowAuditReport;
  onClose: () => void;
}) {
  const renderList = (items: FlowAuditIssue[]) =>
    items.length === 0 ? (
      <div className="rounded-xl border border-dashed border-[var(--border-strong)] p-3 text-xs text-[var(--text-muted)]">
        未发现明显问题。
      </div>
    ) : (
      <div className="space-y-2">
        {items.map((it, i) => (
          <div key={i} className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3 space-y-1">
            <div className="flex items-center justify-between gap-2">
              <strong className="text-xs">
                {it.category} · {(it.affected_screens || []).join(" / ")}
              </strong>
              <Badge tone={it.severity === "high" ? "danger" : "warn"}>{it.severity}</Badge>
            </div>
            <p className="text-xs text-[var(--text-muted)]">{it.problem}</p>
            <p className="text-xs text-indigo-700">建议：{it.suggestion}</p>
          </div>
        ))}
      </div>
    );

  return (
    <Modal
      open={open}
      onOpenChange={(v) => !v && onClose()}
      title={`跨页一致性审计报告 · ${Number(report.overall_score || 0).toFixed(1)} / 10`}
      size="lg"
    >
      <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3.5 space-y-1">
        <div className="flex items-center justify-between">
          <strong className="text-sm">审计结论</strong>
          <Badge tone="ok">{Number(report.overall_score || 0).toFixed(1)} / 10</Badge>
        </div>
        <p className="text-xs text-[var(--text-muted)] leading-relaxed">{report.summary}</p>
      </div>
      <Field label="视觉与导航一致性问题">{renderList(report.visual_consistency_issues || [])}</Field>
      <Field label="跨页跳转与数据承接断层">{renderList(report.navigation_and_data_gaps || [])}</Field>
      <div className="flex justify-end pt-2 border-t border-[var(--border)]">
        <Button variant="primary" onClick={onClose}>关闭</Button>
      </div>
    </Modal>
  );
}

export function ExportDeliverableModal({
  open,
  result,
  onClose,
}: {
  open: boolean;
  result: PrototypeExportResult;
  onClose: () => void;
}) {
  return (
    <Modal open={open} onOpenChange={(v) => !v && onClose()} title="原型与设计规范交付包已生成">
      <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3.5 space-y-2">
        <div className="flex items-center justify-between">
          <strong className="text-xs">离线可点击原型 (HTML)</strong>
          <Badge tone="ok">{result.screen_count} 页 · {result.link_count} 热区</Badge>
        </div>
        <p className="text-xs text-[var(--text-muted)]">单文件内嵌全部画面与热区跳转逻辑，可直接发送给产品/研发双击体验。</p>
        <div className="flex gap-2">
          <a
            href={result.prototype_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 h-8 px-3 rounded-lg bg-[var(--accent)] text-white text-xs font-medium"
          >
            <ExternalLink className="w-3.5 h-3.5" />
            新标签打开预览
          </a>
          <a
            href={result.prototype_url}
            download="prototype.html"
            className="inline-flex items-center gap-1 h-8 px-3 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] text-xs font-medium"
          >
            <Download className="w-3.5 h-3.5" />
            下载 prototype.html
          </a>
        </div>
      </div>

      <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3.5 space-y-2">
        <strong className="text-xs">活设计系统规范、CSS Tokens &amp; 研发交付 (JSON)</strong>
        <div className="flex flex-wrap gap-2">
          {result.design_system_url && (
            <a
              href={result.design_system_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 h-8 px-3 rounded-lg bg-emerald-600 text-white text-xs font-medium"
            >
              <ExternalLink className="w-3.5 h-3.5" />
              设计系统规范页
            </a>
          )}
          <a
            href={result.tokens_css_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 h-8 px-3 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] text-xs font-medium"
          >
            design-tokens.css
          </a>
          {result.tokens_w3c_url && (
            <a
              href={result.tokens_w3c_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 h-8 px-3 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] text-xs font-medium"
            >
              tokens.w3c.json
            </a>
          )}
          {result.theme_tailwind_url && (
            <a
              href={result.theme_tailwind_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 h-8 px-3 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] text-xs font-medium"
            >
              theme.tailwind.css
            </a>
          )}
          {result.design_ir_ts_url && (
            <a
              href={result.design_ir_ts_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 h-8 px-3 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] text-xs font-medium"
            >
              design-ir.d.ts
            </a>
          )}
          <a
            href={result.handoff_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 h-8 px-3 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] text-xs font-medium"
          >
            handoff.json
          </a>
        </div>
      </div>

      <div className="flex justify-end pt-2 border-t border-[var(--border)]">
        <Button variant="primary" onClick={onClose}>完成</Button>
      </div>
    </Modal>
  );
}
