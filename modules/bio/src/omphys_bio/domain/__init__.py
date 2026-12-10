"""Domain of the bio module: the declarative ``BIOHEAT`` physics interface.

Pure Python: never imports the FEM engine. The weak form lives in
``omphys_bio.infrastructure.fenicsx``.
"""

from omphys_bio.domain.bioheat import BIOHEAT

__all__ = ["BIOHEAT"]
