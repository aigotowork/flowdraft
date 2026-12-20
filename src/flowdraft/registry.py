"""Declarative operation registry: the single source of truth for every Workbench operation.

Each Operation binds: name -> request contract model, summary, example, handler, and Agent capability flags.
CATALOG (HTTP/CLI schema), Workbench dispatch, Agent action tools and the generated frontend operation union
are all derived from this table — add or change an operation here only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import contracts as C
from .contracts import Contract


def to_tool_name(op: str) -> str:
    """Convert a canonical dotted operation name (e.g. 'ai.plan_product') to an LLM/MCP-safe tool name ('ai__plan_product')."""
    return op.replace(".", "__")


def from_tool_name(name: str) -> str:
    """Convert an LLM/MCP tool name ('ai__plan_product') back to a canonical dotted operation name ('ai.plan_product')."""
    return name.replace("__", ".")


@dataclass(frozen=True)
class Operation:
    """A first-class Workbench operation contract (declaration + dispatch + Agent policy)."""

    name: str
    model: type[Contract]
    summary: str
    handler: str
    example: dict[str, Any] = field(default_factory=dict)
    takes_request: bool = True
    arg: str | None = None
    agent_action: bool = False
    read_only: bool = False
    destructive: bool = False
    mcp_exposed: bool = True

    @property
    def tool_name(self) -> str:
        return to_tool_name(self.name)

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "summary": self.summary,
            "schema": self.model.model_json_schema(),
            "example": self.example,
        }

    def validate(self, payload: dict[str, Any] | None) -> Any:
        return self.model.model_validate(payload or {})


def _op(
    name: str,
    model: type[Contract],
    handler: str,
    summary: str,
    example: dict[str, Any],
    *,
    takes_request: bool = True,
    arg: str | None = None,
    agent_action: bool = False,
    read_only: bool = False,
    destructive: bool = False,
    mcp_exposed: bool = True,
) -> Operation:
    return Operation(
        name=name,
        model=model,
        summary=summary,
        handler=handler,
        example=example,
        takes_request=takes_request,
        arg=arg,
        agent_action=agent_action,
        read_only=read_only,
        destructive=destructive,
        mcp_exposed=mcp_exposed,
    )


OPERATIONS: tuple[Operation, ...] = (
    _op(
        'project.create',
        C.ProjectCreate,
        'create_project',
        '创建产品设计项目，保存产品定位、端型、全局约束与可选结构化 ProductSpec。',
        {'name': '云栖笔记', 'brief': '面向创作者的极简离线卡片笔记与灵感画布', 'platform': 'mobile', 'constraints': ['首页突出快速新建与最近卡片', '避免杂乱广告位']},
        mcp_exposed=False,
    ),
    _op(
        'project.list',
        C.EmptyRequest,
        'list_projects',
        '列出所有设计项目。',
        {},
        takes_request=False,
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'project.snapshot',
        C.ProjectSnapshotRequest,
        'snapshot',
        '读取项目完整画布快照（供 Web 画布渲染；Agent 请优先用 project.summary 节省上下文）。',
        {'project': 'proj_xxx'},
        arg='project',
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'project.summary',
        C.ProjectSummaryRequest,
        'project_summary',
        '项目总览与 Readiness 门禁（G1 架构/G2 风格/G3 原型闭环/G4 状态/G5 交付）：返回产品定义、StyleDNA、页面覆盖率、精简画板表、热区闭环、交付记录，以及带可执行 payload 的下一步动作。',
        {'project': 'proj_xxx'},
        read_only=True,
    ),
    _op(
        'studio.explore',
        C.ExploreRequest,
        'explore',
        '产品视觉方向发散：自动分配正交视觉维度生成多套方案，或沿指定画板继续裂变。',
        {'project': 'proj_xxx', 'count': 3},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'studio.anchor',
        C.AnchorStyleRequest,
        'anchor_style',
        '将选中画板锚定为项目 Style DNA，自动提取调色板，可选同步 VLM 提炼 DesignTokens。',
        {'project': 'proj_xxx', 'artboard': 'ab_xxx', 'name': '暖纸编辑风', 'analyze': True},
        agent_action=True,
    ),
    _op(
        'studio.accept_style',
        C.AcceptStyleRequest,
        'accept_style',
        '将指定逻辑页面的当前主版本确认为符合 active StyleDNA（用于人工确认既有页面已是期望风格、免于重绘），消除其 G2 风格漂移。',
        {'project': 'proj_xxx', 'pages': ['pg_xxx']},
        agent_action=True,
        destructive=True,
        mcp_exposed=False,
    ),
    _op(
        'studio.prototype',
        C.PrototypeRequest,
        'prototype',
        '生成单页、长滑屏页或多画板流程表（支持变尺寸画板），自动拆解为独立页面。',
        {'project': 'proj_xxx', 'screens': [{'name': '首页', 'brief': '快捷新建与今日卡片流', 'extent': 'viewport'}, {'name': '长文阅读', 'brief': '可向下滚动的完整文章与目录结构', 'extent': 'scroll'}, {'name': '标签库', 'brief': '按颜色与频率聚合的知识标签', 'extent': 'viewport'}], 'auto_extract': True},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'studio.iterate',
        C.IterateRequest,
        'iterate',
        '基于现有画板执行局部修改、Figma 式定位批注迭代，或衍生空态/错态/加载态/深色模式等状态。',
        {'artboard': 'ab_xxx', 'states': ['empty', 'dark']},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'studio.feedback',
        C.FeedbackAddRequest,
        'add_feedback',
        '在指定画板的 (x_pct, y_pct) 位置添加定位批注，供后续针对性生成下一版本。',
        {'artboard': 'ab_xxx', 'x_pct': 52.0, 'y_pct': 18.5, 'comment': '按钮与卡片间距过大'},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'studio.system',
        C.SystemBoardRequest,
        'system_board',
        '从风格锚点或选定页面提炼设计系统规范板（色板/字体/按钮/卡片/图标）。',
        {'project': 'proj_xxx'},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'studio.assets',
        C.AssetSheetRequest,
        'asset_sheet',
        '在纯色隔离画布上批量生成同风格图标/小组件/插画/教学图，并自动分割+去背为透明 PNG。',
        {'project': 'proj_xxx', 'category': 'icon', 'items': ['快速记录笔', '灵感灯泡', '时间胶囊', '知识图谱'], 'auto_extract': True, 'remove_bg': True},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'studio.detect',
        C.DetectRequest,
        'detect',
        '预览画板中自动检测到的变尺寸画板或素材边界框（不写库）。',
        {'artboard': 'ab_xxx'},
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'studio.extract',
        C.ExtractRequest,
        'extract',
        '对任意多画板图或素材表执行视觉检测（支持变尺寸与手动框微调）并拆解入库。',
        {'artboard': 'ab_xxx', 'remove_bg': True},
        mcp_exposed=False,
    ),
    _op(
        'studio.matting',
        C.MattingRequest,
        'matting',
        '对指定素材或画板执行本地去背，生成边缘干净的透明 PNG。',
        {'asset': 'ast_xxx'},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'studio.export',
        C.ExportRequest,
        'export',
        '将项目素材一键导出为命名透明 PNG ZIP 包或 Sprite 精灵图集 + JSON 坐标清单。',
        {'project': 'proj_xxx', 'format': 'bundle'},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'artboard.update',
        C.ArtboardUpdateRequest,
        'update_artboard',
        '更新画板名称、采用状态(pinned/archived)或无限画布坐标。',
        {'artboard': 'ab_xxx', 'name': '今日概览 · v2'},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'artboard.import',
        C.ArtboardImportRequest,
        'import_artboard',
        '从本地路径或公网 URL 导入参考图到项目画布。',
        {'project': 'proj_xxx', 'source': '/path/to/reference.png'},
        mcp_exposed=False,
    ),
    _op(
        'studio.playbook',
        C.EmptyRequest,
        'playbook',
        '返回面向 Agent 的双引擎产品设计方法论、4K 成本策略与质量验收清单。',
        {},
        takes_request=False,
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'job.get',
        C.JobRequest,
        'get_job',
        '查看异步生成任务详情与编译后的 Prompt。',
        {'job': 'job_xxx'},
        arg='job',
        read_only=True,
    ),
    _op(
        'job.poll',
        C.JobRequest,
        'poll_job',
        '轮询更新未完成的异步图像模型任务。',
        {'job': 'job_xxx'},
        arg='job',
        mcp_exposed=False,
    ),
    _op(
        'job.retry',
        C.JobRetryRequest,
        'retry_job',
        '重试失败的子任务（传入 include_unknown=true 可显式重试状态未知的子任务）。',
        {'job': 'job_xxx'},
        mcp_exposed=False,
    ),
    _op(
        'job.cancel',
        C.JobCancelRequest,
        'cancel_job',
        '取消进行中的异步生成任务，将尚未完成的子任务标记为 cancelled。',
        {'job': 'job_xxx'},
        arg='job',
        agent_action=True,
        destructive=True,
    ),
    _op(
        'ai.plan_product',
        C.PlanProductRequest,
        'plan_product',
        'AI 产品架构师：将一句自然语言想法编译为结构化 ProductSpec（模块/旅程/约束），可选一键立项。',
        {'idea': '做一个面向城市跑步者的极简 AI 体能训练与配速分析 APP', 'create_project': True},
        agent_action=True,
    ),
    _op(
        'ai.plan_explore',
        C.PlanExploreRequest,
        'plan_explore',
        'AI 创意总监：基于项目定位定制多条正交视觉方向与 Prompt 指导，可选一键生成 4K 探索板。',
        {'project': 'proj_xxx', 'count': 3, 'execute_generation': False},
        agent_action=True,
    ),
    _op(
        'ai.plan_prototype',
        C.PlanPrototypeRequest,
        'plan_prototype',
        'AI 产品设计师：按指定 page ID 精确生成（pages 参数，engine=sitemap），或结合产品架构/已有页面/缺失页建议规划下一批变尺寸原型页面，可选一键生成。',
        {'project': 'proj_xxx', 'idea': '核心训练开跑与复盘闭环', 'count': 3},
        agent_action=True,
    ),
    _op(
        'ai.plan_iterate',
        C.PlanIterateRequest,
        'plan_iterate',
        'AI 视觉评审与批注规划：把自然语言修改意见转化为精准空间定位批注 (pins) 与状态衍生计划。',
        {'artboard': 'ab_xxx', 'idea': '顶部太拥挤，突出主按钮并补一个空状态'},
        agent_action=True,
    ),
    _op(
        'ai.plan_assets',
        C.PlanAssetsRequest,
        'plan_assets',
        'AI 素材总监：结合项目风格与页面场景规划配套图标/教学图/插画清单，可选一键生成去背。',
        {'project': 'proj_xxx', 'category': 'tutorial', 'count': 4},
        agent_action=True,
    ),
    _op(
        'ai.analyze_artboard',
        C.AnalyzeArtboardRequest,
        'analyze_artboard',
        'VLM 视觉语义解析：识别画板 UI 组件、可点击热区边界框、跳转目标、UX 评审与缺失页面，自动同步原型跳转图。',
        {'artboard': 'ab_xxx', 'sync_links': True},
        agent_action=True,
    ),
    _op(
        'ai.analyze_style',
        C.AnalyzeStyleRequest,
        'analyze_style',
        "VLM 设计系统提炼：从风格锚点画板提取完整结构化 DesignTokens（色板角色/字阶/间距圆角/Do-Don't）。",
        {'project': 'proj_xxx', 'artboard': 'ab_xxx'},
        agent_action=True,
    ),
    _op(
        'prototype.link_upsert',
        C.PrototypeLinkUpsertRequest,
        'upsert_prototype_link',
        '新增或更新画板上的可点击交互热区与目标页面跳转关系。',
        {'project': 'proj_xxx', 'source_artboard': 'ab_xxx', 'label': '开始训练', 'x_pct': 10, 'y_pct': 82, 'w_pct': 80, 'h_pct': 10},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'prototype.link_delete',
        C.PrototypeLinkDeleteRequest,
        'delete_prototype_link',
        '删除指定的原型跳转热区链接。',
        {'link': 'lnk_xxx'},
        agent_action=True,
        destructive=True,
    ),
    _op(
        'prototype.link_resolve',
        C.PrototypeLinkResolveRequest,
        'resolve_unresolved_links',
        '处理指向不存在页面的悬空热区：mode=create_pages 时为缺失目标补建 planned Page（进入生成计划并自动绑定），mode=unbind 时移除无效热区。',
        {'project': 'proj_xxx', 'mode': 'create_pages', 'targets': ['应用设置', '系统设置']},
        agent_action=True,
    ),
    _op(
        'prototype.flow',
        C.PrototypeFlowRequest,
        'prototype_flow',
        '获取项目可交互原型演示图：仅包含各 Page 的主版本画板、其衍生状态与跳转可达页面（不含迭代候选、探索图与归档画板），附入口画板、跳转连线与待补全目标。',
        {'project': 'proj_xxx'},
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'prototype.export',
        C.PrototypeExportRequest,
        'export_prototype',
        '一键导出离线可点击原型 HTML、CSS Design Tokens 与完整研发交付规范 JSON。',
        {'project': 'proj_xxx'},
        agent_action=True,
    ),
    _op(
        'ai.plan_sitemap',
        C.PlanSiteMapRequest,
        'plan_sitemap',
        'AI 信息架构师：基于产品定位与已有页面梳理完整站点地图 (SiteMap)，同步到一等 Page 表（不写入 product_spec，探索画板不会成为产品页面）。',
        {'project': 'proj_xxx', 'sync_to_project': True},
        agent_action=True,
    ),
    _op(
        'ai.plan_states',
        C.PlanStatesRequest,
        'plan_states',
        'AI 交互设计师：基于产品定义、StyleDNA 与页面截图，量身规划该页面的空态/加载/错态/深色/完成等交互状态，可选一键生成。',
        {'artboard': 'ab_xxx', 'execute_generation': False},
        agent_action=True,
    ),
    _op(
        'studio.layout',
        C.StudioLayoutRequest,
        'layout_canvas',
        '一键按专业设计阶段与父子状态关系自动整理画布布局，消除重叠与混乱。',
        {'project': 'proj_xxx', 'stage': 'all'},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'page.upsert',
        C.PageUpsertRequest,
        'upsert_page',
        '新增或更新一等逻辑页面节点 (Page / SiteMap)，定义模块、高度模式、核心动作与必覆盖状态。',
        {'project': 'proj_xxx', 'name': '课程详情', 'module': '训练', 'extent': 'scroll', 'brief': '动作拆解与开始训练按钮'},
        agent_action=True,
    ),
    _op(
        'page.adopt',
        C.PageAdoptRequest,
        'adopt_page',
        '将指定画板采纳为逻辑页面 (Page) 的当前主版本，自动重绑所有指向该页面的原型跳转热区，可选标记 approved 定稿。',
        {'artboard': 'ab_xxx', 'approve': True},
        agent_action=True,
        destructive=True,
    ),
    _op(
        'page.list',
        C.PageListRequest,
        'list_pages',
        '列出项目全部逻辑页面 (Page) 及其主画板与生命周期状态。',
        {'project': 'proj_xxx'},
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'flow.upsert',
        C.FlowUpsertRequest,
        'upsert_user_flow',
        '新增或更新一等业务交互流程 (UserFlow) 及其有向流转边（支持分支条件、数据传递与转场契约）。',
        {'project': 'proj_xxx', 'name': '核心闭环', 'goal': '完成核心任务并复盘', 'priority': 'P0'},
        agent_action=True,
    ),
    _op(
        'flow.list',
        C.FlowListRequest,
        'list_user_flows',
        '列出项目全部一等业务流程 (UserFlow) 及其有向流转边。',
        {'project': 'proj_xxx'},
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'flow.delete',
        C.FlowDeleteRequest,
        'delete_user_flow',
        '删除指定业务流程 (UserFlow)。',
        {'flow': 'flw_xxx'},
        destructive=True,
        mcp_exposed=False,
    ),
    _op(
        'design.lint',
        C.DesignLintRequest,
        'lint_design',
        '零像素成本静态设计校验 (DesignLinter)：检查领域术语违规、导航壳目标缺失、流程分支缺守卫、不可达节点与页面动作未声明。',
        {'project': 'proj_xxx'},
        agent_action=True,
        read_only=True,
    ),
    _op(
        'design.stale_nodes',
        C.DesignStaleNodesRequest,
        'stale_nodes',
        '依赖影响图谱检查：对比每个主画板的 compile_fingerprint 与最新 StyleDNA/PageBlueprint/DesignBlock/DesignReview，精确列出过期画板与变更原因。',
        {'project': 'proj_xxx'},
        agent_action=True,
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'design.recompile_stale',
        C.DesignRecompileStaleRequest,
        'recompile_stale',
        '增量重编过期画板：仅针对受上游变更影响的过期主画板执行精准迭代与主版本同步（支持 dry_run 与 async_mode）。',
        {'project': 'proj_xxx', 'dry_run': True},
        agent_action=True,
    ),
    _op(
        'design.resolve_critiques',
        C.DesignResolveCritiquesRequest,
        'resolve_critiques_macro',
        '宏工作流 · 批注批量自愈：按画板聚合项目内所有未解决视觉批评(DesignReview critique)，批量迭代新版、采纳主版本并自动关闭已修复批注。',
        {'project': 'proj_xxx', 'auto_adopt': True, 'dry_run': True},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'block.upsert',
        C.BlockUpsertRequest,
        'upsert_design_block',
        '新增或更新一等业务块/组件契约 (DesignBlock)，绑定领域实体、槽位/变体与视觉真源画板，编译引用页时自动挂载为 COMPONENT_PATTERN。',
        {'project': 'proj_xxx', 'name': '冲煮配方卡片', 'category': 'business_block', 'bound_entities': ['冲煮配方'], 'slots': ['title', 'ratio', 'cta']},
        agent_action=True,
    ),
    _op(
        'block.list',
        C.BlockListRequest,
        'list_design_blocks',
        '列出项目全部业务块与组件契约 (DesignBlock)。',
        {'project': 'proj_xxx'},
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'block.delete',
        C.BlockDeleteRequest,
        'delete_design_block',
        '删除指定业务块/组件契约 (DesignBlock)。',
        {'block': 'blk_xxx'},
        destructive=True,
        mcp_exposed=False,
    ),
    _op(
        'review.record',
        C.ReviewRecordRequest,
        'record_design_review',
        '记录视觉评审反馈、取舍决策、审美偏好或全局硬规则 (DesignReview)，跨轮自动注入上下文与迭代记忆。',
        {'project': 'proj_xxx', 'summary': '主卡片留白加大，保留单列大字号计时骨架', 'kind': 'decision', 'author': 'human'},
        agent_action=True,
    ),
    _op(
        'review.list',
        C.ReviewListRequest,
        'list_design_reviews',
        '列出项目的视觉评审反馈与设计决策记忆 (DesignReview)。',
        {'project': 'proj_xxx', 'status': 'open'},
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'review.resolve',
        C.ReviewResolveRequest,
        'resolve_design_review',
        '将指定视觉评审或决策标记为 resolved / superseded，可选绑定解决该问题的新画板 ID。',
        {'review': 'rev_xxx', 'status': 'resolved', 'resolved_by_artboard': 'ab_xxx'},
        agent_action=True,
    ),
    _op(
        'review.verify_implementation',
        C.ReviewVerifyImplementationRequest,
        'verify_implementation',
        '反向视觉还原度验收：用 VLM 对比真实前端实现截屏与 Page 主画板真源，输出还原度评分与偏差单，并可自动落库为 DesignReview。',
        {'project': 'proj_xxx', 'page': 'pg_xxx', 'image_path': './screenshots/home.png', 'record_critiques': True},
        agent_action=True,
        mcp_exposed=False,
    ),
    _op(
        'snapshot.create',
        C.SnapshotCreateRequest,
        'create_design_snapshot',
        '冻结当前项目级不可变版本快照 (DesignSnapshot)，记录 StyleDNA、Pages、主视觉版本、UserFlows 与 DesignBlocks。',
        {'project': 'proj_xxx', 'label': 'v1.0', 'note': '首轮评审通过基线'},
        agent_action=True,
    ),
    _op(
        'snapshot.list',
        C.SnapshotListRequest,
        'list_design_snapshots',
        '列出项目的全部里程碑快照 (DesignSnapshot)。',
        {'project': 'proj_xxx'},
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'snapshot.diff',
        C.SnapshotDiffRequest,
        'diff_design_snapshots',
        '双快照或快照 vs 当前工作区结构+视觉 Diff，生成面向研发与 Coding Agent 的 handoff-diff.md。',
        {'project': 'proj_xxx', 'base_snapshot': 'snap_xxx'},
        agent_action=True,
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'snapshot.restore',
        C.SnapshotRestoreRequest,
        'restore_design_snapshot',
        '一键安全回滚到指定项目级快照的 StyleDNA、页面规格与主视觉版本指针。',
        {'project': 'proj_xxx', 'snapshot': 'snap_xxx'},
        agent_action=True,
        destructive=True,
        mcp_exposed=False,
    ),
    _op(
        'ai.audit_flow',
        C.AuditFlowRequest,
        'audit_flow',
        'VLM 跨页一致性与流程审计：同时对比 2–6 张关联页面，检出视觉漂移、导航不一致与跨页数据断层。',
        {'project': 'proj_xxx', 'artboards': ['ab_1', 'ab_2', 'ab_3']},
        agent_action=True,
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'studio.batch_transform',
        C.BatchTransformRequest,
        'batch_transform',
        '跨页批量统一变换：对 1–4 张画板同时执行同一全局修改或统一衍生状态（默认 4K 合图批处理锁死跨页一致）。',
        {'project': 'proj_xxx', 'artboards': ['ab_1', 'ab_2', 'ab_3'], 'state': 'dark', 'mode': 'sheet'},
        agent_action=True,
    ),
    _op(
        'artboard.batch',
        C.BatchArtboardActionRequest,
        'batch_artboard_action',
        '批量画板治理：对多选画板一键批量 VLM 解析热区、批量归档、批量钉选或恢复候选。',
        {'project': 'proj_xxx', 'artboards': ['ab_1', 'ab_2'], 'action': 'analyze'},
        agent_action=True,
        destructive=True,
        mcp_exposed=False,
    ),
    _op(
        'agent.session_create',
        C.AgentSessionCreateRequest,
        '_agent_session_create',
        '创建持久化 Design Copilot 设计会话（绑定项目，完整保留多轮工具轨迹与设计决策）。',
        {'project': 'proj_xxx', 'title': '核心流程评审与深色适配'},
        mcp_exposed=False,
    ),
    _op(
        'agent.session_list',
        C.AgentSessionListRequest,
        '_agent_session_list',
        '列出项目或全局的 Design Copilot 会话列表。',
        {'project': 'proj_xxx'},
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'agent.session_get',
        C.AgentSessionGetRequest,
        '_agent_session_get',
        '读取指定 Design Copilot 会话及其完整历史消息与工具回执。',
        {'session': 'ses_xxx'},
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'agent.session_delete',
        C.AgentSessionDeleteRequest,
        '_agent_session_delete',
        '删除指定 Design Copilot 会话及其历史记录。',
        {'session': 'ses_xxx'},
        destructive=True,
        mcp_exposed=False,
    ),
    _op(
        'agent.chat',
        C.AgentChatRequest,
        '_agent_chat',
        'Design Copilot 自主设计助手：在持久化会话中按需拉取上下文/画板图片，多步编排工具完成设计任务。',
        {'session': 'ses_xxx', 'project': 'proj_xxx', 'selected_artboards': ['ab_1', 'ab_2'], 'message': '先看下这两页的视觉问题，再统一改成深色模式并整理画布'},
        mcp_exposed=False,
    ),
    _op(
        'config.get',
        C.EmptyRequest,
        '_config_get',
        '读取当前生效配置（ENV > config.toml > 默认值）、环境变量覆盖清单、脱敏凭据状态与路径信息。',
        {},
        takes_request=False,
        read_only=True,
        mcp_exposed=False,
    ),
    _op(
        'config.update',
        C.ConfigUpdateRequest,
        '_config_update',
        '局部更新 ~/.flowdraft/config.toml 并即时生效（保留未知段与 provider.api_key）。',
        {'ui': {'theme': 'dark', 'canvas_surface': 'neutral'}},
        mcp_exposed=False,
    ),
    _op(
        'config.reset',
        C.ConfigResetRequest,
        '_config_reset',
        '恢复指定配置段或全部配置段为内置默认值（保留 provider.api_key 与未知段）。',
        {'section': 'ui'},
        mcp_exposed=False,
    ),
    _op(
        'config.test',
        C.ConfigTestRequest,
        '_config_test',
        '探测生图引擎与智能引擎网关连通性与延迟。',
        {'target': 'all'},
        read_only=True,
        mcp_exposed=False,
    ),
)

CATALOG: dict[str, Operation] = {op.name: op for op in OPERATIONS}

# Derived Agent capability sets (never maintained by hand).
AGENT_ACTION_OPS: tuple[str, ...] = tuple(op.name for op in OPERATIONS if op.agent_action)
REGISTRY_READ_ONLY_OPS: frozenset[str] = frozenset(op.name for op in OPERATIONS if op.read_only)
REGISTRY_DESTRUCTIVE_OPS: frozenset[str] = frozenset(op.name for op in OPERATIONS if op.destructive)
MCP_EXPOSED_OPS: tuple[str, ...] = tuple(op.name for op in OPERATIONS if op.mcp_exposed)


def get_operation(name: str) -> Operation:
    if name not in CATALOG:
        raise KeyError(f"未知操作: {name}")
    return CATALOG[name]
