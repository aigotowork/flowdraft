// AUTO-GENERATED from FastAPI OpenAPI via `flowdraft codegen`. Do not edit by hand.
import type { paths } from "./openapi.generated";

type JsonRequestBody<P extends keyof paths> = paths[P] extends {
  post: { requestBody?: infer RB };
}
  ? NonNullable<RB> extends { content: { "application/json": infer T } }
    ? [NonNullable<T>] extends [Record<string, never>]
      ? Record<string, unknown>
      : NonNullable<T>
    : Record<string, unknown>
  : Record<string, unknown>;

export type OperationName = "project.create" | "project.list" | "project.snapshot" | "project.summary" | "studio.explore" | "studio.anchor" | "studio.accept_style" | "studio.prototype" | "studio.iterate" | "studio.feedback" | "studio.system" | "studio.assets" | "studio.detect" | "studio.extract" | "studio.matting" | "studio.export" | "artboard.update" | "artboard.import" | "studio.playbook" | "job.get" | "job.poll" | "job.retry" | "job.cancel" | "ai.plan_product" | "ai.plan_explore" | "ai.plan_prototype" | "ai.plan_iterate" | "ai.plan_assets" | "ai.analyze_artboard" | "ai.analyze_style" | "prototype.link_upsert" | "prototype.link_delete" | "prototype.link_resolve" | "prototype.flow" | "prototype.export" | "ai.plan_sitemap" | "ai.plan_states" | "studio.layout" | "page.upsert" | "page.adopt" | "page.list" | "flow.upsert" | "flow.list" | "flow.delete" | "design.lint" | "design.stale_nodes" | "design.recompile_stale" | "design.resolve_critiques" | "block.upsert" | "block.list" | "block.delete" | "review.record" | "review.list" | "review.resolve" | "review.verify_implementation" | "snapshot.create" | "snapshot.list" | "snapshot.diff" | "snapshot.restore" | "ai.audit_flow" | "studio.batch_transform" | "artboard.batch" | "agent.session_create" | "agent.session_list" | "agent.session_get" | "agent.session_delete" | "agent.chat" | "config.get" | "config.update" | "config.reset" | "config.test";

export const OPERATION_NAMES: readonly OperationName[] = [
  "project.create",
  "project.list",
  "project.snapshot",
  "project.summary",
  "studio.explore",
  "studio.anchor",
  "studio.accept_style",
  "studio.prototype",
  "studio.iterate",
  "studio.feedback",
  "studio.system",
  "studio.assets",
  "studio.detect",
  "studio.extract",
  "studio.matting",
  "studio.export",
  "artboard.update",
  "artboard.import",
  "studio.playbook",
  "job.get",
  "job.poll",
  "job.retry",
  "job.cancel",
  "ai.plan_product",
  "ai.plan_explore",
  "ai.plan_prototype",
  "ai.plan_iterate",
  "ai.plan_assets",
  "ai.analyze_artboard",
  "ai.analyze_style",
  "prototype.link_upsert",
  "prototype.link_delete",
  "prototype.link_resolve",
  "prototype.flow",
  "prototype.export",
  "ai.plan_sitemap",
  "ai.plan_states",
  "studio.layout",
  "page.upsert",
  "page.adopt",
  "page.list",
  "flow.upsert",
  "flow.list",
  "flow.delete",
  "design.lint",
  "design.stale_nodes",
  "design.recompile_stale",
  "design.resolve_critiques",
  "block.upsert",
  "block.list",
  "block.delete",
  "review.record",
  "review.list",
  "review.resolve",
  "review.verify_implementation",
  "snapshot.create",
  "snapshot.list",
  "snapshot.diff",
  "snapshot.restore",
  "ai.audit_flow",
  "studio.batch_transform",
  "artboard.batch",
  "agent.session_create",
  "agent.session_list",
  "agent.session_get",
  "agent.session_delete",
  "agent.chat",
  "config.get",
  "config.update",
  "config.reset",
  "config.test",
];

export const OPERATION_GROUPS = {
  project: ["project.create", "project.list", "project.snapshot", "project.summary"],
  studio: ["studio.explore", "studio.anchor", "studio.accept_style", "studio.prototype", "studio.iterate", "studio.feedback", "studio.system", "studio.assets", "studio.detect", "studio.extract", "studio.matting", "studio.export", "studio.playbook", "studio.layout", "studio.batch_transform"],
  artboard: ["artboard.update", "artboard.import", "artboard.batch"],
  job: ["job.get", "job.poll", "job.retry", "job.cancel"],
  ai: ["ai.plan_product", "ai.plan_explore", "ai.plan_prototype", "ai.plan_iterate", "ai.plan_assets", "ai.analyze_artboard", "ai.analyze_style", "ai.plan_sitemap", "ai.plan_states", "ai.audit_flow"],
  prototype: ["prototype.link_upsert", "prototype.link_delete", "prototype.link_resolve", "prototype.flow", "prototype.export"],
  page: ["page.upsert", "page.adopt", "page.list"],
  flow: ["flow.upsert", "flow.list", "flow.delete"],
  design: ["design.lint", "design.stale_nodes", "design.recompile_stale", "design.resolve_critiques"],
  block: ["block.upsert", "block.list", "block.delete"],
  review: ["review.record", "review.list", "review.resolve", "review.verify_implementation"],
  snapshot: ["snapshot.create", "snapshot.list", "snapshot.diff", "snapshot.restore"],
  agent: ["agent.session_create", "agent.session_list", "agent.session_get", "agent.session_delete", "agent.chat"],
  config: ["config.get", "config.update", "config.reset", "config.test"],
} as const;

// Request payload type of every operation, projected from OpenAPI 3.1 paths.
export type OperationPayloads = {
  [K in OperationName]: JsonRequestBody<`/api/${K}`>;
};
