import {
  AlertCircle,
  CheckCircle2,
  CornerDownLeft,
  Crosshair,
  Loader2,
  Plus,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { ToolReceipt } from "@/domain/types";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { useStudioStore } from "@/store/studioStore";

interface ProducedBoardRef {
  id: string;
  name: string;
}

function extractBoardRefs(receipts: ToolReceipt[]): ProducedBoardRef[] {
  const seen = new Set<string>();
  const out: ProducedBoardRef[] = [];
  const add = (list: unknown) => {
    if (!Array.isArray(list)) return;
    for (const item of list) {
      if (item && typeof item === "object" && "id" in item && "name" in item) {
        const id = String((item as { id: unknown }).id);
        const name = String((item as { name: unknown }).name);
        if (id && !seen.has(id)) {
          seen.add(id);
          out.push({ id, name });
        }
      }
    }
  };
  for (const r of receipts) {
    const res = r.result;
    if (!res) continue;
    add(res.extracted_artboards);
    add(res.artboards);
    const ex = res.execution as Record<string, unknown> | undefined;
    if (ex) {
      add(ex.extracted_artboards);
      add(ex.artboards);
    }
  }
  return out.slice(0, 8);
}

export function CopilotDrawer() {
  const [input, setInput] = useState("");
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const {
    snapshot,
    selectedIds,
    copilotOpen,
    setCopilotOpen,
    copilotSessions,
    copilotSessionId,
    copilotMessages,
    copilotBusy,
    selectCopilotSession,
    createCopilotSession,
    deleteCopilotSession,
    sendCopilotMessage,
    focusArtboard,
  } = useStudioStore();

  const selectedNames = useMemo(() => {
    const byId = new Map((snapshot?.artboards ?? []).map((b) => [b.id, b.name]));
    return selectedIds.map((id) => byId.get(id)).filter((n): n is string => Boolean(n));
  }, [snapshot?.artboards, selectedIds]);

  const quickPrompts = useMemo(() => {
    if (selectedNames.length >= 2) {
      return [
        "看图审计选中页面的跨页一致性与数据断层",
        "把选中页面统一转成夜间深色模式并整理画布",
        "参考选中页面继续补全下一个核心流程页",
      ];
    }
    if (selectedNames.length === 1) {
      return [
        `亲自看图评审「${selectedNames[0]}」的视觉与可用性`,
        `为「${selectedNames[0]}」扩展空状态与加载骨架态`,
        "把当前页设为页面主版本并整理画布",
      ];
    }
    return [
      "查看当前项目进度并给出下一步设计建议",
      "梳理完整站点地图并补全未设计的核心页面",
      "整理画布布局并导出离线可点击原型",
    ];
  }, [selectedNames]);

  useEffect(() => {
    if (copilotOpen) {
      setTimeout(() => inputRef.current?.focus(), 140);
    }
  }, [copilotOpen]);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [copilotMessages]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || copilotBusy) return;
    const text = input;
    setInput("");
    void sendCopilotMessage(text);
  };

  const projName = snapshot?.project.name ?? "全局工作区";
  const ctxLabel = selectedNames.length
    ? `${projName} · 已选 ${selectedNames.length} 页 (${selectedNames.slice(0, 2).join(", ")}${selectedNames.length > 2 ? "..." : ""})`
    : `${projName} · 按需自主拉取上下文`;

  return (
    <aside
      aria-hidden={!copilotOpen}
      aria-label="AI Design Copilot"
      data-testid="copilot-drawer"
      className={cn(
        "fixed top-[74px] right-3.5 bottom-4 w-[420px] max-w-[92vw] z-45 flex flex-col max-sm:top-[68px] max-sm:inset-x-2 max-sm:bottom-2 max-sm:w-auto max-sm:max-w-none max-sm:translate-x-0",
        "bg-[var(--bg-panel-solid)] border border-violet-200/90 rounded-2xl shadow-[var(--shadow-float)]",
        "transition-transform duration-200 ease-out",
        copilotOpen ? "translate-x-0" : "translate-x-[460px] pointer-events-none",
        !copilotOpen && "max-sm:invisible",
        !copilotOpen && "max-sm:invisible",
      )}
    >
      {/* Header */}
      <div className="flex items-center justify-between gap-2 px-4 py-3 border-b border-[var(--border)]">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <Sparkles className="w-4 h-4 text-violet-600 shrink-0" />
            <h2 className="text-[14px] font-semibold text-[var(--text)] truncate">Design Copilot</h2>
            <span className="px-1.5 py-0.5 rounded bg-violet-50 text-violet-700 text-[10px] font-semibold">
              Agents SDK
            </span>
          </div>
          <p className="text-[11px] text-[var(--text-dim)] truncate mt-0.5">{ctxLabel}</p>
        </div>
        <Button variant="ghost" size="icon" onClick={() => setCopilotOpen(false)} aria-label="关闭">
          <X className="w-4 h-4" />
        </Button>
      </div>

      {/* Persistent Session Bar */}
      <div className="flex items-center gap-1.5 px-3.5 py-2 border-b border-[var(--border)] bg-[var(--bg-elevated)]">
        <select
          aria-label="切换设计会话"
          value={copilotSessionId ?? ""}
          onChange={(e) => void selectCopilotSession(e.target.value || null)}
          className="flex-1 min-w-0 h-7 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] px-2 text-xs text-[var(--text)] outline-none focus:border-violet-500 cursor-pointer"
        >
          {copilotSessions.length === 0 ? (
            <option value="">新会话（发送后自动持久化）</option>
          ) : (
            copilotSessions.map((s) => (
              <option key={s.id} value={s.id}>
                {s.title}
              </option>
            ))
          )}
        </select>
        <Button variant="ghost" size="sm" className="h-7 px-2" onClick={() => void createCopilotSession()}>
          <Plus className="w-3.5 h-3.5" />
          新会话
        </Button>
        <Button
          variant="ghost"
          size="icon"
          className="h-7 w-7 text-[var(--text-dim)] hover:text-red-600"
          title="删除当前会话"
          disabled={!copilotSessionId}
          onClick={() => void deleteCopilotSession()}
        >
          <Trash2 className="w-3.5 h-3.5" />
        </Button>
      </div>

      {/* Messages Stream */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-3.5 space-y-3 select-text">
        {copilotMessages.map((msg) => {
          const boardRefs = msg.role === "assistant" ? extractBoardRefs(msg.receipts) : [];
          return (
            <div
              key={msg.id}
              className={cn(
                "rounded-2xl px-3.5 py-2.5 max-w-[94%]",
                msg.role === "user"
                  ? "ml-auto bg-[var(--accent)] text-white rounded-br-sm text-[13px] leading-relaxed"
                  : "mr-auto bg-[var(--bg-elevated)] border border-[var(--border)] text-[var(--text)] rounded-bl-sm",
              )}
            >
              {/* Tool execution trace pills */}
              {(msg.receipts.length > 0 || msg.activeTool) && (
                <div className="flex flex-wrap gap-1.5 mb-2">
                  {msg.receipts.map((r, i) => (
                    <span
                      key={`${r.operation}_${i}`}
                      title={r.error || JSON.stringify(r.arguments)}
                      className={cn(
                        "inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold",
                        r.ok ? "bg-emerald-500/12 text-emerald-800" : "bg-red-500/12 text-red-700",
                      )}
                    >
                      {r.ok ? <CheckCircle2 className="w-3 h-3" /> : <AlertCircle className="w-3 h-3" />}
                      {r.operation}
                    </span>
                  ))}
                  {msg.activeTool && (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-violet-500/12 text-violet-700">
                      <Loader2 className="w-3 h-3 animate-spin" />
                      {msg.activeTool}
                    </span>
                  )}
                </div>
              )}

              {/* Message Body */}
              {msg.role === "user" ? (
                <div className="whitespace-pre-wrap">{msg.content}</div>
              ) : msg.content ? (
                <div className="copilot-md">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.content}</ReactMarkdown>
                </div>
              ) : msg.streaming ? (
                <div className="flex items-center gap-1.5 text-xs text-[var(--text-dim)]">
                  <Loader2 className="w-3.5 h-3.5 animate-spin text-violet-600" />
                  <span>正在自主拉取上下文与思考...</span>
                </div>
              ) : null}

              {/* Clickable produced artboard chips */}
              {boardRefs.length > 0 && (
                <div className="flex flex-wrap gap-1.5 mt-2.5 pt-2 border-t border-[var(--border)]">
                  {boardRefs.map((b) => (
                    <button
                      key={b.id}
                      type="button"
                      onClick={() => focusArtboard(b.id)}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[var(--bg-panel-solid)] border border-indigo-200 text-[11px] font-medium text-indigo-700 hover:bg-indigo-50 cursor-pointer"
                    >
                      <Crosshair className="w-3 h-3" />
                      定位「{b.name}」
                    </button>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Context-Aware Quick Chips */}
      <div className="px-3.5 py-2 border-t border-[var(--border)] bg-[var(--bg-elevated)] flex flex-wrap gap-1.5">
        {quickPrompts.map((p) => (
          <button
            key={p}
            type="button"
            disabled={copilotBusy}
            onClick={() => void sendCopilotMessage(p)}
            className="text-[11.5px] px-2.5 py-1 rounded-full bg-[var(--bg-panel-solid)] border border-[var(--border-strong)] text-[var(--text-muted)] hover:border-violet-400 hover:text-violet-700 transition cursor-pointer disabled:opacity-50"
          >
            {p}
          </button>
        ))}
      </div>

      {/* Input Bar */}
      <form onSubmit={handleSubmit} className="flex items-center gap-2 p-3 border-t border-[var(--border)]">
        <input
          ref={inputRef}
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="直接下达设计指令，Agent 会按需看图并执行..."
          autoComplete="off"
          className="flex-1 h-9 rounded-xl border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] px-3 text-[13px] text-[var(--text)] outline-none focus:border-violet-500 focus:ring-2 focus:ring-violet-500/15"
        />
        <Button type="submit" variant="ai" size="sm" className="h-9 px-3" disabled={copilotBusy || !input.trim()}>
          {copilotBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CornerDownLeft className="w-3.5 h-3.5" />}
          发送
        </Button>
      </form>
    </aside>
  );
}
