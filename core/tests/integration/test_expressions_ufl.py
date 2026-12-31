"""Translation of expressions and tables into UFL (ADR 0015, phase 2).

Each expression is translated, interpolated cell by cell (DG0, at the cell
midpoints) and compared with the same formula evaluated in Python.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Expression, Interpolation, Table
from omphys.domain.materials import Extrapolation
from omphys.domain.shared import Quantity

pytestmark = pytest.mark.integration

dolfinx = pytest.importorskip("dolfinx")
np = pytest.importorskip("numpy")

T_NOW = 1.5  # s
Reference = Callable[[float, float, float], float]
"""A formula of x and y (m) and the temperature (K), at t = T_NOW."""


def _evaluate(expression: Expression, fields: bool = True) -> tuple[Any, Any]:
    """Return the translated expression at the cell midpoints, and the midpoints."""
    import ufl
    from dolfinx import default_scalar_type, fem, mesh
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.expressions import UflScope, to_ufl

    domain = mesh.create_unit_square(MPI.COMM_WORLD, 8, 8)
    x = ufl.SpatialCoordinate(domain)
    time = fem.Constant(domain, default_scalar_type(T_NOW))
    temperature = fem.Function(fem.functionspace(domain, ("Lagrange", 1)))
    temperature.interpolate(lambda p: 300.0 + 100.0 * p[0])
    scope = UflScope({"x": x[0], "y": x[1]}, time, {"temperature": temperature} if fields else {})
    translated = to_ufl(expression, scope)
    space = fem.functionspace(domain, ("DG", 0))
    values = fem.Function(space)
    values.interpolate(fem.Expression(translated, space.element.interpolation_points))
    cells = np.arange(domain.topology.index_map(2).size_local, dtype=np.int32)
    midpoints = mesh.compute_midpoints(domain, 2, cells)
    return values.x.array[: len(cells)], midpoints


CASES: list[tuple[str, Reference]] = [
    ("2[W/m^2] * min(x/1[m], y/1[m], 0.3)", lambda x, y, temp: 2 * min(x, y, 0.3)),
    ("max(x, y, 0.4[m])", lambda x, y, temp: max(x, y, 0.4)),
    ("atan2(y, x - 0.5[m])", lambda x, y, temp: math.atan2(y, x - 0.5)),
    ("sqrt(x*y) + abs(x - 0.5[m])", lambda x, y, temp: math.sqrt(x * y) + abs(x - 0.5)),
    ("log(1 + x/1[m]) * exp(-t/2[s])", lambda x, y, temp: math.log(1 + x) * math.exp(-T_NOW / 2)),
    (
        "tanh(x/1[m]) + tan(0.5*y/1[m]) - sin(pi*x/1[m])*cos(t/1[s])",
        lambda x, y, temp: (
            math.tanh(x) + math.tan(0.5 * y) - math.sin(math.pi * x) * math.cos(T_NOW)
        ),
    ),
    (
        "if(x < 0.5[m] and not (y > 0.7[m]) or t >= 3[s], 1[K], -1[K])",
        lambda x, y, temp: 1.0 if (x < 0.5 and not y > 0.7) or T_NOW >= 3 else -1.0,
    ),
    ("tanh((x - 0.5[m])/1[um])", lambda x, y, temp: math.copysign(1.0, x - 0.5)),
    ("(x/1[m])^2.5 - x^2/1[m^2] + 2^(y/1[m])", lambda x, y, temp: x**2.5 - x**2 + 2**y),
    ("5[K/min]*t + 20[degC]", lambda x, y, temp: 5 / 60 * T_NOW + 293.15),
    ("temperature - 300[K]", lambda x, y, temp: temp - 300.0),
    # temperature = 300 K + 100 K/m * x (exact in P1): its gradient is (100, 0) K/m (ADR 0026)
    ("diff(temperature, x)*1[m] + 3*diff(temperature, y)*1[m]", lambda x, y, temp: 100.0),
    ("sqrt(diff(temperature, x)^2 + diff(temperature, y)^2) * 2[m]", lambda x, y, temp: 200.0),
]


@pytest.mark.parametrize(("text", "reference"), CASES, ids=[c[0] for c in CASES])
def test_expression_matches_python(text: str, reference: Reference) -> None:
    values, midpoints = _evaluate(Expression.parse(text))
    expected = [reference(p[0], p[1], 300.0 + 100.0 * p[0]) for p in midpoints]
    assert values == pytest.approx(expected, rel=1e-12, abs=1e-12)


def _table(variable: str, unit: str, interpolation: Interpolation, **kw: Any) -> Expression:
    points = tuple(Quantity.of(v, unit) for v in (0.2, 0.5, 0.6))
    values = tuple(Quantity.of(v, "W/m**2") for v in (10.0, 40.0, 0.0))
    return Expression.tabulated(Table(variable, points, values, interpolation, **kw))


def _piecewise(s: float, interpolation: Interpolation) -> float:
    xs, ys = (0.2, 0.5, 0.6), (10.0, 40.0, 0.0)
    if s < xs[0]:
        return ys[0]
    if s >= xs[-1]:
        return ys[-1]
    i = 0 if s < xs[1] else 1
    if interpolation is Interpolation.PREVIOUS:
        return ys[i]
    return ys[i] + (ys[i + 1] - ys[i]) * (s - xs[i]) / (xs[i + 1] - xs[i])


@pytest.mark.parametrize("interpolation", list(Interpolation))
def test_tables_in_a_coordinate_and_in_a_field(interpolation: Interpolation) -> None:
    values, midpoints = _evaluate(_table("x", "m", interpolation))
    assert values == pytest.approx([_piecewise(p[0], interpolation) for p in midpoints])
    # temperature = 300 K + 100 K/m * x, so points at 320, 350 and 360 K match x above.
    points = tuple(Quantity.of(v, "K") for v in (320.0, 350.0, 360.0))
    rows = tuple(Quantity.of(v, "W/m**2") for v in (10.0, 40.0, 0.0))
    table = Expression.tabulated(Table("temperature", points, rows, interpolation))
    values, midpoints = _evaluate(table)
    assert values == pytest.approx([_piecewise(p[0], interpolation) for p in midpoints])


def test_table_in_time_is_evaluated_at_the_current_time() -> None:
    values, _ = _evaluate(
        _table("time", "s", Interpolation.LINEAR, extrapolation=Extrapolation.ERROR)
    )
    # The model validation checks that a time table with extrapolation: error covers the
    # solved times; the translation holds the end values (t = 1.5 s is after 0.6 s).
    assert values == pytest.approx(0.0)
    points = tuple(Quantity.of(v, "s") for v in (1.0, 2.0))
    rows = tuple(Quantity.of(v, "W/m**2") for v in (0.0, 100.0))
    values, _ = _evaluate(Expression.tabulated(Table("time", points, rows)))
    assert values == pytest.approx(50.0)


def test_unavailable_fields_and_unchecked_extrapolation_are_refused() -> None:
    with pytest.raises(SimulationError, match="depends on temperature, which is not available"):
        _evaluate(Expression.parse("temperature"), fields=False)
    with pytest.raises(SimulationError, match="temperature is not available here"):
        _evaluate(Expression.parse("diff(temperature, x)"), fields=False)
    with pytest.raises(SimulationError, match="coordinates here are x, y"):
        _evaluate(Expression.parse("diff(temperature, z)"))
    table = _table("x", "m", Interpolation.LINEAR, extrapolation=Extrapolation.ERROR)
    with pytest.raises(SimulationError, match="table in x with extrapolation: error"):
        _evaluate(table)


def test_the_derivative_of_tanh_at_any_argument() -> None:
    """A steep step in a field: ``ufl.tanh`` gives not a number beyond an argument of 710."""
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.expressions import tanh

    domain = mesh.create_unit_interval(MPI.COMM_SELF, 8)
    space = fem.functionspace(domain, ("DG", 0))
    arguments = [-1e6, -800.0, -400.0, -2.0, 0.0, 0.5, 300.0, 1e6]
    field = fem.Function(space)
    field.x.array[:] = arguments
    at = ufl.variable(field)
    slope = ufl.algorithms.expand_derivatives(ufl.diff(tanh(at), at))
    found = fem.Function(space)
    found.interpolate(fem.Expression(slope, space.element.interpolation_points))
    exact = [1 - math.tanh(a) ** 2 for a in arguments]
    assert found.x.array == pytest.approx(exact, rel=1e-12, abs=1e-15)


def _interpolated(value: Any, space: Any) -> Any:
    from dolfinx import fem

    found = fem.Function(space)
    found.interpolate(fem.Expression(value, space.element.interpolation_points))
    return found.x.array.copy()


@pytest.mark.parametrize("interpolation", list(Interpolation))
@pytest.mark.parametrize("points", [21, 200])
def test_long_tables_and_their_derivative(points: int, interpolation: Interpolation) -> None:
    """200 points made a chain of 200 conditions, too deep for UFL to differentiate."""
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.expressions import interpolate_table

    spacing = {21: 35.0, 200: 3.5}[points]  # exact in the generated code, on the points too
    xs = [300.0 + spacing * i for i in range(points)]
    ys = [1.0 + 0.3 * math.sin(i / 9) for i in range(points)]
    table = Table(
        "temperature",
        tuple(Quantity.of(x, "K") for x in xs),
        tuple(Quantity.of(y, "W/m**2") for y in ys),
        interpolation,
    )
    domain = mesh.create_unit_interval(MPI.COMM_SELF, 1500)
    space = fem.functionspace(domain, ("DG", 0))
    field = fem.Function(space)
    field.x.array[:] = np.linspace(290.0, 1010.0, 1500)
    field.x.array[:points] = xs  # on the points themselves too
    at = ufl.variable(field)

    def slope(value: Any) -> Any:
        return ufl.algorithms.expand_derivatives(ufl.diff(value, at))

    found = interpolate_table(table, at, interpolation)
    values = _interpolated(found, space)
    linear = interpolation is Interpolation.LINEAR
    piece = np.searchsorted(xs, field.x.array, side="right") - 1
    inside = (piece >= 0) & (piece < points - 1)
    if linear:
        slopes = _interpolated(slope(found), space)
        exact = np.interp(field.x.array, xs, ys)
        exact_slopes = np.where(inside, (np.diff(ys) / np.diff(xs))[piece % (points - 1)], 0.0)
        assert slopes == pytest.approx(exact_slopes, rel=1e-13, abs=1e-16)
    else:
        exact = np.asarray(ys)[np.clip(piece, 0, points - 1)]
        assert slope(found) == 0  # zero in every piece, known without evaluating it
    assert values == pytest.approx(exact, rel=1e-13)
    if points > 50:
        return
    chain: Any = ys[-1]  # as it was written before, the same to the last bit
    for i in range(points - 2, -1, -1):
        rise = (ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i]) if linear else 0.0
        line = ys[i] + rise * (at - xs[i]) if linear else ys[i]
        chain = ufl.conditional(ufl.lt(at, xs[i + 1]), line, chain)
    chain = ufl.conditional(ufl.lt(at, xs[0]), ys[0], chain)
    assert np.array_equal(_interpolated(chain, space), values)
    if linear:
        assert np.array_equal(_interpolated(slope(chain), space), slopes)
