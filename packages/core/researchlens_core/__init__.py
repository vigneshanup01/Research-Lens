"""ResearchLens core: configuration, logging, evidence model, schema, components.

Both services (apps/api, apps/worker) and the ML code depend on this package
and on nothing of each other's.
"""

from researchlens_core.config import ComponentSettings, Settings, get_settings
from researchlens_core.evidence import BBox, ElementType, EvidenceRef, RetrievedItem
from researchlens_core.logging import configure_logging, get_logger, request_context

__version__ = "0.1.0"

__all__ = [
    "BBox",
    "ComponentSettings",
    "ElementType",
    "EvidenceRef",
    "RetrievedItem",
    "Settings",
    "__version__",
    "configure_logging",
    "get_logger",
    "get_settings",
    "request_context",
]
