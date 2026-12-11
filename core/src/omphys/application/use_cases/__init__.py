"""Use cases.

Available: ``list_modules``, ``list_interfaces``, ``validate_model``, ``run_model`` and
``preview_model``.

Planned: ``run_benchmarks`` and ``generate_report``.
"""

from omphys.application.use_cases.list_modules import (
    InterfaceReport,
    ModuleReport,
    ModuleStatus,
    list_interfaces,
    list_modules,
)
from omphys.application.use_cases.preview_model import PreviewReport, preview_model
from omphys.application.use_cases.run_model import RunReport, run_model
from omphys.application.use_cases.validate_model import (
    ValidationReport,
    validate_document,
    validate_model,
    validate_text,
)

__all__ = [
    "InterfaceReport",
    "ModuleReport",
    "ModuleStatus",
    "PreviewReport",
    "RunReport",
    "ValidationReport",
    "list_interfaces",
    "list_modules",
    "preview_model",
    "run_model",
    "validate_document",
    "validate_model",
    "validate_text",
]
