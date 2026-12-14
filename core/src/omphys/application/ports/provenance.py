"""Port for recording where the core and the modules of a run come from (RNF-02)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol


class ProvenanceSource(Protocol):
    """The installed packages a run used: versions and, from a checkout, the commit."""

    def describe(self, physics: Sequence[str], couplings: Sequence[str]) -> Mapping[str, Any]:
        """Return the ``provenance`` entry of the run manifest.

        Parameters
        ----------
        physics : sequence of str
            Physics types the model uses (``heat_transfer``).
        couplings : sequence of str
            Coupling types the model uses (``joule_heating``).

        Returns
        -------
        mapping
            ``core``: the core package; ``modules``: one entry per installed
            package that provides a physics or coupling of the model. Each
            entry has ``distribution`` and ``version``, and ``commit`` (with
            ``dirty``) when it is known. Never raises: what cannot be found is
            left out.
        """
        ...
