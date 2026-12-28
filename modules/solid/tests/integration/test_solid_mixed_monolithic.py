"""Mixed solid in a monolithic group with heat, each reading the other (ADR 0037, ADR 0018).

The solid expands with the temperature (``thermal_expansion``) and the heat source reads the
displacement, so the temperature, the displacement and the pressure are one system.

- MMS in plane strain, the source with a term in the displacement: rates of the three fields.
- Closed form: a body at a uniform temperature, linear and rubber.
- The converged segregated loop, whose solver is another: the same fields.
- Enclosed body with ``poissons_ratio: 0.5``: the level of the pressure, and what does not fit.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.coupled import _Member
from omphys.infrastructure.fenicsx.mixed_member import MixedMember
from omphys.interfaces.api import run

pytest.importorskip("omphys_heat")
pytest.importorskip("omphys_multiphysics")
pytestmark = pytest.mark.integration

T_REF = 293.15  # K
MIXED = "{formulation: mixed}"
RUBBER = "{formulation: mixed, material_model: incompressible_neo_hookean}"
SIDES = {
    2: "x0: xmin, x1: xmax, y0: ymin, y1: ymax",
    3: "x0: xmin, x1: xmax, y0: ymin, y1: ymax, z0: zmin, z1: zmax",
}
MODEL = """\
schema_version: 1
name: together
geometry:
  space: {space}
  regions: [body]
  boundaries: [{names}]
  source: {{primitive: {primitive}, origin: {origin}, size: {size}, sides: {{{sides}}}}}
