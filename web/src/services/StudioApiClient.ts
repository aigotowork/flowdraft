import type { OperationName, OperationPayloads } from "@/domain/operations.generated";
import type { Artboard, CatalogInfo } from "@/domain/types";

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly code?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/**
 * Typed OOP gateway client for FlowDraft Workbench HTTP API.
 */
export class StudioApiClient {
  constructor(private readonly baseUrl = "") {}

  async getCatalog(): Promise<CatalogInfo> {
    const res = await fetch(`${this.baseUrl}/api/catalog`);
    if (!res.ok) throw new ApiError(`Failed to load catalog (${res.status})`, res.status);
    return res.json() as Promise<CatalogInfo>;
  }

  /** Typed invocation: the payload is checked against the operation's generated JSON-Schema contract. */
  invoke<K extends OperationName>(operation: K, payload?: OperationPayloads[K]): Promise<Record<string, unknown>>;
  invoke<T = Record<string, unknown>>(operation: OperationName, payload?: OperationPayloads[OperationName]): Promise<T>;
  async invoke<T = Record<string, unknown>>(
    operation: OperationName,
    payload: OperationPayloads[OperationName] = {} as OperationPayloads[OperationName],
  ): Promise<T> {
    const res = await fetch(`${this.baseUrl}/api/${encodeURIComponent(operation)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const body = (await res.json().catch(() => ({}))) as {
      message?: string;
      error?: string;
      details?: Array<{ loc?: Array<string | number>; msg?: string }>;
    };
    if (!res.ok) {
      const detail = body.details?.map((d) => `${(d.loc || []).join(".")}: ${d.msg}`).join("; ");
      throw new ApiError(detail || body.message || body.error || `HTTP ${res.status}`, res.status, body.error);
    }
    return body as T;
  }

  async uploadReference(projectId: string, file: File): Promise<Artboard> {
    const url = `${this.baseUrl}/api/upload?project=${encodeURIComponent(projectId)}&filename=${encodeURIComponent(file.name)}`;
    const res = await fetch(url, {
      method: "POST",
      body: await file.arrayBuffer(),
    });
    const body = (await res.json().catch(() => ({}))) as { message?: string };
    if (!res.ok) {
      throw new ApiError(body.message || "参考图上传失败", res.status);
    }
    return body as unknown as Artboard;
  }
}

export const studioApi = new StudioApiClient();
