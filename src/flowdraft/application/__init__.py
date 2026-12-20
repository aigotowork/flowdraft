"""High-cohesion StudioService composed from responsibility-scoped mixins.

Each mixin lives in its own module (core, pages, flow, jobs, generation) and shares the imported
contracts/domain types from `_common.py`. Callers keep using `from flowdraft.application import StudioService`.
"""

from __future__ import annotations

from .blocks_reviews import BlocksReviewsMixin
from .core import CoreMixin
from .flow import FlowMixin
from .generation import GenerationMixin
from .jobs import JobsMixin
from .pages import PagesMixin


class StudioService(CoreMixin, PagesMixin, FlowMixin, BlocksReviewsMixin, JobsMixin, GenerationMixin):
    """High-cohesion workflow engine shared by CLI, HTTP API, Web Studio Canvas and Design Copilot."""


__all__ = ["StudioService"]
