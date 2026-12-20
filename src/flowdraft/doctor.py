"""Workspace health check & idempotent repair (flowdraft doctor [--fix])."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .application import StudioService
from .domain import Project
from .vision import VisionBackendStatus, VisionEngineFactory

# Findings that block health: the data violates an invariant the product depends on.
BLOCKING_CODES = {"pseudo_exploration_page", "primary_page_drift"}
# Findings that are reported but are legitimate work-in-progress (not data corruption).
ADVISORY_CODES = {"link_targets_unbound"}


@dataclass(frozen=True)
class DoctorFinding:
    project_id: str
    project_name: str
    code: str
    detail: str
    severity: str = "error"  # "error" | "advisory"
    fixed: bool = False
    hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "project_name": self.project_name,
            "code": self.code,
            "detail": self.detail,
            "severity": self.severity,
            "fixed": self.fixed,
            "hint": self.hint,
        }


@dataclass
class DoctorReport:
    checked_projects: int = 0
    findings: list[DoctorFinding] = field(default_factory=list)
    repaired: list[str] = field(default_factory=list)
    vision: VisionBackendStatus = field(default_factory=VisionEngineFactory.probe)

    def to_dict(self) -> dict[str, Any]:
        blocking = [f for f in self.findings if f.severity == "error" and not f.fixed]
        return {
            "checked_projects": self.checked_projects,
            "healthy": not blocking,
            "findings": [f.to_dict() for f in self.findings],
            "repaired": self.repaired,
            "vision": self.vision.to_dict(),
        }


class WorkspaceDoctor:
    """Detects and repairs real workspace data drift caused by historical versions.

    Repairs are idempotent: running `fix` on a healthy workspace changes nothing.
    """

    def __init__(self, studio: StudioService):
        self.studio = studio
        self.repo = studio.repo

    def check(self, project_id: str | None = None) -> DoctorReport:
        report = DoctorReport()
        for project in self._projects(project_id):
            report.checked_projects += 1
            report.findings.extend(self._inspect(project))
        return report

    def fix(self, project_id: str | None = None) -> DoctorReport:
        report = DoctorReport()
        for project in self._projects(project_id):
            report.checked_projects += 1
            before = self._inspect(project)
            for finding in before:
                if finding.code == "pseudo_exploration_page":
                    page_id = finding.detail.split(":", 1)[0]
                    self.repo.delete_page(page_id)
                    report.repaired.append(f"{project.name}: 删除探索伪页面 {finding.detail}")
            if before:
                self.studio.resync_pages(project.id)
                report.repaired.append(f"{project.name}: 重新对齐 Page 主版本与精确名称绑定/热区目标")
            # Re-inspect so the report reflects the real post-repair state.
            after = self._inspect(project)
            remaining = {(f.code, f.detail) for f in after}
            for finding in before:
                if (finding.code, finding.detail) not in remaining:
                    report.findings.append(
                        DoctorFinding(
                            project.id,
                            project.name,
                            finding.code,
                            finding.detail,
                            finding.severity,
                            fixed=True,
                            hint=finding.hint,
                        )
                    )
            report.findings.extend(after)
        return report

    def _projects(self, project_id: str | None) -> list[Project]:
        if project_id:
            return [self.repo.get_project(project_id)]
        return self.repo.list_projects()

    def _inspect(self, project: Project) -> list[DoctorFinding]:
        findings: list[DoctorFinding] = []
        artboards = {b.id: b for b in self.repo.list_artboards(project.id)}
        pages = self.repo.list_pages(project.id)
        by_page: dict[str, list] = {}
        for board in artboards.values():
            if board.page_id:
                by_page.setdefault(board.page_id, []).append(board)

        for page in pages:
            prim = artboards.get(page.primary_artboard_id) if page.primary_artboard_id else None
            linked = by_page.get(page.id, [])
            exploration_only = bool(linked) and all(b.kind == "exploration" for b in linked)
            if (prim is not None and prim.kind == "exploration") or (prim is None and exploration_only):
                findings.append(
                    DoctorFinding(
                        project.id,
                        project.name,
                        "pseudo_exploration_page",
                        f"{page.id}:{page.name} 的主画板是探索方向而非产品页面",
                        hint="运行 `flowdraft doctor --fix` 删除该伪页面并解除探索画板绑定",
                    )
                )

        for page in pages:
            prim = artboards.get(page.primary_artboard_id) if page.primary_artboard_id else None
            if prim is None and page.primary_artboard_id:
                findings.append(
                    DoctorFinding(
                        project.id,
                        project.name,
                        "primary_page_drift",
                        f"{page.name} 的主画板 {page.primary_artboard_id} 已不存在",
                        hint="运行 `flowdraft doctor --fix` 重新对齐主版本",
                    )
                )

        links = self.repo.list_prototype_links(project.id)
        unbound = [l for l in links if not l.target_artboard_id and (l.target_screen_name or l.target_page_id)]
        if unbound:
            findings.append(
                DoctorFinding(
                    project.id,
                    project.name,
                    "link_targets_unbound",
                    f"{len(unbound)} 个跳转热区尚未绑定到目标页面/画板",
                    severity="advisory",
                    hint="可在站点地图补齐目标页面，或从原型流移除无效热区",
                )
            )
        return findings
