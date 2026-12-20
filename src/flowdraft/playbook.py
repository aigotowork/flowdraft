"""Agent Design Playbook v5: Production Product-Design Ontology, Decision Matrix, Workflows & Quality Gates."""

from __future__ import annotations

PLAYBOOK = {
    "mission": (
        "FlowDraft 是面向真实产品研发的双引擎视觉设计编译器与可交互原型工坊。"
        "不要把模型当成无状态抽卡工具，而是围绕 8 个一等领域对象维护可追溯、可演进、可交付的完整产品设计系统。"
    ),
    "operating_loop": [
        "唯一咨询源：project.summary 返回 readiness（G1–G5 门禁、completion、current_stage）、next_recommended_steps 与 deliverables；每完成一步立即重新读取摘要。",
        "按 next_recommended_steps 顺序推进：每项自带可直接透传的 operation + payload；操作失败时读取错误回执的 hint 修正参数后重试。",
        "完成判据：readiness.completion == 100 且 G1–G5 全部 passed；核对 deliverables 中最新 prototype 交付链接可打开（prototype.html / design-tokens.css / tokens.w3c.json / design-system.html / handoff.json）。",
        "v6 契约闭环：画图前用 design.lint 做 0 像素静态校验（术语/导航壳/分支守卫/动作对齐），用 inspect.screen_context / inspect.flow_context / inspect.design_memory 一跳拉取完整上下文与决策记忆；ai.analyze_artboard 后若出现 missing_triggers 或 contract_violations，立即走 ai.plan_iterate 精修闭环。",
        "复杂产品演进闭环（数据驱动 + 业务块驱动 + 决策记忆）：(1) 先锁定 DomainEntity 与可复用 DesignBlock（绑定实体与视觉真源画板）；(2) 多方向探索与版本对比后，用 review.record(kind='decision'|'directive') 沉淀取舍理由；(3) 每次视觉审阅发现问题先记录 review.record(kind='critique')，迭代采纳后 review.resolve 闭环；后续编译自动继承业务块真源与已拍板决策。",
        "缺口处理：未设计 Page → ai.plan_prototype(pages=[...])；悬空跳转目标 → prototype.link_resolve(mode='create_pages'|'unbind')；描述型 required_states 由 normalize_state_key 统一匹配后再用 ai.plan_states 补齐；G2 风格漂移（summary.style_drift / G2.evidence.drifted）→ 有同风格候选直接 page.adopt，否则 studio.batch_transform(adopt=true) 批量重绘；仅当用户确认既有页面已是期望风格时才用 studio.accept_style 接受为同风格。",
    ],
    "ontology": {
        "entities": {
            "Project": "产品顶层容器，承载定位、端型、硬约束与 ProductSpec（JTBD、信息架构模块、核心旅程）。",
            "Page": "产品逻辑页面（一等站点地图节点，表 pages），独立于画板版本存在；持有 brief、required_states、status 与当前采纳主画板 primary_artboard_id。",
            "StyleDNA": "项目视觉契约，绑定风格锚点图、主色板与 VLM 提炼的结构化 DesignTokens（色板角色/字阶/圆角间距/Do-Don't），自动注入后续全部编译。",
            "Artboard": "具体视觉产出（探索方向/页面版本/衍生状态/设计系统板/素材表），显式关联 page_id（所属逻辑页面）、parent_id（血缘版本）与 style_id（生成所依据的风格）。",
            "UserFlow": "一等业务交互流程（表 user_flows / flow_transitions），表达有向跳转、分支守卫条件与跨页数据传递，并支持按 Flow 切片独立评估 S1–S4 与 design.lint 静态校验。",
            "DesignBlock": "一等可复用业务块/组件契约（表 design_blocks），绑定 DomainEntity、槽位/变体/状态与视觉真源画板 reference_artboard_id；编译引用页面时自动装配为 COMPONENT_PATTERN 视觉参考。",
            "DesignReview": "一等视觉评审与设计决策记忆（表 design_reviews），承载 human/agent/vlm 的 critique/decision/preference/directive，跨轮自动注入规划与迭代，避免反复返工或审美退化。",
            "PrototypeLink": "可点击交互热区（x_pct/y_pct/w_pct/h_pct），同时关联逻辑目标 target_page_id、物理画板 target_artboard_id 与预期流转 transition_id；当目标 Page 采纳新版本时自动跟随更新。",
            "Asset": "从纯色隔离底切割并去背的透明 PNG 资产（icon/widget/illustration/tutorial/sticker），绑定 style_id 与源画板。",
            "Job": "异步图像编译与执行记录，保存完整 Prompt 快照、幂等键与子任务状态。",
            "Deliverable": "已记录的导出交付物（prototype.html/design-tokens.css/handoff.json 或素材 ZIP/Sprite），是 G5 交付门禁的唯一证据来源。",
        },
        "invariants": [
            "逻辑页面 (Page) 与视觉版本 (Artboard) 必须解耦：一个 Page 可有多个迭代版本 (v1/v2) 与多个交互状态 (empty/loading/error/dark)，但始终只有一个 primary_artboard_id 代表当前采纳的主视图。",
            "迭代出更好版本后，必须调用 page.adopt 将其设为主版本，系统会自动同步所有指向该 Page 的 PrototypeLink，避免原型演示停留在旧版本。",
            "所有页面原型、状态衍生与素材生产都必须继承已锚定且含 DesignTokens 的 StyleDNA；若切换了 active_style_id，通过 project.summary 的 style_drift（或 G2 evidence.drifted）识别需要换肤重绘的页面，并按「已有同风格候选 → page.adopt；否则 studio.batch_transform(adopt=true) 批量重绘；用户明确认可 → studio.accept_style」治理。",
        ],
    },
    "state_machines": {
        "Page.status": {
            "planned": "已规划在站点地图中，尚未生成主视觉画板。",
            "designed": "已生成并绑定 primary_artboard_id，尚未经过 VLM 视觉解析与评审。",
            "reviewed": "主画板已完成 ai.analyze_artboard（含组件、热区、评分与问题诊断）。",
            "approved": "经设计师或 Agent 验收达标并调用 page.adopt(approve=true) 定稿。",
        },
        "Artboard.status": {
            "candidate": "新生成的候选版本或探索方向。",
            "pinned": "已锚定为 StyleDNA 或被采纳为 Page 当前主版本。",
            "archived": "已淘汰或被新版本替代的历史草稿（保留血缘可回溯，不干扰主画布）。",
        },
    },
    "decision_rules": [
        {
            "question": "探索阶段：用 4K 合图发散 (mode='sheet') 还是沿父画板裂变 (parent_artboard)？",
            "rule": "首轮必须用 ai.plan_explore(count=3, execute_generation=true) 一张 4K 探索板拉出 3 个正交大方向；只有当某个方向已接近 80% 满意时，才传 parent_artboard 沿该方向做微调裂变。",
        },
        {
            "question": "原型阶段：多页 4K 合图 (mode='auto'/'sheet') 还是单页精绘 (mode='single')？",
            "rule": "批量补齐 2–4 个同流程页面优先用 4K 合图（同成本、天然风格一致、自动切割）；单个超长详情页或复杂桌面工作台用 mode='single' 保证文字像素密度。",
        },
        {
            "question": "修改页面：局部定位批注 (ai.plan_iterate / pins) 还是推倒重画 (studio.prototype)？",
            "rule": "布局骨架正确、仅局部文案/按钮/卡片层级不满意时，永远用 pins 定位迭代保留稳定区域；只有信息架构大改或 VLM 评分 < 6.0 且结构错乱时才重画。",
        },
        {
            "question": "状态扩展：直接传简单 states=['empty'] 还是先调 ai.plan_states？",
            "rule": "真实产品页面优先调 ai.plan_states(execute_generation=true)：它会读取 ProductSpec + StyleDNA + 源页面截图 + 已有状态，生成贴合业务文案与恢复动作的 state_specs，远胜泛化空态。",
        },
        {
            "question": "跨页协作：什么时候用多画板批量操作，什么时候必须单页操作？",
            "rule": "(1) 参考已有 A/B 页画新 C/D 页 -> 传 reference_artboards 透传多图参考；(2) 多页执行同一全局变换（如统一深色模式/统一改底部导航）-> 用 studio.batch_transform 4K 合图批处理；(3) 检查跨页一致性 -> 用 ai.audit_flow；(4) 批量解析热区/归档 -> 用 artboard.batch。禁止对多页同时做互不相同的细粒度局部批注，局部精修必须单页 studio.iterate(pins)。",
        },
        {
            "question": "上下文成本控制：Agent 如何读取项目状态？",
            "rule": "永远先调用 project.summary（紧凑有界摘要，约 6–16KB，随页面数与当前门禁证据量变化、不随候选/状态版本数量膨胀；含 sitemap 覆盖率与页面节点、style_drift、缺失状态、deliverables 与 next_recommended_steps；site map 在 summary.sitemap.nodes，artboards 仅含已固定/主版本/锚点画板与门禁引用的候选、总数见 artboards_total），绝不在 Agent 循环中直接拉取 project.snapshot（全量画板/链接，体积大）。",
        },
    ],
    "scenario_recipes": {
        "greenfield_0_to_1": {
            "when": "从一句话想法设计完整新产品（最常用）",
            "steps": [
                "0. 推荐 Agent 先读 project.summary，然后循环执行 next_recommended_steps[0]（operation + payload）直到 readiness.completion == 100；下面 1–9 是人工/自主编排时的等价顺序",
                "1. ai.plan_product(idea=..., create_project=true) -> 生成 ProductSpec 并自动落库一等 Page 站点地图",
                "2. ai.plan_explore(project=..., count=3, execute_generation=true) -> 1 张 4K 产出 3 个正交风格方向",
                "3. 检查切割出的探索画板，选定最优方向调用 studio.anchor(project=..., artboard=..., analyze=true) -> 锁死 StyleDNA + DesignTokens",
                "4. ai.plan_prototype(project=..., count=3, execute_generation=true) -> 优先消费未设计的 Page 节点批量出图并自动绑定 primary_artboard_id",
                "5. 对每个主画板调用 ai.analyze_artboard(artboard=..., sync_links=true) -> 提取组件、可点击热区、UX 评分与缺失页",
                "6. 若评审分数 < 7.5 或有 high 问题，调用 ai.plan_iterate / studio.iterate 精修，并用 page.adopt(artboard=new_id) 切换为主版本",
                "7. 对核心页面调用 ai.plan_states(artboard=..., execute_generation=true) 补齐空态/加载/错态/深色模式",
                "8. studio.system 沉淀设计系统板 + ai.plan_assets(execute_generation=true) 批量生成去背透明素材",
                "9. studio.layout(stage='all') 整理画布 + prototype.export 导出离线可点击原型 HTML 与 CSS Tokens",
            ],
        },
        "feature_expansion": {
            "when": "已有产品与 StyleDNA，仅新增 1 个功能模块（2–4 页）",
            "steps": [
                "1. project.summary 检查现有 pages 与 active_style",
                "2. page.upsert 或 ai.plan_sitemap(idea='新增XX模块') 扩展站点地图",
                "3. ai.plan_prototype(idea='XX模块', count=3, execute_generation=true) 严格继承既有 StyleDNA 出图",
                "4. ai.analyze_artboard 补齐新旧页面间的跳转热区 + ai.plan_states 补齐关键状态",
                "5. studio.layout + prototype.export 交付更新后的原型",
            ],
        },
        "visual_rebrand": {
            "when": "保留产品信息架构与站点地图，整体视觉改版/换肤",
            "steps": [
                "1. ai.plan_explore(idea='新视觉方向', count=3, execute_generation=true) 探索新风格",
                "2. studio.anchor(analyze=true) 切换项目 active_style_id",
                "3. project.summary 查看 style_drift 列表（含每页 active_candidates：已按新风格出好的候选版本）",
                "4. 已有同风格候选的页面：page.adopt 直接切换主版本；其余页面按 next_recommended_steps 调 studio.batch_transform(artboards=[1–4 张], change='按当前 active StyleDNA 统一重绘…', mode='sheet', adopt=true) 批量重绘并自动采纳，旧版本自动归档保留可对比",
                "5. 若用户明确确认某些既有页面已是期望风格、无需重绘：studio.accept_style(project, pages=[...]) 接受为同风格",
            ],
        },
        "complex_product_iteration": {
            "when": "复杂产品多轮探索、原型对比、跨页业务块复用与持续视觉打磨",
            "steps": [
                "1. inspect.design_memory 一跳读取已有业务块 (DesignBlock)、已拍板决策与待解决反馈",
                "2. 对核心可复用模块调用 block.upsert(status='canonical', bound_entities=[...], slots=[...], reference_artboard=...) 锁死业务块视觉真源",
                "3. 多方向探索/多版本对比时用 inspect.design_memory(compare_artboards=[...]) 或 inspect.artboard(include_image=true) 亲自视觉审阅",
                "4. 把对比结论与全局审美/交互硬规则调用 review.record(kind='decision'|'directive') 沉淀为跨轮决策记忆；具体视觉瑕疵记为 kind='critique'",
                "5. 针对反馈调用 ai.plan_iterate / studio.iterate 精修并 page.adopt 切换主版本，同时 review.resolve(resolved_by_artboard=...) 闭环",
                "6. 扩展新页面时，在 page.upsert(blueprint={used_blocks: [...]}) 引用业务块，ai.plan_prototype 自动挂载 COMPONENT_PATTERN 真源并注入全部已拍板决策",
            ],
        },
        "asset_pack_production": {
            "when": "只为已有产品快速生产一套同风格图标/教学动作图/徽章",
            "steps": [
                "1. 若无 StyleDNA，先 artboard.import 导入现有产品截图并 studio.anchor(analyze=true)",
                "2. ai.plan_assets(category=..., count=4~8, execute_generation=true) 一次 4K 隔离底出图 + 自动切割去背",
                "3. 对边缘有残留的个别素材调用 studio.matting(asset=..., tolerance=32) 精抠",
                "4. studio.export(format='bundle' 或 'sprite') 输出带 manifest.json 的交付包",
            ],
        },
    },
    "quality_gates": [
        {"gate": "G1 · 架构门禁", "criteria": "Project 具备 product_spec 且已建立一等 Page 站点地图，每页明确 brief、extent 与 required_states。"},
        {"gate": "G2 · 风格门禁", "criteria": "active_style_id 已锚定且 StyleDNA.tokens 非空；所有 Page 主画板的 style_id 与当前 active style 一致（否则出现在 style_drift 与 G2.evidence.drifted：有 active_candidates 的用 page.adopt 直接采纳同风格候选；其余用 studio.batch_transform(adopt=true) 每批最多 4 页重绘并自动采纳；经用户确认既有页面已是期望风格时用 studio.accept_style 接受为同风格）。"},
        {"gate": "G3 · 原型闭环门禁", "criteria": "所有 Page 均绑定 primary_artboard_id 且完成 ai.analyze_artboard；无待采纳候选版本；无未解决跳转目标（悬空目标用 prototype.link_resolve(mode='create_pages') 补建 Page 后再生成，或用 mode='unbind' 移除无效热区）。"},
        {"gate": "G4 · 状态完整度门禁", "criteria": "每个 Page 的 required_states 全部被状态画板覆盖；状态 key 由 normalize_state_key 统一（短键如 empty/completed，或「状态名：说明」取冒号前的状态名）。用 ai.plan_states(artboard, states=缺失项, execute_generation=true) 精确补齐，已覆盖的状态不会重复生成。"},
        {"gate": "G5 · 交付门禁", "criteria": "已通过 prototype.export 生成并记录 Deliverable（prototype.html + design-tokens.css + handoff.json），且与当前主版本一致（无待采纳候选或未闭合跳转）。"},
    ],
    "anti_patterns": [
        "禁止跳过 studio.anchor(analyze=true) 直接批量画多个页面，否则必然出现跨页视觉漂移。",
        "禁止在 Agent 循环中反复调用 project.snapshot（全量画板/链接），请始终使用 project.summary（紧凑有界摘要，约 6–16KB）。",
        "禁止把迭代产生的新版本随意丢在画布上而不调用 page.adopt，否则原型跳转与状态扩展仍指向旧版本。",
        "禁止单张 4K 流程表塞入超过 4 个复杂页面，否则文字清晰度下降、切割易粘连。",
        "禁止手写泛泛的 states=['empty'] 替代 ai.plan_states，除非你只需要极简占位验证。",
        "禁止把已淘汰的草稿留在主版本位置；用 artboard.update(status='archived') 清理噪声。",
        "禁止未经用户确认就调用 studio.accept_style 跳过风格漂移重绘；它只用于用户明确认可既有页面视觉的场合，自主推进应走 page.adopt 或 studio.batch_transform(adopt=true)。",
        "禁止在 G1–G5 全部通过且 project.summary.readiness.completion == 100 之前宣称已交付；以 readiness 与 deliverables 为唯一证据。",
    ],
    "economics": (
        "4K 单张生成与 1K 计费相同。优先使用 4K + sheet 模式："
        "1 张 4K 探索板同时对比 3~4 个 AI 定制正交方向；"
        "1 张 4K 原型表同时生成 3~4 个变尺寸核心页面（viewport + scroll）并自动切割；"
        "1 张 4K 素材表一次生成 4~12 个同风格图标/组件/教学图并自动去背。"
    ),
    "maintenance_and_delivery": (
        "长期维护与双向交付闭环："
        "1) 修改 StyleDNA/PageBlueprint/DesignBlock/DesignReview 后，运行 design.stale_nodes 精确识别受影响主画板，用 design.recompile_stale 增量重编；"
        "2) 存在多条未解决空间批注时，直接用 design.resolve_critiques 一键聚合迭代并关闭批注；"
        "3) 里程碑验收通过后用 snapshot.create 冻结版本，演进后用 snapshot.diff 输出 handoff-diff.md，并通过 CLI `flowdraft sync <project> --target <dir>` 幂等同步至前端代码库；"
        "4) 前端实现完成后用 review.verify_implementation 传入真实截屏执行 VLM 还原度验收并回灌偏差单。"
    ),
}
