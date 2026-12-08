"""Data transfer objects: the schema of the model and material files (ADR 0004).

``schema`` holds the Pydantic v2 models (``schema_version: 1``); ``convert``
turns them into domain objects and collects every problem with its location.
"""

from omphys.application.dto.convert import Problem, to_library_material, to_model
from omphys.application.dto.schema import MaterialFileDoc, ModelDoc

__all__ = ["MaterialFileDoc", "ModelDoc", "Problem", "to_library_material", "to_model"]
