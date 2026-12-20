"""Deterministic Design Linter (0-pixel-cost static validation for v6 logical design graph)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .domain import Page, Project, UserFlow


@dataclass(frozen=True)
class LintIssue:
    code: str
    severity: str  # "error" | "warning"
    category: str  # "entity" | "flow" | "action" | "navigation"
    target_id: str
    target_name: str
    message: str
    suggestion: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "category": self.category,
            "target_id": self.target_id,
            "target_name": self.target_name,
            "message": self.message,
            "suggestion": self.suggestion,
        }


@dataclass(frozen=True)
class LintReport:
    issues: tuple[LintIssue, ...] = field(default_factory=tuple)

    @property
    def errors(self) -> tuple[LintIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")

    @property
    def warnings(self) -> tuple[LintIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "warning")

    @property
    def passed(self) -> bool:
        return len(self.errors) == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "issues": [i.to_dict() for i in self.issues],
        }


class DesignLinter:
    """Static contract verifier over ProductSpec (Entities + Shells), Pages, and UserFlows."""

    def lint(self, project: Project, pages: list[Page], flows: list[UserFlow]) -> LintReport:
        issues: list[LintIssue] = []
        page_by_id = {p.id: p for p in pages}
        page_by_name = {p.name.strip().lower(): p for p in pages if p.name and p.name.strip()}
        spec = project.product_spec if isinstance(project.product_spec, dict) else {}

        # 1. DomainEntity glossary / banned-term check on Pages
        banned_terms: list[tuple[str, str]] = []
        for ent in spec.get("domain_entities") or []:
            if not isinstance(ent, dict):
                continue
            ent_name = str(ent.get("name") or "").strip()
            for banned in ent.get("glossary_banned") or []:
                term = str(banned).strip()
                if term:
                    banned_terms.append((term, ent_name))
        if banned_terms:
            for p in pages:
                haystack = " ".join([p.name, p.brief, *p.key_actions])
                for term, ent_name in banned_terms:
                    if term in haystack:
                        issues.append(
                            LintIssue(
                                code="GLOSSARY_BANNED_TERM",
                                severity="warning",
                                category="entity",
                                target_id=p.id,
                                target_name=p.name,
                                message=f"页面「{p.name}」文案包含禁用术语「{term}」（应统一使用领域对象「{ent_name}」的标准术语）",
                                suggestion=f"使用 page.upsert 替换「{term}」为标准术语",
                            )
                        )

        # 2. NavigationShell target consistency
        for sh in spec.get("navigation_shells") or []:
            if not isinstance(sh, dict):
                continue
            sh_id = str(sh.get("id") or sh.get("name") or "shell")
            sh_name = str(sh.get("name") or sh_id)
            for item in sh.get("items") or []:
                if not isinstance(item, dict):
                    continue
                target = str(item.get("target_screen") or "").strip()
                if target and target.lower() not in page_by_name:
                    issues.append(
                        LintIssue(
                            code="NAV_SHELL_TARGET_MISSING",
                            severity="warning",
                            category="navigation",
                            target_id=sh_id,
                            target_name=sh_name,
                            message=f"导航壳「{sh_name}」项「{item.get('label', '')}」指向的页面「{target}」不在 Page 站点地图中",
                            suggestion=f"使用 page.upsert 创建页面「{target}」或修正导航壳目标",
                        )
                    )

        # 2.5. PageBlueprint Overlay host validation
        for p in pages:
            bp = p.blueprint_model()
            if bp and bp.surface_type != "screen" and bp.host_screen:
                if bp.host_screen.strip().lower() not in page_by_name:
                    issues.append(
                        LintIssue(
                            code="OVERLAY_HOST_MISSING",
                            severity="error",
                            category="navigation",
                            target_id=p.id,
                            target_name=p.name,
                            message=f"弹层/浮层「{p.name}」({bp.surface_type}) 声明的宿主页面「{bp.host_screen}」不在站点地图中",
                            suggestion=f"补建宿主页面「{bp.host_screen}」或修正 blueprint.host_screen",
                        )
                    )

        # 3. UserFlow structural, reachability, guard & action-alignment checks
        for flow in flows:
            if flow.entry_page_id and flow.entry_page_id not in page_by_id:
                issues.append(
                    LintIssue(
                        code="FLOW_ENTRY_MISSING",
                        severity="error",
                        category="flow",
                        target_id=flow.id,
                        target_name=flow.name,
                        message=f"流程「{flow.name}」的入口页面 {flow.entry_page_id} 不存在",
                        suggestion="通过 flow.upsert 绑定合法的 entry_page_id",
                    )
                )
            if not flow.transitions:
                issues.append(
                    LintIssue(
                        code="FLOW_EMPTY_TRANSITIONS",
                        severity="warning",
                        category="flow",
                        target_id=flow.id,
                        target_name=flow.name,
                        message=f"流程「{flow.name}」尚未定义任何交互流转边（FlowTransition）",
                        suggestion="通过 flow.upsert 补充页面间的触发动作与目标流转",
                    )
                )
                continue

            adj: dict[str, list[str]] = {}
            by_source_action: dict[tuple[str, str], list[str]] = {}
            for tr in flow.transitions:
                if tr.source_page_id not in page_by_id:
                    issues.append(
                        LintIssue(
                            code="FLOW_SOURCE_MISSING",
                            severity="error",
                            category="flow",
                            target_id=flow.id,
                            target_name=flow.name,
                            message=f"流转「{tr.action_label}」的源页面 {tr.source_page_id} 不存在",
                            suggestion="修正 source_page_id 或补建对应 Page",
                        )
                    )
                if tr.target_page_id and tr.target_page_id not in page_by_id:
                    issues.append(
                        LintIssue(
                            code="FLOW_TARGET_MISSING",
                            severity="error",
                            category="flow",
                            target_id=flow.id,
                            target_name=flow.name,
                            message=f"流转「{tr.action_label}」的目标页面 {tr.target_page_id} 不存在",
                            suggestion="修正 target_page_id 或补建对应 Page",
                        )
                    )
                if tr.source_page_id and tr.target_page_id:
                    adj.setdefault(tr.source_page_id, []).append(tr.target_page_id)
                key = (tr.source_page_id, tr.action_label.strip().lower())
                by_source_action.setdefault(key, []).append(tr.condition.strip())

                # Action alignment: warn if source page declares neither action nor navigation
                src_page = page_by_id.get(tr.source_page_id)
                tgt_page = page_by_id.get(tr.target_page_id) if tr.target_page_id else None
                if src_page and tr.action_label.strip():
                    act_norm = tr.action_label.strip().lower()
                    has_act = any(act_norm in a.lower() or a.lower() in act_norm for a in src_page.key_actions)
                    has_nav = bool(
                        tgt_page
                        and any(n.strip().lower() == tgt_page.name.strip().lower() for n in src_page.navigates_to)
                    )
                    if not has_act and not has_nav:
                        issues.append(
                            LintIssue(
                                code="ACTION_UNDECLARED_ON_PAGE",
                                severity="warning",
                                category="action",
                                target_id=src_page.id,
                                target_name=src_page.name,
                                message=f"流程「{flow.name}」要求在「{src_page.name}」触发「{tr.action_label}」，但该页 key_actions/navigates_to 未声明对应入口",
                                suggestion=f"使用 page.upsert 将「{tr.action_label}」写入「{src_page.name}」的 key_actions",
                            )
                        )

            # Decision branch guard check: same (source, action) with >=2 branches must carry guards
            for (src_id, act_label), conds in by_source_action.items():
                if len(conds) >= 2 and any(not c for c in conds):
                    src_name = page_by_id[src_id].name if src_id in page_by_id else src_id
                    issues.append(
                        LintIssue(
                            code="DECISION_BRANCH_MISSING_GUARD",
                            severity="error",
                            category="flow",
                            target_id=flow.id,
                            target_name=flow.name,
                            message=f"流程「{flow.name}」在「{src_name}」动作「{act_label}」存在 {len(conds)} 条分支，但有分支缺少 condition 守卫条件",
                            suggestion="为每条条件分支补充互斥 condition（如 logged_in / !logged_in）",
                        )
                    )

            # Reachability check from entry_page_id
            entry = flow.entry_page_id or flow.transitions[0].source_page_id
            if entry in page_by_id:
                visited: set[str] = {entry}
                queue = [entry]
                while queue:
                    cur = queue.pop(0)
                    for nxt in adj.get(cur, []):
                        if nxt not in visited:
                            visited.add(nxt)
                            queue.append(nxt)
                for tr in flow.transitions:
                    if tr.source_page_id in page_by_id and tr.source_page_id not in visited:
                        src_name = page_by_id[tr.source_page_id].name
                        issues.append(
                            LintIssue(
                                code="FLOW_UNREACHABLE_NODE",
                                severity="warning",
                                category="flow",
                                target_id=flow.id,
                                target_name=flow.name,
                                message=f"流程「{flow.name}」中的节点「{src_name}」从入口不可达",
                                suggestion="补充上游流转边或调整 entry_page_id",
                            )
                        )
                        visited.add(tr.source_page_id)

        return LintReport(issues=tuple(issues))