mesh: {{max_size: {h} m}}
materials:
  m:
    regions: body
    properties:
      youngs_modulus: {e}
      poissons_ratio: {nu}
      thermal_expansion_coefficient: {alpha} 1/K
      thermal_conductivity: {k}
      electrical_conductivity: 1e4 S/m
      density: 7800 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
{further}  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
{initial}{heat}
    sources: [{{type: heat_source, regions: body, power_density: {{expression: "{source}"}}}}]
  solid:
    type: solid_mechanics
    options: {options}
    discretization: {{degree: 2}}
{solid}
couplings:
{couplings}  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: {t_ref} K
{states}studies: {{main: {{steps: [{step}]}}}}
"""


def _step(strategy: str, kind: str = "stationary", more: str = "") -> str:
    found = f"type: {kind}, coupling_strategy: {strategy}, solver: {{relative_tolerance: 1e-10}}"
    if strategy == "segregated":
        found += ", coupling: {tolerance: 1e-10, max_iterations: 100}"
    return f"{{{found}{more}}}"


def _model(source: str, heat: str, solid: str, **given: Any) -> str:
    space = given.pop("space", "2d")
    dim = 3 if space == "3d" else 2
    values = {
        "space": space,
        "names": ", ".join(s.split(":")[0].strip() for s in SIDES[dim].split(",")),
        "sides": SIDES[dim],
        "primitive": "box" if dim == 3 else "rectangle",
        "origin": f"[{', '.join(['0 m'] * dim)}]",
        "size": "[1 m, 0.5 m, 0.25 m]" if dim == 3 else "[1 m, 0.5 m]",
        "h": 0.25 if dim == 3 else 0.1,
        "e": "200e9 Pa",
        "nu": 0.5,
        "alpha": 12e-6,
        "k": "50 W/(m*K)",
        "options": MIXED,
        "t_ref": T_REF,
        "step": _step("monolithic"),
        "initial": "",
        "further": "",
        "couplings": "",
        "states": "",
    }
    return MODEL.format(source=source, heat=heat, solid=solid, **{**values, **given})


def _conditions(*lines: str) -> str:
    return "\n".join(["    boundary_conditions:", *(f"      - {{{line}}}" for line in lines)])


def _held(**sides: str) -> str:
    return _conditions(
        *(
            f"type: prescribed_displacement, boundaries: {side}, displacement_{axis}: 0 m"
            for side, axis in sides.items()
        )
    )


def _ends(left: float, right: float) -> str:
    return _conditions(
        f"type: temperature, boundaries: x0, temperature: {T_REF + left} K",
        f"type: temperature, boundaries: x1, temperature: {T_REF + right} K",
    )


@pytest.fixture
def solve(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str, str], tuple[dict[str, _Member], dict[str, Any], dict[str, Any]]]:
    """Run a model: its members by label, its fields by name and the entry of its group."""
    built: dict[str, _Member] = {}

    def watch(kind: type[_Member]) -> None:
        output = kind.output

        def spy(member: _Member, directory: Path) -> Any:
            built[member.label] = member
            return output(member, directory)

        monkeypatch.setattr(kind, "output", spy)

    watch(_Member)
    watch(MixedMember)

    def solved(name: str, text: str) -> Any:
        built.clear()
        name = name.replace(".", "_")
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        [group] = report.result.info["coupling"]
        return dict(built), {f.name: f for f in report.result.fields}, group

    return solved


def _norm(value: Any, mesh: Any) -> float:
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 8})
    local = fem.assemble_scalar(fem.form(ufl.inner(value, value) * dx))
    return math.sqrt(mesh.comm.allreduce(local, op=MPI.SUM))


def _parts(members: Mapping[str, _Member]) -> dict[str, Any]:
    import ufl

    displacement, pressure = ufl.split(members["solid"].u)
    return {"temperature": members["heat"].u, "displacement": displacement, "pressure": pressure}


# ----------------------------------------------------------------------------- MMS

MU, RISE, SPIN, SQUEEZE, ALPHA = 1.0, 100.0, 0.05, 0.3, 1e-3  # Pa, K, m, Pa, 1/K
READS = 5e3  # W/m^4: the term of the source in the displacement


def _manufactured(nu: float) -> tuple[str, str, str, Callable[[Any], dict[str, Any]]]:
    """Source, conditions and solution: s = sin(pi x) sin(pi y), dT = RISE s, p = SQUEEZE s.

    u = grad(phi) + (d psi/dy, -d psi/dx) with lap(phi) = 3 alpha dT - p / K = d s and
    psi = SPIN s. The heat source has READS (u_x - displacement_x) added, zero in the solution.
    """
    d = 3 * ALPHA * RISE - SQUEEZE * 3 * (1 - 2 * nu) / (2 * MU * (1 + nu))
    slope, turn = -d / (2 * math.pi), SPIN * math.pi
    ss, cs, sc = (
        f"{a}(pi*x/1[m])*{b}(pi*y/1[m])"
        for a, b in (("sin", "sin"), ("cos", "sin"), ("sin", "cos"))
    )
    moved = {"x": f"({slope!r}*{cs} + {turn!r}*{sc})", "y": f"({slope!r}*{sc} - {turn!r}*{cs})"}
    drop, swirl = (SQUEEZE - 4 / 3 * MU * d) * math.pi, 2 * math.pi**2 * MU * turn
    force = {"x": f"{drop!r}*{cs} + {swirl!r}*{sc}", "y": f"{drop!r}*{sc} - {swirl!r}*{cs}"}
    pull = {  # on x = 1 m, where s and p are zero
        "x": f"{-2 * MU * SPIN * math.pi**2!r}*cos(pi*y/1[m])",
        "y": f"{MU * d!r}*cos(pi*y/1[m])",
    }

    def each(kind: str, given: Mapping[str, str], unit: str) -> str:
        return ", ".join(
            f'{kind}_{a}: {{expression: "({value})*1[{unit}]"}}' for a, value in given.items()
        )

    solid = _conditions(
        f"type: prescribed_displacement, boundaries: [x0, y0, y1], "
        f"{each('displacement', moved, 'm')}",
        f"type: traction, boundaries: x1, {each('traction', pull, 'Pa')}",
    )
    loads = each("force_density", force, "N/m^3")
    solid += f"\n    sources: [{{type: body_force, regions: body, {loads}}}]"
    heat = _conditions(f"type: temperature, boundaries: [x0, x1, y0, y1], temperature: {T_REF} K")
    source = (
        f"{2 * math.pi**2 * RISE!r}*{ss}*1[W/m^3] + "
        f"{READS!r}[W/m^4]*({moved['x']}*1[m] - displacement_x)"
    )

    def exact(x: Any) -> dict[str, Any]:
        import ufl

        s = ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1])
        phi, psi = -d / (2 * math.pi**2) * s, SPIN * s
        return {
            "temperature": T_REF + RISE * s,
            "displacement": ufl.as_vector([phi.dx(0) + psi.dx(1), phi.dx(1) - psi.dx(0)]),
            "pressure": SQUEEZE * s,
        }

    return source, heat, solid, exact


@pytest.mark.parametrize("nu", [0.3, 0.4999, 0.5])
def test_mms(nu: float, solve: Callable[..., Any]) -> None:
    import numpy as np
    import ufl

    source, heat, solid, exact = _manufactured(nu)
    divisions = (4, 8, 16)
    errors: dict[str, list[float]] = {}
    for n in divisions:
        given = {"size": "[1 m, 1 m]", "h": 1 / n, "alpha": ALPHA, "k": "1 W/(m*K)"}
        text = _model(source, heat, solid, nu=nu, e=f"{2 * MU * (1 + nu)} Pa", **given)
        members, *_ = solve(f"mms_{nu}_{n}", text)
        mesh = members["heat"].context.mesh
        wanted = exact(ufl.SpatialCoordinate(mesh))
        for name, found in _parts(members).items():
            scale = RISE / 2 if name == "temperature" else _norm(wanted[name], mesh)
            errors.setdefault(name, []).append(_norm(found - wanted[name], mesh) / scale)
    h = np.log(1 / np.array(divisions))
    rates = {name: np.polyfit(h, np.log(found), 1)[0] for name, found in errors.items()}
    print(f"MMS nu={nu}: {rates}, {errors}")
    assert rates["temperature"] == pytest.approx(3, abs=0.4)
    assert rates["displacement"] == pytest.approx(3, abs=0.4)
    assert rates["pressure"] > 1.8


# --------------------------------------------------------------------- closed form


def _root(function: Callable[[float], float], low: float, high: float) -> float:
    """Root of a function that changes sign once, by bisection."""
    sign = function(low) > 0
    for _ in range(200):
        middle = (low + high) / 2
        low, high = (middle, high) if (function(middle) > 0) == sign else (low, middle)
    return (low + high) / 2


@pytest.mark.parametrize("options", [MIXED, RUBBER], ids=["linear", "rubber"])
def test_a_uniform_temperature(options: str, solve: Callable[..., Any]) -> None:
    """A good conductor heated by q0 + c u_x and cooled by h on its sides: a scalar equation."""
    heat = _conditions(
        "type: convection, boundaries: [x0, x1, y0, y1], external_temperature: "
        f"{T_REF} K, heat_transfer_coefficient: 10 W/(m^2*K)"
    )
    rate = 6e4  # W/m^4: at 8e4 the losses no longer hold the linear body
    text = _model(
        f"1e3[W/m^3] + {rate!r}[W/m^4]*displacement_x",
        heat,
        _held(x0="x", y0="y"),
        options=options,
        e="1e6 Pa",
        alpha=1e-3,
        k="1e6 W/(m*K)",
        step=_step("monolithic").replace("1e-10", "1e-8"),  # round-off of k T is above 1e-10
    )
    _, fields, _ = solve("uniform", text)

    def stretch(rise: float) -> float:  # plane strain, nu = 0.5
        return (1 + 1e-3 * rise) ** 1.5 if options == RUBBER else 1 + 1.5e-3 * rise

    rise = _root(lambda r: 30 * r - 0.5 * (1e3 + rate * (stretch(r) - 1) / 2), 0.0, 120.0)
    found = fields["temperature"].maximum - T_REF
    print(f"uniform {options}: rise {found} against {rise}")
    assert found == pytest.approx(rise, rel=2e-4)
    assert fields["displacement"].maximum == pytest.approx(stretch(rise) - 1, rel=2e-4)


# ------------------------------------------------------------- against the segregated loop

FREE = _held(x0="x", y0="y")
SOURCE = "2e4[W/m^3] + 1e7[W/m^4]*displacement_x"
MARCH = f"    initial: {{temperature: {T_REF} K}}\n"
SPAN = ", span: {end: 2000 s, step: 500 s}"
RAMP = f"    initial: {{temperature: {T_REF} K}}\n" + _conditions(
    f'type: temperature, boundaries: x0, temperature: {{expression: "{T_REF}[K] + 0.05[K/s]*t"}}'
)
ELECTRIC = """\
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: x0, electric_potential: 0 V}
      - {type: electric_potential, boundaries: x1, electric_potential: 1 V}
