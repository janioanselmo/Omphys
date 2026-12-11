"""Use cases.

Available: ``list_modules``, ``list_interfaces``, ``validate_model`` and ``run_model``.

Planned: ``run_benchmarks`` and ``generate_report``.
"""

from omphys.application.use_cases.list_modules import (
    InterfaceReport,
    ModuleReport,
    ModuleStatus,
    list_interfaces,
    list_modules,
)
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
    "RunReport",
    "ValidationReport",
    "list_interfaces",
    "list_modules",
    "run_model",
    "validate_document",
    "validate_model",
    "validate_text",
]
