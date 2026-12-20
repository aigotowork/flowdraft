import type { AgentStreamEvent } from "@/domain/types";

export interface StreamChatParams {
  message: string;
  session?: string | null;
  project?: string | null;
  selected_artboards?: string[];
  stage?: string | null;
  max_turns?: number;
}

/**
 * OOP SSE client for /api/agent.stream (OpenAI Agents SDK Runner.run_streamed).
 */
export class CopilotStreamClient {
  constructor(private readonly baseUrl = "") {}

  async stream(
    params: StreamChatParams,
    onEvent: (event: AgentStreamEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const res = await fetch(`${this.baseUrl}/api/agent.stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
      signal,
    });
    if (!res.ok || !res.body) {
      throw new Error(`Copilot 流式连接失败 (HTTP ${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const chunks = buffer.split("\n\n");
      buffer = chunks.pop() || "";
      for (const chunk of chunks) {
        const dataLine = chunk.split("\n").find((line) => line.startsWith("data: "));
        if (!dataLine) continue;
        try {
          const parsed = JSON.parse(dataLine.slice(6)) as AgentStreamEvent;
          onEvent(parsed);
        } catch {
          // ignore malformed keepalive chunk
        }
      }
    }
  }
}

export const copilotStream = new CopilotStreamClient();
