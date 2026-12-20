"""Public typed request/output contracts, Semantic Schemas, and JSON Schema definitions."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=False, coerce_numbers_to_str=False)


class SemanticModel(BaseModel):
    """Schema base for LLM/VLM structured outputs (allows strict OpenAI JSON schema generation)."""

    model_config = ConfigDict(extra="ignore", strict=False)


class EmptyRequest(Contract):
    """无参数请求体。"""


class Platform(StrEnum):
    MOBILE = "mobile"
    DESKTOP = "desktop"
    WEB = "web"


class ImageSize(StrEnum):
    K1 = "1K"
    K2 = "2K"
    K4 = "4K"


class AspectRatio(StrEnum):
    SQUARE = "1:1"
    LANDSCAPE = "3:2"
    PORTRAIT = "2:3"
    FOUR_THREE = "4:3"
    THREE_FOUR = "3:4"
    FIVE_FOUR = "5:4"
    FOUR_FIVE = "4:5"
    WIDE = "16:9"
    PHONE = "9:16"
    PANORAMA = "2:1"
    TALL_PORTRAIT = "1:2"
    ULTRAWIDE = "21:9"
    TALL = "9:21"


class ArtboardKind(StrEnum):
    EXPLORATION = "exploration"
    EXPLORE_SHEET = "explore_sheet"
    SCREEN = "screen"
    FLOW_SHEET = "flow_sheet"
    STATE = "state"
    SYSTEM_BOARD = "system_board"
    ASSET_SHEET = "asset_sheet"
    COMPONENT = "component"
    IMPORTED = "imported"


class ArtboardStatus(StrEnum):
    CANDIDATE = "candidate"
    PINNED = "pinned"
    ARCHIVED = "archived"


class AssetCategory(StrEnum):
    ICON = "icon"
    WIDGET = "widget"
    ILLUSTRATION = "illustration"
    TUTORIAL = "tutorial"
    COMPONENT = "component"
    STICKER = "sticker"
    OBJECT = "object"


class ScreenExtent(StrEnum):
    VIEWPORT = "viewport"
    SCROLL = "scroll"


class HotspotTrigger(StrEnum):
    TAP = "tap"
    SUBMIT = "submit"
    BACK = "back"
    TAB = "tab"
    SWIPE = "swipe"


class HotspotTransition(StrEnum):
    PUSH = "push"
    MODAL = "modal"
    BOTTOM_SHEET = "bottom_sheet"
    DRAWER = "drawer"
    DISMISS = "dismiss"
    FADE = "fade"
    REPLACE = "replace"
    BACK = "back"


# ============================================================================
# Structured Semantic Schemas (LLM / VLM Function Output Contracts)
# ============================================================================


class UserJourneySpec(SemanticModel):
    name: str = Field(description="核心用户旅程名称，例如：首次开跑闭环。")
    goal: str = Field(description="用户在该旅程中要完成的目标。")
    steps: list[str] = Field(default_factory=list, description="按顺序流转的关键页面或动作节点。")


class DomainEntityField(SemanticModel):
    name: str = Field(description="字段业务名称，例如：粉水比、水温、配速。")
    type: str = Field(default="string", description="字段类型：string / number / enum / date / boolean。")
    unit: str = Field(default="", description="度量单位，例如：°C、g、min/km。")
    sample: str = Field(default="", description="跨页统一的真实样例值，例如：1:15、92°C、5'12\"。")


class DomainEntity(SemanticModel):
    """OOUX 核心业务对象：保证列表、详情、表单与状态页的字段与术语一致。"""

    id: str = Field(description="实体短 ID，例如 ent_recipe。")
    name: str = Field(description="实体中文名称，例如：冲煮配方、咖啡豆。")
    description: str = Field(default="", description="实体职责一句话说明。")
    fields: list[DomainEntityField] = Field(default_factory=list, description="核心展示与操作字段。")
    lifecycle_states: list[str] = Field(default_factory=list, description="对象生命周期状态，例如 draft / active / completed。")
    glossary_banned: list[str] = Field(default_factory=list, description="禁止混用的同义词，例如禁用『速度』统一用『配速』。")


class NavigationItem(SemanticModel):
    label: str = Field(description="导航项精确文案，例如：冲煮、豆单、记录。")
    icon: str = Field(default="", description="图标语义，例如：timer / coffee_bean / chart。")
    target_screen: str = Field(default="", description="点击对应的根页面名称。")


class NavigationShell(SemanticModel):
    """全局导航壳契约：锁定多页顶栏/底栏/侧边栏结构，杜绝跨页导航漂移。"""

    id: str = Field(description="导航壳 ID，例如 shell_main_tabs。")
    name: str = Field(description="导航壳名称，例如：主底栏导航。")
    pattern: Literal["tab_bar", "sidebar", "top_nav", "split", "immersive"] = Field(
        default="tab_bar", description="导航模式。"
    )
    items: list[NavigationItem] = Field(default_factory=list, description="固定顺序的一级导航项列表。")
    chrome_rules: str = Field(default="", description="一级/二级/沉浸页的顶栏与底栏显隐规则。")


class ScreenZoneSpec(SemanticModel):
    zone: str = Field(description="分区名称：top_bar / hero / filters / main_content / bottom_cta / bottom_nav / overlay。")
    layout: str = Field(default="", description="分区排版骨架，例如 2列指标卡 / 纵向列表。")
    content_copy: list[str] = Field(default_factory=list, description="该分区需渲染的真实业务文案或样例数据。")
    triggers: list[str] = Field(default_factory=list, description="该分区必须渲染的可点击交互入口。")


class PageStateRequirement(SemanticModel):
    """Typed page state requirement separating business-critical artboards from pattern-covered states."""

    key: str = Field(description="状态短键，例如 empty / loading / brewing / paused / completed。")
    title: str = Field(default="", description="中文状态名称。")
    category: Literal["data", "business", "overlay", "theme"] = Field(
        default="business", description="状态分类：data / business / overlay / theme。"
    )
    requires_artboard: bool = Field(
        default=True, description="是否必须独立生成状态画板；false 表示由设计系统通用交互模式承载，不阻塞 G4。"
    )
    pattern_ref: str = Field(default="", description="当 requires_artboard=false 时引用的设计系统交互模式名称。")


class ComponentPatternSpec(SemanticModel):
    """First-class reusable component contract inside DesignSystem."""

    name: str = Field(description="组件名称，例如 RecipeCard / PrimaryButton / StageTimeline。")
    category: str = Field(default="component", description="类别：navigation / card / button / form / feedback / chart。")
    variants: list[str] = Field(default_factory=list, description="变体列表，例如 primary / secondary / ghost。")
    states: list[str] = Field(default_factory=list, description="状态列表，例如 default / pressed / disabled。")
    slots: list[str] = Field(default_factory=list, description="信息槽位，例如 title / meta_row / badge / cta。")
    usage_rules: str = Field(default="", description="跨页复用规范与约束。")


class PageBlueprint(SemanticModel):
    """结构化页面蓝图：在像素生成前锁死表面类型、导航壳、绑定对象与分区交互契约。"""

    surface_type: Literal["screen", "modal", "bottom_sheet", "drawer", "immersive"] = Field(
        default="screen", description="视图表面类型。"
    )
    host_screen: str | None = Field(default=None, description="当为弹层/抽屉时，所依附的宿主页面名称。")
    shell_id: str | None = Field(default=None, description="绑定的 NavigationShell ID；沉浸页或弹层为空。")
    active_nav_item: str | None = Field(default=None, description="当前页在导航壳中处于选中高亮状态的项文案。")
    bound_entities: list[str] = Field(default_factory=list, description="本页呈现或操作的 DomainEntity 名称/ID。")
    used_blocks: list[str] = Field(default_factory=list, description="本页复用的业务块/组件 DesignBlock 名称或 ID。")
    zones: list[ScreenZoneSpec] = Field(default_factory=list, description="自上而下的页面分区蓝图。")
    states: list[PageStateRequirement] = Field(default_factory=list, description="分类状态规格（区分必须出图的业务态与设计系统模式覆盖态）。")
    forbidden_elements: list[str] = Field(default_factory=list, description="本页严禁出现的元素，例如二级页禁止画底部 TabBar。")


class ProductModuleSpec(SemanticModel):
    name: str = Field(description="信息架构一级模块名称。")
    purpose: str = Field(description="该模块承载的核心功能。")
    key_screens: list[str] = Field(default_factory=list, description="该模块下的核心页面列表。")


class SiteMapNode(SemanticModel):
    """产品站点地图中的单个页面节点，贯穿『规划 -> 生成 -> 状态扩展 -> 视觉解析』全生命周期。"""

    id: str = Field(description="站点节点短 ID，例如 pg_home。")
    name: str = Field(description="页面名称（2~8字）。")
    module: str = Field(description="所属信息架构一级模块名称。")
    role: str = Field(default="screen", description="页面角色：home / feed / detail / form / analytics / modal / profile。")
    extent: ScreenExtent = Field(default=ScreenExtent.VIEWPORT, description="viewport 或 scroll。")
    brief: str = Field(description="页面核心功能、数据内容、关键 UI 模块与主操作按钮描述。")
    key_actions: list[str] = Field(default_factory=list, description="页面上用户可执行的主要动作。")
    navigates_to: list[str] = Field(default_factory=list, description="可跳转到的其他页面名称。")
    required_states: list[str] = Field(
        default_factory=lambda: ["empty", "loading", "error"],
        description="该页面需要覆盖的关键交互状态（例如 empty / loading / error / dark / completed）。",
    )
    linked_artboard_id: str | None = Field(default=None, description="已生成的对应画板 ID。")
    status: str = Field(default="planned", description="生命周期状态：planned / designed / reviewed。")


class SiteMapSpec(SemanticModel):
    """完整的产品站点地图与页面覆盖规划。"""

    rationale: str = Field(description="信息架构拆分与页面流转设计依据。")
    nodes: list[SiteMapNode] = Field(default_factory=list, description="产品完整页面节点列表。")


class PlannedStateSpec(SemanticModel):
    """面向特定产品与特定画板量身定制的页面状态设计规范。"""

    state_key: str = Field(description="状态短标识，例如 empty / loading / error / dark / completed / offline / active。")
    title: str = Field(description="中文状态名称，例如 首次使用空状态、弱网加载骨架态。")
    trigger_condition: str = Field(description="用户进入该状态的真实业务触发条件。")
    ui_changes: str = Field(description="该状态下具体的文案、占位图形、数据表现与主恢复操作按钮说明。")
    prompt_directive: str = Field(description="直接喂给图像编译器的精炼英文局部状态转换指令。")


class StateExpansionPlanOutput(SemanticModel):
    """AI 为单个页面规划的完整状态扩展方案。"""

    screen_name: str = Field(description="源页面名称。")
    rationale: str = Field(description="为什么该页面需要覆盖这些状态的产品设计依据。")
    states: list[PlannedStateSpec] = Field(default_factory=list, description="推荐衍生的页面状态清单（2~6项）。")


class ProductSpec(SemanticModel):
    """结构化产品定义模型，由 ai.plan_product 编译并挂接在 Project 上。"""

    name: str = Field(description="产品名称。")
    tagline: str = Field(description="一句话核心定位。")
    brief: str = Field(description="精炼且可指导视觉设计的产品定位与核心场景说明。")
    platform: Platform = Field(default=Platform.MOBILE, description="建议的目标平台。")
    target_users: list[str] = Field(default_factory=list, description="核心目标用户画像。")
    core_jobs: list[str] = Field(default_factory=list, description="用户要完成的核心任务 (JTBD)。")
    constraints: list[str] = Field(default_factory=list, description="全局视觉与交互硬约束（3~5条）。")
    modules: list[ProductModuleSpec] = Field(default_factory=list, description="信息架构模块清单。")
    journeys: list[UserJourneySpec] = Field(default_factory=list, description="核心端到端用户旅程。")
    brand_keywords: list[str] = Field(default_factory=list, description="产品视觉气质关键词（3~5个）。")
    domain_entities: list[DomainEntity] = Field(default_factory=list, description="核心业务对象与字段/样例/状态契约（OOUX）。")
    navigation_shells: list[NavigationShell] = Field(default_factory=list, description="全局导航壳契约（锁定底栏/侧边栏/顶栏规则）。")
    glossary: list[str] = Field(default_factory=list, description="跨页统一业务术语表（如『统一用配速，禁用速度』）。")
    site_map: list[SiteMapNode] = Field(default_factory=list, description="产品站点地图页面清单。")


class ExploreDirectionSpec(SemanticModel):
    name: str = Field(description="方向短名称（4~8字），例如：极简瑞士编辑风。")
    concept: str = Field(description="该方向的核心视觉概念与适用场景判断。")
    palette_hint: str = Field(description="色彩策略（主底色、文字色、强调色）。")
    layout_hint: str = Field(description="布局与信息层级特点。")
    prompt_hint: str = Field(description="直接喂给图像编译器的高密度英文视觉指令。")


class ExplorePlanOutput(SemanticModel):
    rationale: str = Field(description="为什么按这些正交方向进行发散的策略说明。")
    focus_prompt: str = Field(description="提炼后的本次探索主界面切入点。")
    directions: list[ExploreDirectionSpec] = Field(description="定制的正交视觉方向列表。")


class ColorRoleToken(SemanticModel):
    role: str = Field(description="语义角色，例如 background / surface / primary / accent / text / muted / danger。")
    hex: str = Field(description="十六进制色值，例如 #2563EB。")
    usage: str = Field(description="使用规范说明。")


class DesignTokens(SemanticModel):
    """结构化设计系统 Token，由 VLM 从风格锚点或设计系统板提炼。"""

    style_name: str = Field(description="凝练的视觉风格名称。")
    aesthetic_summary: str = Field(description="整体视觉气质与质感总结。")
    color_roles: list[ColorRoleToken] = Field(default_factory=list, description="语义化色板体系。")
    typography_rules: str = Field(description="字体风格、字重对比、数字排版与字阶层级规律。")
    spacing_and_radius: str = Field(description="留白节奏、卡片圆角与网格密度规范。")
    surface_and_elevation: str = Field(description="背景材质、边框、阴影与层次表现规范。")
    icon_and_graphic_style: str = Field(description="图标线宽/填充风格与插画语言。")
    do_rules: list[str] = Field(default_factory=list, description="必须坚持的视觉规范。")
    dont_rules: list[str] = Field(default_factory=list, description="严禁出现的视觉破坏项。")
    components: list[ComponentPatternSpec] = Field(default_factory=list, description="可复用组件契约（变体/状态/槽位）。")
    interaction_patterns: list[str] = Field(default_factory=list, description="全局通用交互模式（如通用加载骨架/弱网报错/危险二次确认），减少重复状态画板。")
    compiled_rules: str = Field(description="可直接注入图像 Prompt 的精炼英文风格约束段落。")


class PlannedScreenItem(SemanticModel):
    name: str = Field(description="页面画板名称（2~8字）。")
    role: str = Field(description="页面角色，例如 home / feed / detail / modal / form / profile / analytics。")
    brief: str = Field(description="页面核心功能、具体 UI 模块、数据内容与主操作按钮描述。")
    extent: ScreenExtent = Field(default=ScreenExtent.VIEWPORT, description="viewport 或 scroll。")
    key_actions: list[str] = Field(default_factory=list, description="页面上用户可点击的主要交互动作。")
    navigates_to: list[str] = Field(default_factory=list, description="从本页可跳转到的其他页面名称。")


class PrototypePlanOutput(SemanticModel):
    flow_name: str = Field(description="本批原型所属的业务流程名称。")
    rationale: str = Field(description="信息架构与页面拆分逻辑说明。")
    screens: list[PlannedScreenItem] = Field(description="建议生成的页面画板列表（1~6页）。")


class UIComponentNode(SemanticModel):
    id: str = Field(description="组件唯一短 ID，例如 cmp_cta_start。")
    name: str = Field(description="组件名称，例如 一键开跑主按钮。")
    kind: str = Field(description="组件类型：button / tab_bar / card / header / input / list_item / chart / badge / nav_back / fab。")
    label: str = Field(default="", description="组件上可见的文案或图标含义。")
    x_pct: float = Field(ge=0.0, le=100.0, description="左上角 X 百分比 (0-100)。")
    y_pct: float = Field(ge=0.0, le=100.0, description="左上角 Y 百分比 (0-100)。")
    w_pct: float = Field(gt=0.0, le=100.0, description="宽度百分比 (0-100)。")
    h_pct: float = Field(gt=0.0, le=100.0, description="高度百分比 (0-100)。")
    interactive: bool = Field(default=False, description="是否可交互点击。")


class InteractiveHotspot(SemanticModel):
    id: str = Field(description="热区唯一短 ID，例如 hs_start_run。")
    label: str = Field(description="热区交互名称，例如 点击「开始跑步」。")
    component_kind: str = Field(default="button", description="承载热区的控件类型。")
    x_pct: float = Field(ge=0.0, le=100.0, description="热区左上角 X 百分比 (0-100)。")
    y_pct: float = Field(ge=0.0, le=100.0, description="热区左上角 Y 百分比 (0-100)。")
    w_pct: float = Field(gt=0.0, le=100.0, description="热区宽度百分比 (0-100)。")
    h_pct: float = Field(gt=0.0, le=100.0, description="热区高度百分比 (0-100)。")
    trigger: HotspotTrigger = Field(default=HotspotTrigger.TAP, description="触发方式。")
    transition: HotspotTransition = Field(default=HotspotTransition.PUSH, description="转场动画语义。")
    target_artboard_id: str | None = Field(default=None, description="若项目中已有目标画板，填写其 artboard_id。")
    target_screen_name: str | None = Field(default=None, description="跳转目标页面名称（已存在或待生成的页面）。")
    rationale: str = Field(default="", description="该跳转的交互逻辑说明。")


class CritiqueIssue(SemanticModel):
    severity: str = Field(description="high / medium / low")
    area: str = Field(description="问题所属区域名称。")
    x_pct: float = Field(ge=0.0, le=100.0, description="问题中心点 X 百分比 (0-100)。")
    y_pct: float = Field(ge=0.0, le=100.0, description="问题中心点 Y 百分比 (0-100)。")
    problem: str = Field(description="具体的视觉或交互问题诊断。")
    suggestion: str = Field(description="可直接用于定位批注迭代的修改建议。")


class DesignCritique(SemanticModel):
    score: float = Field(ge=1.0, le=10.0, description="综合视觉与可用性评分 (1-10)。")
    strengths: list[str] = Field(default_factory=list, description="当前画板的视觉与交互亮点。")
    issues: list[CritiqueIssue] = Field(default_factory=list, description="可定位改进项列表。")


class FlowAuditIssue(SemanticModel):
    category: str = Field(description="问题分类：visual_drift / navigation / data_continuity / hierarchy / spacing。")
    severity: str = Field(description="high / medium / low")
    affected_screens: list[str] = Field(default_factory=list, description="涉及的页面名称列表。")
    problem: str = Field(description="跨页不一致或流程断层的具体问题说明。")
    suggestion: str = Field(description="可直接执行的修复建议。")


class FlowAuditOutput(SemanticModel):
    """多页流程一致性与跨页体验审计报告（由 VLM 同时对比 2–4 张画板产出）。"""

    overall_score: float = Field(ge=1.0, le=10.0, description="跨页整体一致性与流程连贯性评分 (1-10)。")
    summary: str = Field(description="跨页体验与视觉一致性的核心结论。")
    visual_consistency_issues: list[FlowAuditIssue] = Field(default_factory=list, description="跨页视觉风格、导航栏、圆角、色板与字阶漂移问题。")
    navigation_and_data_gaps: list[FlowAuditIssue] = Field(default_factory=list, description="跨页跳转逻辑、信息字段承接与状态断层问题。")
    recommended_actions: list[RecommendedAction] = Field(default_factory=list, description="推荐的批量或定向修复动作。")


class MissingScreenSuggestion(SemanticModel):
    name: str = Field(description="缺失页面名称。")
    brief: str = Field(description="缺失页面核心功能与内容模块。")
    extent: ScreenExtent = Field(default=ScreenExtent.VIEWPORT)
    triggered_by: str = Field(default="", description="由当前页面的哪个热区触发进入。")


class RecommendedAction(SemanticModel):
    title: str = Field(description="推荐下一步操作标题。")
    operation: str = Field(description="对应操作名，例如 studio.iterate / studio.prototype / studio.anchor / studio.system / studio.assets。")
    reason: str = Field(description="为什么建议执行该操作。")


class ArtboardSemantic(SemanticModel):
    """挂接在每个 Artboard 上的完整语义元数据（由 VLM 视觉理解生成）。"""

    summary: str = Field(description="画板内容与产品意图的一句话总结。")
    screen_role: str = Field(description="画板语义角色，例如 home / detail / list / form / modal / exploration / system_board / asset_sheet。")
    visual_style_notes: str = Field(default="", description="观察到的色彩、排版、间距与视觉风格特征。")
    components: list[UIComponentNode] = Field(default_factory=list, description="识别出的主要 UI 组件及其归一化边界框。")
    hotspots: list[InteractiveHotspot] = Field(default_factory=list, description="可点击交互热区及目标跳转关系。")
    critique: DesignCritique | None = Field(default=None, description="专业设计评审与可定位改进点。")
    missing_screens: list[MissingScreenSuggestion] = Field(default_factory=list, description="热区指向但尚未创建的关联页面建议。")
    missing_triggers: list[str] = Field(default_factory=list, description="页面契约要求但画板上漏画的交互入口清单。")
    contract_violations: list[str] = Field(default_factory=list, description="导航壳偏差、高亮 Tab 错误、术语漂移或 StyleDNA 违规项。")
    suggested_states: list[str] = Field(default_factory=list, description="建议衍生的异常/辅助状态（empty/loading/error/dark等）。")
    next_actions: list[RecommendedAction] = Field(default_factory=list, description="面向当前产物的最佳下一步动作建议。")


class PlannedFeedbackPin(SemanticModel):
    x_pct: float = Field(ge=0.0, le=100.0)
    y_pct: float = Field(ge=0.0, le=100.0)
    comment: str


class IteratePlanOutput(SemanticModel):
    rationale: str = Field(description="修改策略拆解说明。")
    change: str | None = Field(default=None, description="精炼后的整体修改指令。")
    pins: list[PlannedFeedbackPin] = Field(default_factory=list, description="精准空间定位批注列表。")
    states: list[str] = Field(default_factory=list, description="建议同步衍生的页面状态。")


class AssetPlanOutput(SemanticModel):
    rationale: str = Field(description="为什么需要这批素材以及它们在产品中的使用场景。")
    category: AssetCategory = Field(default=AssetCategory.ICON)
    items: list[str] = Field(description="结构化素材清单（1~12项）。")
    style_note: str = Field(default="", description="与项目 Style DNA 协同的素材风格约束。")
    canvas_bg: str = Field(default="#FFFFFF", description="隔离底色 Hex。")


# ============================================================================
# Request Contracts
# ============================================================================


class ScreenSpec(Contract):
    name: Text = Field(description="画板名称，例如 首页、信息流、详情页。")
    brief: Text = Field(description="该画板的核心功能、内容模块与关键交互。")
    role: str = Field(default="screen", description="页面语义角色：home / feed / detail / form / analytics / modal / immersive。")
    extent: ScreenExtent = Field(
        default=ScreenExtent.VIEWPORT,
        description="画板高度模式：viewport 为标准一屏，scroll 为可向下滑动的长画板。",
    )
    key_actions: list[str] = Field(default_factory=list, description="本页必须清晰渲染的可交互入口/按钮文案。")
    navigates_to: list[str] = Field(default_factory=list, description="本页可跳转的目标页面名称列表。")
    active_nav_item: str | None = Field(default=None, description="当前页在全局导航栏中应高亮选中的项。")
    forbidden_elements: list[str] = Field(default_factory=list, description="本页严禁出现的元素（如沉浸页禁止画底部 TabBar）。")
    width: Annotated[int, Field(ge=200, le=4096)] | None = Field(
        default=None, description="可选逻辑宽度(px)，省略时按平台默认。"
    )
    height: Annotated[int, Field(ge=200, le=8192)] | None = Field(
        default=None, description="可选逻辑高度(px)，省略时按平台与高度模式默认。"
    )


class BoundingBoxInput(Contract):
    name: Text = Field(description="提取后的元素或画板名称。")
    x: Annotated[int, Field(ge=0)] = Field(description="左上角 X 坐标(px)。")
    y: Annotated[int, Field(ge=0)] = Field(description="左上角 Y 坐标(px)。")
    width: Annotated[int, Field(gt=0)] = Field(description="宽度(px)。")
    height: Annotated[int, Field(gt=0)] = Field(description="高度(px)。")


class GenerationOptions(Contract):
    image_size: ImageSize = Field(
        default=ImageSize.K4, description="生成分辨率档位：1K、2K 或 4K，默认 4K。"
    )
    execute: bool = Field(
        default=True, description="是否立即执行生成；设为 false 仅返回编译后的生成计划预览。"
    )
    async_mode: bool = Field(
        default=False,
        description="是否异步后台执行生成；设为 true 时立即返回 job 与 stream_url，后台自动完成切割与页面同步。",
    )


class ProjectCreate(Contract):
    name: Text = Field(description="产品或项目名称。")
    brief: Text = Field(description="产品定位、目标用户与核心价值。")
    platform: Platform = Field(default=Platform.MOBILE, description="目标端型：mobile、desktop 或 web。")
    constraints: list[Text] = Field(
        default_factory=list, description="全局设计约束，会自动注入后续所有编译任务。"
    )
    product_spec: dict[str, Any] | None = Field(
        default=None, description="可选结构化产品定义模型（可由 ai.plan_product 生成）。"
    )


class ProjectSnapshotRequest(Contract):
    project: Text = Field(description="项目 ID。")


class ProjectSummaryRequest(Contract):
    project: Text = Field(description="项目 ID。")
    include_sheets: bool = Field(
        default=False,
        description="是否在画板清单中包含 4K 合图原稿（默认 false，只返回独立产物，节省 Agent 上下文）。",
    )
    detail: Literal["full", "index"] = Field(
        default="full",
        description="摘要详细程度：full（默认，完整信息，兼容前端与全部单测）或 index（极简高频轮询索引，<4KB）。",
    )


class ExploreRequest(GenerationOptions):
    project: Text = Field(description="所属项目 ID。")
    prompt: Text | None = Field(
        default=None, description="本次探索的切入点或设计问题；省略时直接从产品 brief 发散。"
    )
    count: Annotated[int, Field(ge=1, le=6)] = Field(
        default=3, description="探索方向数量（1-6），系统自动分配正交视觉差异轴。"
    )
    mode: str = Field(
        default="sheet",
        pattern=r"^(sheet|individual)$",
        description="sheet(默认，1 张 4K 画布同时生成多个方向并自动切割，最省成本) 或 individual(逐张精绘)。",
    )
    canvas_bg: HexColor = Field(
        default="#CBD5E1", description="sheet 模式下的高对比隔离底色，确保浅色/深色画板都能精准自动切割。"
    )
    auto_extract: bool = Field(
        default=True, description="sheet 模式下是否自动检测并切割为独立方向画板。"
    )
    parent_artboard: Text | None = Field(
        default=None, description="可选父画板 ID；传入时沿该画板裂变更多变体。"
    )
    reference_artboards: list[Text] = Field(
        default_factory=list,
        max_length=4,
        description="可选多参考图 ID 列表（最多 4 张），用于 Moodboard 风格融合（融合多张探索图或灵感图特征）。",
    )
    hints: list[Text] | None = Field(
        default=None, description="可选自定义差异提示列表，长度需等于 count。"
    )

    @model_validator(mode="after")
    def validate_hints(self) -> ExploreRequest:
        if self.hints is not None and len(self.hints) != self.count:
            raise ValueError("hints 数量必须与 count 一致")
        return self


class AnchorStyleRequest(Contract):
    project: Text = Field(description="项目 ID。")
    artboard: Text = Field(description="作为视觉风格锚点的画板 ID。")
    name: Text = Field(default="主视觉方向", description="风格 DNA 名称。")
    rules: str = Field(
        default="", description="补充的视觉语言说明（色彩、字体、圆角、材质等）。"
    )
    analyze: bool = Field(
        default=False, description="是否同时调用 VLM 视觉分析自动提炼完整 DesignTokens。"
    )


class AcceptStyleRequest(Contract):
    project: Text = Field(description="项目 ID。")
    pages: Annotated[list[Text], Field(min_length=1, max_length=50)] = Field(
        description="确认与当前 active StyleDNA 一致的逻辑页面 ID 列表（1–50 个）。用于人工确认既有页面已是期望风格，免于重绘。"
    )


class PrototypeRequest(GenerationOptions):
    project: Text = Field(description="项目 ID。")
    screens: Annotated[list[ScreenSpec], Field(min_length=1, max_length=6)] = Field(
        description="要生成的页面画板列表。1 个时生成单页或长页；多个时默认合成为多画板流程表。"
    )
    mode: str = Field(
        default="auto",
        pattern=r"^(auto|single|sheet)$",
        description="生成模式：auto(单页直出/多页合成画板表)、single(逐页单独生成)、sheet(强制一图多画板)。",
    )
    canvas_bg: HexColor = Field(
        default="#CBD5E1",
        description="多画板模式下的高对比隔离底色（十六进制），确保浅色与深色页面都能精准自动切割。",
    )
    style_dna: Text | None = Field(
        default=None, description="指定风格 DNA ID；省略时自动继承项目当前默认 StyleDNA。"
    )
    reference_artboards: list[Text] = Field(
        default_factory=list,
        max_length=4,
        description="可选跨页参考画板 ID 列表（最多 4 张），用于继承其他页面的导航结构、卡片组件与数据字段。",
    )
    auto_extract: bool = Field(
        default=True, description="多画板生成完成后，是否自动检测变尺寸画板并拆解为独立页面。"
    )


class FeedbackPin(Contract):
    x_pct: Annotated[float, Field(ge=0.0, le=100.0)] = Field(description="批注点水平位置百分比 (0-100)。")
    y_pct: Annotated[float, Field(ge=0.0, le=100.0)] = Field(description="批注点垂直位置百分比 (0-100)。")
    comment: Text = Field(description="针对该局部区域的修改反馈或扩展需求。")


class StateDirectiveInput(Contract):
    state_key: Text = Field(description="状态短标识，例如 empty / loading / error / dark / completed。")
    title: str = Field(default="", description="中文状态标题。")
    prompt_directive: Text = Field(description="该状态的具体视觉与交互转换指令。")


class IterateRequest(GenerationOptions):
    artboard: Text = Field(description="要迭代或衍生状态的源画板 ID。")
    change: Text | None = Field(
        default=None, description="整体或局部修改要求（与 states / state_specs / pins 任意组合）。"
    )
    pins: list[FeedbackPin] = Field(
        default_factory=list,
        description="Figma 风格画板定位批注列表，系统会自动编译为精确空间位置修改指令。",
    )
    states: list[Text] = Field(
        default_factory=list,
        description="要衍生的页面状态列表，例如 ['empty', 'error', 'loading', 'dark'] 或自定义状态描述。",
    )
    state_specs: list[StateDirectiveInput] = Field(
        default_factory=list,
        description="结构化状态指令列表（可由 ai.plan_states 生成），优先级高于简单 states。",
    )

    @model_validator(mode="after")
    def require_intent(self) -> IterateRequest:
        if not self.change and not self.states and not self.state_specs and not self.pins:
            raise ValueError("必须提供 change、pins（定位批注）、states 或 state_specs 之一")
        return self


class FeedbackAddRequest(Contract):
    artboard: Text = Field(description="目标画板 ID。")
    x_pct: Annotated[float, Field(ge=0.0, le=100.0)] = Field(description="水平位置百分比 (0-100)。")
    y_pct: Annotated[float, Field(ge=0.0, le=100.0)] = Field(description="垂直位置百分比 (0-100)。")
    comment: Text = Field(description="批注内容。")
    author: Text = Field(default="designer", description="批注人标识。")


class SystemBoardRequest(GenerationOptions):
    project: Text = Field(description="项目 ID。")
    artboard: Text | None = Field(
        default=None, description="作为设计系统来源的画板 ID；省略时使用当前默认 StyleDNA 锚点图。"
    )
    reference_artboards: list[Text] = Field(
        default_factory=list,
        max_length=4,
        description="可选多页参考画板 ID 列表（最多 4 张），用于从多个代表页面聚合提炼完整设计系统组件。",
    )
    sections: list[Text] = Field(
        default_factory=lambda: ["colors", "typography", "buttons", "cards", "inputs", "icons"],
        description="设计系统板包含的模块。",
    )
    auto_extract_components: bool = Field(
        default=False, description="是否同时自动切分设计系统板中的独立组件元素。"
    )


class AssetSheetRequest(GenerationOptions):
    project: Text = Field(description="项目 ID。")
    category: AssetCategory = Field(
        default=AssetCategory.ICON,
        description="素材类别：icon、widget、illustration、tutorial、component、sticker、object。",
    )
    items: Annotated[list[Text], Field(min_length=1, max_length=16)] = Field(
        description="要一次性在一张隔离画布上生成的同风格素材列表。"
    )
    style_note: str = Field(
        default="", description="可选风格补充（如 极简线性、3D 磨砂玻璃、暖纸扁平插画）。"
    )
    canvas_bg: HexColor = Field(
        default="#FFFFFF", description="素材隔离底色，默认纯白 #FFFFFF，便于自动检测与去背。"
    )
    style_dna: Text | None = Field(
        default=None, description="可选风格 DNA ID；省略时自动继承项目默认风格。"
    )
    reference_artboard: Text | None = Field(
        default=None, description="可选额外参考画板 ID。"
    )
    auto_extract: bool = Field(
        default=True, description="生成完成后是否自动检测所有元素边界并拆解为独立素材。"
    )
    remove_bg: bool = Field(
        default=True, description="自动提取时是否同步执行本地去背输出透明 PNG。"
    )


class DetectRequest(Contract):
    artboard: Text = Field(description="要预览视觉检测框的源画板 ID。")
    tolerance: Annotated[int, Field(ge=4, le=80)] = Field(
        default=24, description="背景色容差（4-80）。"
    )
    min_area_ratio: Annotated[float, Field(gt=0.0005, lt=0.5)] = Field(
        default=0.003, description="最小元素面积占比。"
    )


class ExtractRequest(Contract):
    artboard: Text = Field(description="要拆解的源画板 ID（如多画板流程表或素材表）。")
    target: str = Field(
        default="auto",
        pattern=r"^(auto|artboards|assets)$",
        description="拆解产物类型：auto(按源画板类型自动决定)、artboards(独立页面画板)、assets(独立素材)。",
    )
    boxes: list[BoundingBoxInput] | None = Field(
        default=None, description="可选手动/微调后的边界框列表；省略时自动视觉检测。"
    )
    labels: list[Text] | None = Field(
        default=None, description="可选按阅读顺序赋予检测结果的名称列表。"
    )
    remove_bg: bool = Field(default=False, description="提取后是否执行去背生成透明 PNG。")
    tolerance: Annotated[int, Field(ge=4, le=80)] = Field(
        default=24, description="背景色检测容差（4-80），默认 24。"
    )
    min_area_ratio: Annotated[float, Field(gt=0.0005, lt=0.5)] = Field(
        default=0.003, description="最小有效元素面积占比，过滤噪点。"
    )


class MattingRequest(Contract):
    asset: Text | None = Field(default=None, description="要执行去背的素材 ID。")
    artboard: Text | None = Field(default=None, description="要执行去背的画板 ID。")
    tolerance: Annotated[int, Field(ge=4, le=90)] = Field(
        default=26, description="边缘去背色差容差，默认 26。"
    )
    feather: Annotated[int, Field(ge=0, le=40)] = Field(
        default=14, description="边缘柔化过渡带宽度，默认 14。"
    )

    @model_validator(mode="after")
    def require_target(self) -> MattingRequest:
        if bool(self.asset) == bool(self.artboard):
            raise ValueError("asset 与 artboard 必须且只能传一个")
        return self


class ExportRequest(Contract):
    project: Text = Field(description="项目 ID。")
    assets: list[Text] = Field(
        default_factory=list, description="要导出的素材 ID 列表；留空则导出该项目全部素材。"
    )
    format: str = Field(
        default="bundle",
        pattern=r"^(bundle|sprite)$",
        description="导出格式：bundle(命名透明PNG+JSON+ZIP) 或 sprite(精灵图集PNG+坐标JSON)。",
    )
    cell_size: Annotated[int, Field(ge=32, le=1024)] = Field(
        default=256, description="sprite 模式下的单格尺寸(px)。"
    )
    columns: Annotated[int, Field(ge=1, le=16)] = Field(
        default=4, description="sprite 模式下的列数。"
    )
    prefer_transparent: bool = Field(
        default=True, description="优先使用已去背的透明版本。"
    )


class ArtboardUpdateRequest(Contract):
    artboard: Text = Field(description="画板 ID。")
    name: Text | None = Field(default=None, description="新名称。")
    status: ArtboardStatus | None = Field(default=None, description="状态：candidate、pinned 或 archived。")
    x: float | None = Field(default=None, description="画布 X 坐标。")
    y: float | None = Field(default=None, description="画布 Y 坐标。")


class ArtboardImportRequest(Contract):
    project: Text = Field(description="所属项目 ID。")
    source: Text = Field(description="本地图片路径或公网 HTTP(S) 图片 URL。")
    name: Text = Field(default="参考图", description="画板名称。")
    kind: ArtboardKind = Field(default=ArtboardKind.IMPORTED, description="画板类型。")


class JobRequest(Contract):
    job: Text = Field(description="任务 ID。")


class JobRetryRequest(Contract):
    job: Text = Field(description="任务 ID。")
    include_unknown: bool = Field(
        default=False,
        description="是否显式重试状态为 unknown 的子任务（默认 false 以防重复扣费；核对后可设为 true 强制重试）。",
    )


class JobCancelRequest(Contract):
    job: Text = Field(description="要取消的任务 ID。")


# ============================================================================
# Semantic Intelligence & Interactive Prototype Request Contracts (v3)
# ============================================================================


class PlanProductRequest(Contract):
    idea: Text = Field(description="自然语言产品想法、需求描述或草稿文档。")
    name: Text | None = Field(default=None, description="可选产品/项目名称；省略时由模型从想法中提炼。")
    platform: Platform | None = Field(default=None, description="可选目标平台偏好；省略时由模型推断。")
    create_project: bool = Field(default=False, description="是否直接基于梳理结果创建 Project 入库。")
    project: Text | None = Field(default=None, description="可选已有项目 ID；传入时将生成的 ProductSpec 挂载更新到该项目。")
    async_mode: bool = Field(default=False, description="为 true 且指定 project 或 create_project=true 时后台异步执行并立即返回 job 与 stream_url。")


class PlanExploreRequest(Contract):
    project: Text = Field(description="项目 ID。")
    idea: str = Field(default="", description="可选探索想法或侧重点；留空则基于项目定位与信息架构自动规划。")
    count: Annotated[int, Field(ge=1, le=6)] = Field(default=3, description="规划的正交视觉方向数量。")
    mode: str = Field(
        default="sheet",
        pattern=r"^(sheet|individual)$",
        description="生成模式：sheet(单张4K合图低成本快速对比) 或 individual(各方向独立出图，物理杜绝跨方向串色与骨架趋同)。",
    )
    parent_artboard: Text | None = Field(default=None, description="可选父画板 ID，沿其进行变体裂变规划。")
    execute_generation: bool = Field(default=False, description="规划完成后是否立即调用 studio.explore 执行生成。")
    async_mode: bool = Field(
        default=False,
        description="当 execute_generation=true 时是否异步后台执行生成；设为 true 时立即返回 job 与 stream_url，后台自动完成切割与同步。",
    )


class PlanPrototypeRequest(Contract):
    project: Text = Field(description="项目 ID。")
    pages: Annotated[list[Text], Field(max_length=6)] = Field(
        default_factory=list,
        description="可选精确指定要设计的 Page ID 列表；传入时直接按这些页面生成主视觉原型（engine=sitemap），不再调用 LLM 重新规划。",
    )
    idea: str = Field(default="", description="自然语言描述想补全的业务流程或页面（留空则自动规划核心闭环）。")
    count: Annotated[int, Field(ge=1, le=6)] = Field(default=3, description="建议本次生成的页面数量（1-6）。")
    reference_artboards: list[Text] = Field(
        default_factory=list,
        max_length=4,
        description="可选跨页参考画板 ID 列表，规划与生成时自动参考这些页面的信息结构与组件语言。",
    )
    execute_generation: bool = Field(default=False, description="规划完成后是否立即调用 studio.prototype 执行生成。")
    async_mode: bool = Field(
        default=False,
        description="当 execute_generation=true 时是否异步后台执行生成；设为 true 时立即返回 job 与 stream_url，后台自动完成切割与页面同步。",
    )


class PlanIterateRequest(Contract):
    artboard: Text = Field(description="目标画板 ID。")
    idea: Text = Field(description="自然语言修改想法，例如：顶部数据太拥挤，把开跑按钮放到底部并补一个空状态。")
    execute_generation: bool = Field(default=False, description="规划完成后是否立即调用 studio.iterate 执行生成。")
    async_mode: bool = Field(
        default=False,
        description="当 execute_generation=true 时是否异步后台执行生成；设为 true 时立即返回 job 与 stream_url。",
    )


class PlanAssetsRequest(Contract):
    project: Text = Field(description="项目 ID。")
    idea: str = Field(default="", description="想生产的素材方向（图标/教学图/插画/徽章等），留空则结合页面自动推荐。")
    category: AssetCategory | None = Field(default=None, description="可选限定素材类别。")
    count: Annotated[int, Field(ge=1, le=12)] = Field(default=4, description="规划素材数量。")
    execute_generation: bool = Field(default=False, description="规划完成后是否立即调用 studio.assets 执行生成。")
    async_mode: bool = Field(
        default=False,
        description="当 execute_generation=true 时是否异步后台执行生成；设为 true 时立即返回 job 与 stream_url，后台自动完成切图与去背。",
    )


class AnalyzeArtboardRequest(Contract):
    artboard: Text = Field(description="要执行 VLM 视觉语义解析的画板 ID。")
    sync_links: bool = Field(default=True, description="是否将识别出的交互热区自动同步到项目原型跳转图。")
    goal: str = Field(default="", description="可选额外评审或解析关注点。")
    async_mode: bool = Field(default=False, description="为 true 时后台异步执行 VLM 语义解析并立即返回 job 与 stream_url。")


class AnalyzeStyleRequest(Contract):
    project: Text = Field(description="项目 ID。")
    artboard: Text = Field(description="要提炼结构化设计 Token 的主画板 ID。")
    reference_artboards: list[Text] = Field(
        default_factory=list,
        max_length=3,
        description="可选额外参考画板 ID 列表，用于聚合多页组件提炼更完整的设计 Token。",
    )
    style_id: Text | None = Field(default=None, description="可选指定要更新的 StyleDNA ID；省略时自动更新或创建。")
    name: str = Field(default="", description="可选风格名称。")


class PrototypeLinkUpsertRequest(Contract):
    project: Text = Field(description="项目 ID。")
    source_artboard: Text = Field(description="源页面画板 ID。")
    target_artboard: Text | None = Field(default=None, description="目标页面画板 ID（可为空，表示指向待生成页面）。")
    target_screen_name: str | None = Field(default=None, description="目标页面名称。")
    hotspot_id: str | None = Field(default=None, description="热区 ID（传已有 ID 则更新）。")
    label: Text = Field(description="热区标签，例如 点击「训练计划」Tab。")
    trigger: HotspotTrigger = Field(default=HotspotTrigger.TAP)
    transition: HotspotTransition = Field(default=HotspotTransition.PUSH)
    x_pct: Annotated[float, Field(ge=0.0, le=100.0)]
    y_pct: Annotated[float, Field(ge=0.0, le=100.0)]
    w_pct: Annotated[float, Field(gt=0.0, le=100.0)]
    h_pct: Annotated[float, Field(gt=0.0, le=100.0)]


class PrototypeLinkDeleteRequest(Contract):
    link: Text = Field(description="原型链接 ID。")


class PrototypeLinkResolveRequest(Contract):
    project: Text = Field(description="项目 ID。")
    mode: str = Field(
        default="create_pages",
        pattern=r"^(create_pages|unbind)$",
        description="create_pages: 为热区指向但站点地图不存在的目标补建 Page（随后进入生成计划）；unbind: 移除这些悬空热区。",
    )
    targets: list[Text] = Field(
        default_factory=list,
        description="可选指定要处理的目标页面名称列表；省略则处理全部未绑定热区目标。",
    )


class PrototypeFlowRequest(Contract):
    project: Text = Field(description="项目 ID。")
    entry_artboard: Text | None = Field(default=None, description="可选指定演示入口画板 ID。")


class PrototypeExportRequest(Contract):
    project: Text = Field(description="项目 ID。")
    entry_artboard: Text | None = Field(default=None, description="可选指定导出原型的入口画板 ID。")


class PlanSiteMapRequest(Contract):
    project: Text = Field(description="项目 ID。")
    idea: str = Field(default="", description="可选补充或调整站点地图的想法（留空则基于 ProductSpec 与已有页面全量梳理）。")
    sync_to_project: bool = Field(
        default=True,
        description="是否将梳理好的 SiteMap 同步到一等 Page 表（project.product_spec.site_map 只是 Page 表的只读投影）。",
    )


class PlanStatesRequest(Contract):
    artboard: Text = Field(description="要扩展交互状态的源页面画板 ID。")
    idea: str = Field(default="", description="可选自然语言状态扩展要求，例如：补齐首次空态、弱网错态与深色模式。")
    states: list[Text] = Field(default_factory=list, description="可选指定优先规划的状态键名列表。")
    execute_generation: bool = Field(default=False, description="规划完成后是否立即调用 studio.iterate 批量生成状态画板。")
    async_mode: bool = Field(
        default=False,
        description="当 execute_generation=true 时是否异步后台执行生成；设为 true 时立即返回 job 与 stream_url。",
    )


class StudioLayoutRequest(Contract):
    project: Text = Field(description="项目 ID。")
    stage: str = Field(
        default="all",
        pattern=r"^(all|explore|prototype|system|assets)$",
        description="要自动整理画布布局的分区，默认全部整理。",
    )


class PageUpsertRequest(Contract):
    project: Text = Field(description="项目 ID。")
    page: Text | None = Field(default=None, description="可选已有 Page ID；传入则更新，省略则按名称匹配或新建。")
    name: Text = Field(description="逻辑页面名称，例如 今日概览。")
    module: Text = Field(default="核心模块", description="所属信息架构一级模块。")
    role: Text = Field(default="screen", description="页面角色：home / feed / detail / form / analytics / modal / profile。")
    extent: ScreenExtent = Field(default=ScreenExtent.VIEWPORT, description="viewport 或 scroll。")
    brief: str = Field(default="", description="页面核心功能、数据与主操作说明。")
    key_actions: list[Text] = Field(default_factory=list, description="页面核心用户动作列表。")
    navigates_to: list[Text] = Field(default_factory=list, description="逻辑跳转目标页名称列表。")
    required_states: list[Text] = Field(
        default_factory=lambda: ["empty", "loading", "error"],
        description="该页面要求覆盖的交互状态清单。",
    )
    blueprint: PageBlueprint | None = Field(
        default=None,
        description="可选结构化页面蓝图（表面类型/弹层宿主/导航壳/分区骨架/分类状态规格）。",
    )


class PageAdoptRequest(Contract):
    artboard: Text = Field(description="要采纳为页面主版本的画板 ID。")
    page: Text | None = Field(default=None, description="可选目标 Page ID；省略时自动沿用画板所属 Page 或按名称匹配/创建。")
    approve: bool = Field(default=False, description="是否同时将该页面状态标记为 approved（定稿）。")


class FlowTransitionInput(Contract):
    id: Text | None = Field(default=None, description="可选既有流转边 ID。")
    source_page: Text = Field(description="源页面 ID 或精确名称。")
    target_page: Text | None = Field(default=None, description="目标页面 ID 或精确名称；终止节点可为空。")
    action_label: Text = Field(description="触发该流转的可见交互控件文案，例如 点击「开始冲煮」。")
    trigger: HotspotTrigger = Field(default=HotspotTrigger.TAP, description="触发方式。")
    source_state_key: str = Field(default="default", description="源页面状态标识。")
    target_state_key: str = Field(default="default", description="目标页面状态标识。")
    condition: str = Field(default="", description="分支守卫条件，例如 logged_in / !logged_in。")
    data_payload: list[str] = Field(default_factory=list, description="跨页传递的实体或字段上下文，例如 ['bean_id', 'recipe_id']。")
    transition_kind: HotspotTransition = Field(default=HotspotTransition.PUSH, description="转场类型。")


class FlowUpsertRequest(Contract):
    project: Text = Field(description="项目 ID。")
    flow: Text | None = Field(default=None, description="可选既有 UserFlow ID；传入则更新，省略则按名称匹配或新建。")
    name: Text = Field(description="业务流程名称，例如 核心冲煮与分享闭环。")
    goal: str = Field(default="", description="用户在该流程中要达成的核心目标。")
    persona: str = Field(default="", description="目标角色/用户画像。")
    priority: str = Field(default="P0", pattern=r"^(P0|P1|P2)$", description="切片交付优先级：P0 / P1 / P2。")
    entry_page: Text | None = Field(default=None, description="入口页面 ID 或名称。")
    transitions: list[FlowTransitionInput] | None = Field(default=None, description="该流程的有向交互流转边列表。")


class FlowListRequest(Contract):
    project: Text = Field(description="项目 ID。")


class FlowDeleteRequest(Contract):
    flow: Text = Field(description="要删除的 UserFlow ID。")


class DesignLintRequest(Contract):
    project: Text = Field(description="项目 ID。")


class DesignStaleNodesRequest(Contract):
    project: Text = Field(description="项目 ID。")


class DesignRecompileStaleRequest(Contract):
    project: Text = Field(description="项目 ID。")
    pages: list[str] = Field(
        default_factory=list,
        description="可选指定仅重编哪些页面（Page ID 或名称）；为空时重编全部过期主画板。",
    )
    dry_run: bool = Field(default=False, description="为 true 时仅返回受影响页面与重编计划，不触发图像生成。")
    async_mode: bool = Field(default=False, description="为 true 时异步提交重编任务并立即返回。")


class DesignResolveCritiquesRequest(Contract):
    project: Text = Field(description="项目 ID。")
    artboards: list[str] = Field(
        default_factory=list,
        description="可选限定仅修复哪些画板 ID；为空时自动聚合项目内全部带未解决 critique 的画板。",
    )
    auto_adopt: bool = Field(default=True, description="同步执行完成后是否自动采纳新画板为页面主版本。")
    dry_run: bool = Field(default=False, description="为 true 时仅返回待修复画板与批注分组计划，不触发生成。")
    async_mode: bool = Field(default=False, description="为 true 时异步提交迭代任务并立即返回。")


class BlockUpsertRequest(Contract):
    project: Text = Field(description="项目 ID。")
    block: Text | None = Field(default=None, description="可选既有 DesignBlock ID；传入则更新，省略则按名称匹配或新建。")
    name: Text = Field(description="业务块或组件名称，例如 冲煮配方卡片 / 筛选工具栏。")
    category: str = Field(
        default="business_block",
        pattern=r"^(business_block|component|navigation|feedback|data_display)$",
        description="类别：business_block / component / navigation / feedback / data_display。",
    )
    description: str = Field(default="", description="业务块职责与承载信息说明。")
    bound_entities: list[str] = Field(default_factory=list, description="绑定的 DomainEntity 名称或 ID（数据驱动真源）。")
    slots: list[str] = Field(default_factory=list, description="内部信息槽位，例如 title / metrics_row / badge / primary_cta。")
    variants: list[str] = Field(default_factory=list, description="变体列表，例如 compact / expanded / dark。")
    states: list[str] = Field(default_factory=list, description="状态列表，例如 default / selected / empty / loading。")
    usage_rules: str = Field(default="", description="跨页复用约束与视觉一致性规则。")
    reference_artboard: Text | None = Field(default=None, description="可选视觉真源画板 ID；编译引用该业务块的页面时自动挂载为 COMPONENT_PATTERN。")
    crop_bbox: dict[str, float] | None = Field(
        default=None,
        description="可选局部裁切百分比框 {x_pct, y_pct, w_pct, h_pct}（0–100）；传入时自动从 reference_artboard 裁切独立高清业务块 PNG 作为视觉真源。",
    )
    status: str = Field(
        default="canonical",
        pattern=r"^(draft|canonical|deprecated)$",
        description="状态：draft / canonical（已定稿，自动注入编译）/ deprecated。",
    )


class BlockListRequest(Contract):
    project: Text = Field(description="项目 ID。")
    status: str | None = Field(default=None, pattern=r"^(draft|canonical|deprecated)$", description="可选按状态过滤。")


class BlockDeleteRequest(Contract):
    block: Text = Field(description="要删除的 DesignBlock ID。")


class ReviewRecordRequest(Contract):
    project: Text = Field(description="项目 ID。")
    summary: Text = Field(description="视觉评审意见、问题或明确的设计决策结论。")
    artboard: Text | None = Field(default=None, description="可选关联画板 ID。")
    page: Text | None = Field(default=None, description="可选关联逻辑页面 ID 或名称。")
    block: Text | None = Field(default=None, description="可选关联业务块 DesignBlock ID。")
    author: str = Field(default="human", pattern=r"^(human|agent|vlm)$", description="反馈来源：human / agent / vlm。")
    kind: str = Field(
        default="critique",
        pattern=r"^(critique|decision|preference|directive)$",
        description="类型：critique(待改问题) / decision(已拍板取舍) / preference(审美偏好) / directive(全局硬规则)。",
    )
    severity: str = Field(default="medium", pattern=r"^(high|medium|low)$", description="严重度或优先级：high / medium / low。")
    rationale: str = Field(default="", description="决策理由、对比依据或期望调整方向。")
    x_pct: Annotated[float, Field(ge=0.0, le=100.0)] | None = Field(default=None, description="可选画板 X 百分比坐标。")
    y_pct: Annotated[float, Field(ge=0.0, le=100.0)] | None = Field(default=None, description="可选画板 Y 百分比坐标。")


class ReviewListRequest(Contract):
    project: Text = Field(description="项目 ID。")
    status: str | None = Field(default=None, pattern=r"^(open|resolved|superseded)$", description="可选按状态过滤。")
    kind: str | None = Field(default=None, pattern=r"^(critique|decision|preference|directive)$", description="可选按类型过滤。")
    artboard: Text | None = Field(default=None, description="可选按画板过滤。")
    page: Text | None = Field(default=None, description="可选按页面过滤。")


class ReviewResolveRequest(Contract):
    review: Text = Field(description="要更新状态的 DesignReview ID。")
    status: str = Field(default="resolved", pattern=r"^(open|resolved|superseded)$", description="目标状态：resolved / superseded / open。")
    resolved_by_artboard: Text | None = Field(default=None, description="可选解决该反馈的新画板 ID。")
    rationale: str | None = Field(default=None, description="可选补充解决说明或新决策依据。")


class ReviewVerifyImplementationRequest(Contract):
    project: Text = Field(description="项目 ID。")
    page: Text = Field(description="目标逻辑页面 ID 或名称（需已有主画板）。")
    image_path: Text = Field(description="本地前端实现截屏文件路径（PNG/JPEG/WebP）。")
    goal: str = Field(default="", description="可选额外验收关注点（如间距、配色、排版、按钮状态）。")
    record_critiques: bool = Field(default=True, description="是否将检出的视觉偏差自动落库为 DesignReview(kind='critique', author='vlm')。")


class SnapshotCreateRequest(Contract):
    project: Text = Field(description="项目 ID。")
    label: Text = Field(description="里程碑快照标签，例如 v1.0 / 评审前基线。")
    note: str = Field(default="", description="可选版本说明。")


class SnapshotListRequest(Contract):
    project: Text = Field(description="项目 ID。")


class SnapshotDiffRequest(Contract):
    project: Text = Field(description="项目 ID。")
    base_snapshot: Text = Field(description="基线快照 ID（snap_xxx）。")
    target_snapshot: Text | None = Field(
        default=None,
        description="目标快照 ID；省略时自动与当前实时项目状态对比。",
    )


class SnapshotRestoreRequest(Contract):
    project: Text = Field(description="项目 ID。")
    snapshot: Text = Field(description="要回滚恢复的目标快照 ID（snap_xxx）。")


class PageListRequest(Contract):
    project: Text = Field(description="项目 ID。")


class AuditFlowRequest(Contract):
    project: Text = Field(description="项目 ID。")
    artboards: Annotated[list[Text], Field(min_length=2, max_length=6)] = Field(
        description="要进行跨页一致性与流程连贯性审计的画板 ID 列表（2–6 张）。"
    )
    goal: str = Field(default="", description="可选额外审计关注点（如底部导航一致性、数据字段承接、暗色对比度）。")


class BatchTransformRequest(GenerationOptions):
    project: Text = Field(description="项目 ID。")
    artboards: Annotated[list[Text], Field(min_length=1, max_length=4)] = Field(
        description="要执行同一全局变换的源画板 ID 列表（1–4 张，支持 4K 合图批处理确保跨页绝对一致）。"
    )
    change: Text | None = Field(
        default=None, description="跨页统一执行的全局视觉或结构修改指令（如：将底部 4 Tab 统一精简为 3 Tab）。"
    )
    state: Text | None = Field(
        default=None, description="跨页统一衍生的目标状态（如：dark / empty / loading / error）。"
    )
    mode: str = Field(
        default="sheet",
        pattern=r"^(sheet|individual)$",
        description="sheet(默认，多页同张 4K 合图变换并自动切割，跨页风格最一致且省成本) 或 individual(逐页精绘)。",
    )
    canvas_bg: HexColor = Field(default="#CBD5E1", description="sheet 模式下的隔离底色。")
    auto_extract: bool = Field(default=True, description="sheet 模式下是否自动切割为独立画板并回挂对应父血缘与 Page。")
    adopt: bool = Field(default=False, description="非状态衍生场景下，是否自动将变换后的新画板采纳为各 Page 主版本。")

    @model_validator(mode="after")
    def require_transform(self) -> BatchTransformRequest:
        if not self.change and not self.state:
            raise ValueError("必须提供 change（统一修改指令）或 state（统一衍生状态）之一")
        return self


class BatchArtboardActionRequest(Contract):
    project: Text = Field(description="项目 ID。")
    artboards: Annotated[list[Text], Field(min_length=1, max_length=12)] = Field(
        description="要批量治理的画板 ID 列表（1–12 张）。"
    )
    action: str = Field(
        pattern=r"^(analyze|archive|pin|candidate)$",
        description="批量治理动作：analyze(批量 VLM 视觉解析与同步热区)、archive(批量归档)、pin(批量钉选)、candidate(恢复候选)。",
    )


class AgentSessionCreateRequest(Contract):
    project: Text | None = Field(default=None, description="可选绑定的项目 ID。")
    title: str = Field(default="新设计会话", description="会话标题。")


class AgentSessionListRequest(Contract):
    project: Text | None = Field(default=None, description="按项目 ID 过滤会话；省略则返回全部会话。")


class AgentSessionGetRequest(Contract):
    session: Text = Field(description="会话 ID。")


class AgentSessionDeleteRequest(Contract):
    session: Text = Field(description="要删除的会话 ID。")


class AgentChatRequest(Contract):
    message: Text = Field(description="用户给 Design Copilot 的自然语言设计指令或问题。")
    session: Text | None = Field(default=None, description="可选已有会话 ID；省略时自动创建新持久化会话。")
    project: Text | None = Field(default=None, description="当前活跃项目 ID（可选）。")
    selected_artboards: list[Text] = Field(
        default_factory=list,
        max_length=12,
        description="当前画布上选中的画板 ID 列表（作为 Agent 触发指针，Agent 可按需深入拉取图片与语义）。",
    )
    stage: str | None = Field(default=None, description="当前画布所在阶段视图（explore/prototype/system/assets/all）。")
    max_turns: Annotated[int, Field(ge=1, le=30)] | None = Field(default=None, description="单轮最大自主工具步数；省略时使用 config.toml 的 intelligence.copilot_max_turns。")


class ConfigUpdateRequest(Contract):
    ui: dict[str, Any] | None = Field(default=None, description="外观与画布偏好（theme/canvas_surface/canvas_grid/show_proto_links/show_sheets/show_minimap/auto_fit_on_stage_switch）。")
    defaults: dict[str, Any] | None = Field(default=None, description="创作表单默认参数（platform/image_size/explore_count/explore_mode/auto_extract/async_mode/default_states/copy_language）。")
    provider: dict[str, Any] | None = Field(default=None, description="生图引擎配置（name/model/base_url/api_key_file；不支持通过 UI 写入 api_key）。")
    intelligence: dict[str, Any] | None = Field(default=None, description="智能引擎与 Copilot 配置（mode/base_url/text_model/vision_model/max_tokens/copilot_max_turns/copilot_temperature）。")
    vision: dict[str, Any] | None = Field(default=None, description="本地视觉抠图引擎配置（mode/rembg_model/offline）。")
    workspace: dict[str, Any] | None = Field(default=None, description="工作区配置（max_upload_mb）。")


class ConfigResetRequest(Contract):
    section: Literal["ui", "defaults", "provider", "intelligence", "vision", "workspace"] | None = Field(
        default=None,
        description="可选指定要恢复默认值的配置段；省略则重置全部配置段（保留 provider.api_key 与未知段）。",
    )


class ConfigTestRequest(Contract):
    target: Literal["all", "provider", "intelligence"] = Field(
        default="all",
        description="要探测连通性的目标引擎：all / provider / intelligence。",
    )

