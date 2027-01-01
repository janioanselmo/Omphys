"""The source of a coupling tested with the streamline perturbation: what is no source is refused.

The orders of convergence are in ``test_joule_streamline.py`` (multiphysics) and
``test_reaction_mms.py`` (chemistry).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.streamline import StreamlineTest

pytestmark = pytest.mark.integration


def _scene() -> tuple[Any, Any, Any, StreamlineTest]:
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    square = mesh.create_unit_square(MPI.COMM_WORLD, 2, 2)
    v = ufl.TestFunction(fem.functionspace(square, ("Lagrange", 2)))
    context = SimpleNamespace(
        region_tag=lambda name: {"moving": 1, "still": 2}[str(name)],
        model=SimpleNamespace(physics=()),
        fields={},
        cell_tags=None,
    )
    return context, square, v, StreamlineTest(ufl.as_ufl(0.5), v.dx(0), 6, 2)


def test_only_the_volume_and_the_regions_of_the_advection() -> None:
    import ufl

    context, square, v, test = _scene()
    dx, ds = ufl.Measure("dx", domain=square), ufl.Measure("ds", domain=square)
    form = 3.0 * v * dx((1, 2)) + 3.0 * v * ds
    found = test.with_source(cast(Any, context), form, v, [Identifier("moving")])
    cells = [i for i in found.integrals() if i.integral_type() == "cell"]
    tags = []
    for integral in cells:
        found_id = integral.subdomain_id()  # UFL may keep the tags together or apart
        tags += list(found_id) if isinstance(found_id, tuple) else [found_id]
        assert integral.metadata() == {"quadrature_degree": 6}
    assert sorted(tags) == [1, 1, 2]
    surface = [i for i in found.integrals() if i.integral_type() != "cell"]
    assert surface == list((3.0 * v * ds).integrals())


def test_a_term_on_every_cell() -> None:
    import ufl

    context, square, v, test = _scene()
    form = v * ufl.Measure("dx", domain=square)
    found = test.with_source(cast(Any, context), form, v, [Identifier("moving")])
    assert [i.subdomain_id() for i in found.integrals()] == ["everywhere", (1,)]


def test_a_gradient_of_the_test_function_is_no_source() -> None:
    import ufl

    context, square, v, test = _scene()
    form = v.dx(1) * ufl.Measure("dx", domain=square)(1)
    with pytest.raises(SimulationError, match="gradient of the test function"):
        test.with_source(cast(Any, context), form, v, [Identifier("moving")])