"""
CASES: dict[str, dict[str, Any]] = {
    "nu_0.3": {"nu": 0.3},
    "nu_0.4999": {"nu": 0.4999},
    "nu_0.5": {},
    "axisymmetric": {
        "space": "2d_axisymmetric",
        "source": SOURCE.replace("displacement_x", "displacement_r"),
        "solid": _held(y0="z"),
    },
    "3d": {"space": "3d", "solid": _held(x0="x", y0="y", z0="z")},
    "rubber": {
        "options": RUBBER,
        "e": "1e6 Pa",
        "alpha": 1e-3,
        "source": SOURCE.replace("7", "5"),
    },
    "radiation": {
        "source": SOURCE.replace("7", "6"),
        "heat": _conditions(
            "type: temperature, boundaries: x0, temperature: 1500 K",
            "type: radiation, boundaries: [x1, y1], emissivity: 0.9, "
            f"ambient_temperature: {T_REF} K",
        ),
    },
    "stiffness_of_the_temperature": {
        "e": '{expression: "200e9[Pa]*(1 - 0.004[1/K]*(temperature - 293.15[K]))"}',
        "solid": _held(x0="x", x1="x", y0="y"),
    },
    "three_physics": {
        "further": ELECTRIC,
        "couplings": "  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}\n",
    },
    "euler": {"initial": MARCH, "march": SPAN},
    "crank_nicolson": {
        "initial": MARCH,
        "march": SPAN + ", scheme: crank_nicolson",
        "options": RUBBER,
        "e": "1e6 Pa",
        "alpha": 1e-3,
        "source": SOURCE.replace("7", "5"),
    },
    "adaptive_step": {
        "heat": RAMP,
        "march": SPAN + ", adaptive: {tolerance: 1e-2, initial_step: 50 s}",
    },
    "state_variable": {
        "initial": MARCH,
        "march": SPAN,
        "k": '{expression: "50[W/(m*K)]*(1 + y1)"}',
        "states": 'state_variables: {y1: {physics: heat, initial: 0, coupling: implicit, rate: "'
        '0.001[1/s]*(temperature/300[K])^3*(1 - y1)"}}\n',
    },
}


@pytest.mark.parametrize("case", list(CASES))
def test_the_segregated_loop_gives_the_same(case: str, solve: Callable[..., Any]) -> None:
    given = {"source": SOURCE, "heat": _ends(100, 0), "solid": FREE, **CASES[case]}
    march = given.pop("march", "")
    kind = "transient" if march else "stationary"
    found = {}
    for strategy in ("segregated", "monolithic"):
        text = _model(**{**given, "step": _step(strategy, kind, march)})
        found[strategy], *_ = solve(f"{case}_{strategy}", text)
    one, other = found.values()
    context = one["heat"].context
    # the meshes are alike, and so are the numbers of the unknowns
    for label in one:
        assert one[label].u.x.array.shape == other[label].u.x.array.shape
    parts = _parts(one)
    values = {name: _norm(part, context.mesh) for name, part in parts.items()}
    for label in one:
        one[label].u.x.array[:] -= other[label].u.x.array
    errors = {n: _norm(p, context.mesh) / max(values[n], 1e-30) for n, p in parts.items()}
    print(f"{case}: {errors}")
    assert errors["temperature"] < 1e-8
    assert errors["displacement"] < 1e-8
    size = values["pressure"] > 1e-6 * values["displacement"]  # none: only round-off
    assert errors["pressure"] < (1e-7 if size else 1)


# ------------------------------------------------------------------------- enclosed

CLAMPED = _conditions("type: fixed, boundaries: [x0, x1, y0, y1]")


@pytest.mark.parametrize("options", [MIXED, RUBBER], ids=["linear", "rubber"])
def test_an_enclosed_incompressible_body(options: str, solve: Callable[..., Any]) -> None:
    """The source reads u_y, odd about the middle: its heat is zero in all.

    Without it the temperature is linear, and the ends are those that keep the volume.
    The linear problem is solved in a step or two: the balance of the pressure rows, which reads
    the temperature, is in the Jacobian.
    """
    rubber = options == RUBBER
    given = {"e": "1e6 Pa", "alpha": 1e-3} if rubber else {}

    def grown(hot: float) -> float:  # mean of (1 + alpha dT)^3 less 1, times 4 (hot + 0.1)
        return (1 + hot) ** 4 - (1 - 0.1) ** 4 - 4 * (hot + 0.1)

    hot = _root(grown, 0.05, 0.2) / 1e-3 if rubber else 100.0
    source = f"{2e5 if rubber else 5e8!r}[W/m^4]*displacement_y"
    found = {}
    for strategy in ("segregated", "monolithic"):
        step = _step(strategy)
        text = _model(source, _ends(hot, -100), CLAMPED, step=step, options=options, **given)
        _, fields, group = solve(f"enclosed_{strategy}", text)
        found[strategy] = [
            (fields[name].minimum, fields[name].maximum)
            for name in ("temperature", "displacement", "pressure")
        ]
        print(f"enclosed {options} {strategy}: {group['iterations']}, {found[strategy]}")
    for one, other in zip(*found.values(), strict=True):
        assert one == pytest.approx(other, rel=1e-7, abs=1e-7 * max(map(abs, other)))
    assert group["iterations"] <= (8 if rubber else 3)


@pytest.mark.parametrize("rate", [1e7, 1e10])
def test_an_expansion_that_does_not_fit(
    rate: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The enclosed body is refused with the converged fields, as in the segregated loop.

    That loop diverges with the larger rate, whose matrix delays many pivots (its fields are not
    scaled: the operator has the derivative of the balance too).
    """
    source = f"2e4[W/m^3] + {rate!r}[W/m^4]*displacement_x"
    told = {}
    for strategy in ("segregated", "monolithic") if rate < 1e8 else ("monolithic",):
        text = _model(source, _ends(100, -100), CLAMPED, step=_step(strategy))
        report = run(write_model(strategy, text), shared_dir / strategy)
        assert not report.ok
        [told[strategy]] = [str(p).split("solving: ")[1] for p in report.problems]
    print(told)
    assert "its thermal expansion does not fit" in told["monolithic"]
    assert told.get("segregated", told["monolithic"]) == told["monolithic"]
