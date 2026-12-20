# FlowDraft Studio v5 — 上下文隔离的双引擎视觉设计编译器 & 可点击原型工坊

面向**真实产品研发全流程**的设计系统：让用户通过「图片探索流」找到产品该有的样子，再沿着质量门禁完成风格锚定、原型闭环、状态扩展与交付；也让外部 AI Agent 能用最少的上下文可靠地理解能力、调用操作、核验结果。

[![CI](https://github.com/aigotowork/flowdraft/actions/workflows/ci.yml/badge.svg)](https://github.com/aigotowork/flowdraft/actions/workflows/ci.yml)

**许可**：[PolyForm Noncommercial 1.0.0](LICENSE)。可按协议进行非商业使用、修改与分发。商业使用需另行授权，请通过 [GitHub 主页](https://github.com/aigotowork) 联系维护者。第三方依赖遵循各自许可证。

## 核心闭环

```
一句话想法 ──ai.plan_product──▶ ProductSpec + Page 站点地图（G1 架构）
   │
   ├─ai.plan_explore─▶ 4K 探索板/方向 ──studio.anchor(analyze=true)──▶ StyleDNA + DesignTokens（G2 风格）
   │
   ├─ai.plan_prototype(pages=[...])─▶ 主视觉原型（单页 / 4K 多画板流程表 + 自动切割）──▶ 绑定 Page 主版本（G3 原型闭环）
   │        │
   │        ├─ai.analyze_artboard──▶ 组件 / 热区 / UX 评审 + PrototypeLink
   │        ├─studio.iterate / ai.plan_states──▶ 候选版本 & 衍生状态 ──page.adopt──▶ 采纳并自动重绑热区（G4 状态）
   │        └─studio.batch_transform / ai.audit_flow──▶ 跨页统一与审计
   │
   └─prototype.export / studio.export──▶ 离线可点击 prototype.html + design-tokens.css + handoff.json（G5 交付）
```

`project.summary` 的 `readiness` 字段给出 G1–G5 五道门禁与 `next_recommended_steps`（每项都带可直接执行的 `operation` + `payload`），Web 界面、CLI 与 Agent 共用同一份判定。悬空跳转目标（指向不存在页面的热区）可用 `prototype.link_resolve` 批量补建 Page 或移除；页面 `required_states` 既支持 `empty` 等短键，也支持「状态名：说明」描述，由 `normalize_state_key` 统一匹配。

## 领域模型（8 个一等领域对象）

| 对象 | 职责 | 不变量 |
| --- | --- | --- |
| `Project` | 产品定位、端型、约束、`ProductSpec`、active style | `product_spec.site_map` 只是 `pages` 的只读投影，不再回写 |
| `Page` | 逻辑页面（站点地图节点，表 `pages`） | 身份与画板版本解耦；`primary_artboard_id` 是唯一主版本 |
| `StyleDNA` | 视觉契约：锚点图、色板、`DesignTokens` | 后续生成继承 active style；漂移会在 G2 暴露 |
| `Artboard` | 画板（探索/页面/状态/设计系统/素材表/组件） | 携带 `page_id` / `parent_id` / `style_id` / `semantic` |
| `PrototypeLink` | 可点击热区 | 同时指向 `target_page_id` 与 `target_artboard_id`，`page.adopt` 自动重绑 |
| `Asset` | 去背透明 PNG | 绑定 `style_id` 与 `source_artboard_id` |
| `Job` | 异步生成执行记录 | 重试保留 `page_id` / `style_id` 等编译语义 |
| `Deliverable` | 已导出的交付物记录（原型包 / 素材包 / 精灵图） | G5 证据来源 |

## 操作契约（71 个高内聚操作，单一注册表）

所有操作在 [`src/flowdraft/registry.py`](src/flowdraft/registry.py) 中用 `Operation` 声明一次（名称 → 请求契约模型、摘要、示例、处理函数、Agent 能力标记）。`CATALOG`（HTTP `/api/catalog` / CLI schema）、`Workbench` 分发、Agent 动作工具集、前端 `OperationName` 联合类型（`web/src/domain/operations.generated.ts`）全部由此派生。

```sh
flowdraft ops                 # 按命名空间列出全部操作与摘要
flowdraft guide               # 方法论 Playbook + 操作示例
flowdraft schema studio.prototype
flowdraft run project.summary --json '{"project":"proj_..."}' -c
flowdraft doctor [--fix]      # 检查/幂等修复数据漂移（探索伪页面、主版本/热区对齐）
flowdraft codegen             # 由注册表重新生成前端操作名类型
```

## 架构模块

| 模块 | 职责 |
| --- | --- |
| `domain.py` | 领域对象与状态枚举（`Project`…`Deliverable`、`WorkspaceSnapshot`） |
| `contracts.py` | 请求/响应契约与语义 Schema（pydantic v2） |
| `registry.py` | **操作注册表单一来源**：`Operation`、`CATALOG`、Agent 能力集 |
| `operations.py` | `Workbench` 薄分发网关（CLI / HTTP / Agent 共用） |
| `application/` | `StudioService` 用例编排与视图投影（Core / Pages / Flow / Jobs / Generation 五个职责型 mixin + 版本化 SQLite 迁移） |
| `readiness.py` | `ProjectReadinessEvaluator`：G1–G5 门禁 + 可执行 `NextAction` |
| `context.py` | 任务隔离的 `ContextPacket` 编译器（站点地图/探索/风格/原型/状态/解析/迭代/素材） |
| `intelligence.py` | OpenAI SDK 结构化输出（LAN Gateway `gpt-6.2-sol` 文本 + `gemini-4-neon` VLM）与离线 `MockDesignIntelligence` |
| `compiler.py` / `vision.py` | 4K sheet-first Prompt 编译；本地检测/切割/去背/素材打包 |
| `layout.py` | 确定性画布布局（无重叠、按阶段与父子关系分组） |
| `handoff.py` | 离线原型 HTML / `design-tokens.css` / `handoff.json` 导出 |
| `agent.py` | Design Copilot（OpenAI Agents SDK：`OpenAIResponsesModel` + `SQLiteSession` + `Runner.run_streamed` + `inspect.*` 多模态工具） |
| `repository.py` | SQLite 仓储适配器（含 `deliverables` 表） |
| `web.py` | 局域网 HTTP 服务（`0.0.0.0:8767`，零认证，托管 `src/flowdraft/static/`） |
| `doctor.py` / `codegen.py` / `serialization.py` | 数据健康检查与修复 / 前端类型生成 / 统一序列化 |
| `web/` | React 19 + TypeScript + Vite + Tailwind v4 + Radix UI + Zustand 画布工作台（构建输出到 `src/flowdraft/static/`） |

## 快速启动

```sh
# Python 3.11+、uv、Node.js 24、pnpm 10.33.0
uv sync --locked --extra dev
pnpm --dir web install --frozen-lockfile
pnpm --dir web build

# 离线体验，无需 API Key
FLOWDRAFT_INTELLIGENCE=mock .venv/bin/flowdraft serve --host 127.0.0.1 --port 8767
# 浏览器访问 http://127.0.0.1:8767/
```

服务没有身份认证，能访问它的人可以操作工作区。仅限本机或可信隔离网络，不要暴露到公网。见 [安全说明](SECURITY.md)。

网关 URL 与凭据文件仅通过主机环境变量或 `~/.flowdraft/config.toml` 配置。生图需要支持 `/images/async/generations` 的服务，智能引擎使用 OpenAI 兼容接口。使用真实服务前请确认目标地址和模型，调用可能产生费用。

常用环境变量：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `FLOWDRAFT_HOME` | `~/.flowdraft` | 工作区根目录 |
| `FLOWDRAFT_CONFIG` | `$FLOWDRAFT_HOME/config.toml` | Studio 设置；首次保存时创建 |
| `FLOWDRAFT_DB` | `$FLOWDRAFT_HOME/studio.sqlite3` | SQLite 数据库路径 |
| `FLOWDRAFT_OUTPUT` | `$FLOWDRAFT_HOME/files` | 生成图片、导出与上传目录 |
| `FLOWDRAFT_PROVIDER` | `mock` | 图像生成引擎（`mock` / `api`） |
| `FLOWDRAFT_INTELLIGENCE` | 自动 | 语义智能引擎（`mock` / `auto` / `openai`） |
| `FLOWDRAFT_LLM_BASE_URL` | `http://127.0.0.1:8317/v1` | 智能引擎地址 |
| `FLOWDRAFT_LLM_API_KEY` | 未设置 | 智能引擎凭据 |
| `FLOWDRAFT_IMAGE_API_KEY` | 未设置 | 生图凭据，仅向可信服务提供 |
| `FLOWDRAFT_MAX_UPLOAD_MB` | `25` | 上传体积上限（超出返回 413） |
| `FLOWDRAFT_PUBLIC_HOST` | `127.0.0.1` | 启动日志打印的局域网地址 |

## Agent 接入（只读本节即可接入）

**服务地址**：`http://127.0.0.1:8767`（局域网，零认证；下文示例均以此为准，若启动时改过 `--port`，替换端口即可）。外部 Agent 只需 HTTP（或 CLI）与本文档，不需要读源码。

### 1. 发现能力

```sh
curl -s http://127.0.0.1:8767/api/catalog            # 版本、引擎信息 + 全部操作（由 registry 单一来源生成）的 summary/example/JSON Schema
flowdraft ops                                          # 按命名空间列出操作与摘要（紧凑）
flowdraft guide                                        # Playbook（本体、不变量、决策规则、场景配方、G1–G5 质量门禁、operating_loop）+ 示例
flowdraft schema ai.plan_prototype                     # 单个操作的完整 JSON Schema
```

### 2. 推荐主循环（最少 token）

```sh
# 1) 读摘要：readiness（G1–G5 门禁、completion、current_stage）+ next_recommended_steps + deliverables
curl -s -X POST http://127.0.0.1:8767/api/project.summary \
  -d '{"project":"proj_xxx"}' | jq '{completion:.readiness.completion, next:.next_recommended_steps}'

# 2) 原样执行下一步：把 step.operation 作为路径、step.payload 作为请求体
curl -s -X POST http://127.0.0.1:8767/api/ai.plan_explore \
  -d '{"project":"proj_xxx","count":3,"execute_generation":true}'

# 3) 回到第 1 步，直到 readiness.completion == 100；核对 deliverables[].url 可打开
```

- `next_recommended_steps[]` 的每一项都是 `{operation, reason, payload, gate}`；按顺序执行 `next_recommended_steps[0]` 即可从立项（G1）收敛到交付（G5），无需自行编排顺序。
- 新建项目：`POST /api/ai.plan_product` `{"idea":"一句话产品想法","create_project":true}`；或 `POST /api/project.create` 后读取摘要按门禁推进。
- 幂等与重试：生成类操作返回 `job_id` 为主的同步结果；失败时用 `job.get` / `job.retry` 查询与重试，不要重复创建任务。

### 3. 错误契约（可恢复）

所有失败（HTTP、CLI、Agent 工具回执）返回同一结构：

```json
{"error": "validation_error", "message": "参数校验失败", "hint": "字段 `brief` 不合法：Field required；运行 flowdraft schema project.create 查看完整参数契约", "details": [...]}
```

`hint` 直接给出修复动作（例如未知操作提示运行 `flowdraft ops`、未知对象提示读取 `project.summary`、Provider 失败提示稍后重试或检查 `FLOWDRAFT_PROVIDER`）。Agent 工具调用失败时同样把 `{ok:false, error, hint, code}` 作为工具结果返回给模型，并在会话回执中保留。

### 4. 核验与交付物

- `project.summary.deliverables` 列出最近交付（`prototype` / `asset_bundle` / `sprite`），`prototype` 的 `url` 形如 `/files/export/<export_id>/prototype.html`，同目录还有 `design-tokens.css`、`tokens.w3c.json`、`design-system.html` 与 v6 Design IR `handoff.json`；均可在 `http://127.0.0.1:8767` 直接打开。
- `prototype.flow` 返回主版本驱动的可点击原型跳转图（入口、screens、links）；`project.snapshot` 体积大（含全量画板/链接），Agent 循环中请始终使用 `project.summary`（紧凑摘要：约 6–16KB，随页面数、描述型状态要求与当前门禁证据量变化，不随历史候选/状态版本数量膨胀；`artboards[]` 仅含有界画板摘要——已固定/主版本/锚点画板与门禁引用的候选，完整计数见 `artboards_total`）。
- **画板图片**：`project.summary.artboards[].image_url`（即 `GET /files/artboard/<artboard_id>`）是 HTTP 可取的 PNG；素材为 `GET /files/asset/<asset_id>`。响应里的 `image_path` 是服务器本地路径，仅供服务端使用。
- **离线引擎说明**：`FLOWDRAFT_INTELLIGENCE=mock` 是确定性离线引擎（用于离线联调、演示与测试），其 `ai.plan_product` 产出通用示例信息架构，不含具体领域语义；领域化的 ProductSpec 请使用真实引擎（`auto` / `openai`）。项目名称可用 `ai.plan_product` 的可选 `name` 字段直接指定。
- 按需检查工具（Copilot 与 MCP 共享，10 个只读工具）：`inspect.workspace` / `inspect.product_spec` / `inspect.style_dna` / `inspect.artboard`（可带图片与邻域）/ `inspect.screen_context`（一跳页面切片）/ `inspect.flow_context`（一跳流程覆盖率与 Lint）/ `inspect.design_memory`（一跳业务块、已拍板决策与待解决反馈）/ `inspect.prototype_flow` / `inspect.assets` / `inspect.playbook`。

### 5. 对话与 CLI

```sh
# 与内置 Design Copilot 流式对话（等价于 POST /api/agent.stream，SSE 事件：session / tool_start / tool_end / text_delta / done / error）
flowdraft chat "把选中页面统一成深色模式" --project proj_xxx --artboard ab_xxx --stage prototype
flowdraft chat "看一下当前进度" --project proj_xxx --json     # NDJSON 逐行事件，适合 Agent / 管道消费
flowdraft run project.summary --json '{"project":"proj_xxx"}' --compact
```

- `agent.chat` 是同步版本；`agent.session_create/list/get/delete` 管理持久化会话（完整保存工具回执）。
- 内置 Copilot 使用 OpenAI Agents SDK（`OpenAIResponsesModel` + `SQLiteSession` + `Runner.run_streamed`）；`FLOWDRAFT_INTELLIGENCE=mock` 时用确定性离线 Copilot（`mock-copilot-v3`）完成同样的事件流与回执契约。

## 开发与验证

```sh
.venv/bin/pytest -v                          # 后端契约 / 产品主线 / 架构一致性测试
pnpm --dir web typecheck && pnpm --dir web build
.venv/bin/flowdraft codegen                  # 修改 registry.py 后同步前端操作名类型
```

架构不变量测试（`tests/test_architecture.py`）保证：注册表即单一来源、前端调用的操作名都存在且生成文件未漂移、`doctor --fix` 可幂等修复真实数据漂移。

## 部署

`deploy/` 提供容器化运行（`docker compose -f deploy/docker-compose.yml up -d`）；生产/局域网直接运行推荐使用上面的 `flowdraft serve`。部署时请显式设置 `FLOWDRAFT_PROVIDER=api` 与 `FLOWDRAFT_INTELLIGENCE=openai` 以启用真实模型。
