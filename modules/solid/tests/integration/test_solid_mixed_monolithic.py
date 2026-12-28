"""Mixed solid in a monolithic group with heat, each reading the other (ADR 0037, ADR 0018).

The solid expands with the temperature (``thermal_expansion``) and the heat source reads the
displacement, so the temperature, the displacement and the pressure are one system.

- MMS in plane strain, 3D and axisymmetric, the source with a term in the displacement: rates of
  the three fields.
- Closed form: a body at a uniform temperature, linear and rubber.
- The converged segregated loop, whose solver is another: the same fields.
- Enclosed bodies with ``poissons_ratio: 0.5``: the level of the pressure, against a closed form
  (two bodies in a group, 3D) and the loop (in time too), and what does not fit.
- A body at the reference temperature, whose thermal strain is round-off, and very small
  expansions, solved to their value.
- The pseudo-transient continuation, forced: the same fields.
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
  regions: [{regions}]
  boundaries: [{names}]
  source: {shape}
mesh: {{max_size: {h} m}}
materials:
  m:
    regions: [{regions}]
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
    sources:
      - {{type: heat_source, regions: [{regions}], power_density: {{expression: "{source}"}}}}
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
    size = given.pop("size", "[1 m, 0.5 m, 0.25 m]" if dim == 3 else "[1 m, 0.5 m]")
    primitive, origin = "box" if dim == 3 else "rectangle", ", ".join(["0 m"] * dim)
    values = {
        "space": space,
        "regions": "body",
        "names": ", ".join(s.split(":")[0].strip() for s in SIDES[dim].split(",")),
        "shape": f"{{primitive: {primitive}, origin: [{origin}], size: {size}, "
        f"sides: {{{SIDES[dim]}}}}}",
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


Manufactured = tuple[str, str, str, Callable[[Any], dict[str, Any]]]


def _each(kind: str, given: Mapping[str, str], unit: str) -> str:
    return ", ".join(
        f'{kind}_{a}: {{expression: "({value})*1[{unit}]"}}' for a, value in given.items()
    )


def _sections(
    held: str,
    moved: Mapping[str, str],
    loaded: str,
    pull: Mapping[str, str],
    force: Mapping[str, str],
) -> str:
    """Return the solid's section: given displacements (m), tractions (Pa) and forces (N/m^3)."""
    solid = _conditions(
        f"type: prescribed_displacement, boundaries: [{held}], "
        f"{_each('displacement', moved, 'm')}",
        f"type: traction, boundaries: {loaded}, {_each('traction', pull, 'Pa')}",
    )
    loads = _each("force_density", force, "N/m^3")
    return solid + f"\n    sources: [{{type: body_force, regions: body, {loads}}}]"


def _manufactured(nu: float, dim: int = 2) -> Manufactured:
    """Source, conditions and solution: s the product of the sines, dT = RISE s, p = SQUEEZE s.

    u = grad(phi) + (d psi/dy, -d psi/dx, 0) with lap(phi) = 3 alpha dT - p / K = d s and
    psi = SPIN sin(pi x) sin(pi y). The heat source has READS (u_x - displacement_x) added, zero
    in the solution.
    """
    axes = "xyz"[:dim]
    d = 3 * ALPHA * RISE - SQUEEZE * 3 * (1 - 2 * nu) / (2 * MU * (1 + nu))
    slope, turn = -d / (dim * math.pi), SPIN * math.pi

    def product(cosine: str, within: str = axes) -> str:
        return "*".join(f"{'cos' if a in cosine else 'sin'}(pi*{a}/1[m])" for a in within)

    curl = {"x": (turn, "y"), "y": (-turn, "x"), "z": (0.0, "")}
    drop, swirl = (SQUEEZE - 4 / 3 * MU * d) * math.pi, 2 * math.pi**2 * MU
    moved, force = {}, {}
    for a in axes:
        size, other = curl[a]
        spun = product(other, "xy")
        moved[a] = f"({slope!r}*{product(a)} + {size!r}*{spun})"
        force[a] = f"{drop!r}*{product(a)} + {swirl * size!r}*{spun}"
    # on x = 1 m, where s and p are zero
    pull = {"x": f"{-2 * MU * SPIN * math.pi**2!r}*cos(pi*y/1[m])"}
    pull |= {a: f"{2 * MU * d / dim!r}*{product(a, axes[1:])}" for a in axes[1:]}
    held = ", ".join(["x0", *(f"{a}{end}" for a in axes[1:] for end in "01")])
    heat = _conditions(f"type: temperature, boundaries: [{held}, x1], temperature: {T_REF} K")
    source = (
        f"{dim * math.pi**2 * RISE!r}*{product('')}*1[W/m^3] + "
        f"{READS!r}[W/m^4]*({moved['x']}*1[m] - displacement_x)"
    )

    def exact(x: Any) -> dict[str, Any]:
        import ufl

        s = ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1])
        psi = SPIN * s
        if dim == 3:
            s = s * ufl.sin(ufl.pi * x[2])
        phi = -d / (dim * math.pi**2) * s
        spin = [psi.dx(1), -psi.dx(0), 0]
        return {
            "temperature": T_REF + RISE * s,
            "displacement": ufl.as_vector([phi.dx(i) + spin[i] for i in range(dim)]),
            "pressure": SQUEEZE * s,
        }

    return source, heat, _sections(held, moved, "x1", pull, force), exact


def _manufactured_about_an_axis(nu: float) -> Manufactured:
    """The same in r and z: g = lap(r^4 sin(pi z)), dT = t g, p = q g, u = grad(phi) + w r^4 e_z.

    phi = m r^4 sin(pi z), so div u = m g, which gives t.
    """
    m, q, w = 0.01, 0.02, 0.05
    t = (m + q * 3 * (1 - 2 * nu) / (2 * MU * (1 + nu))) / (3 * ALPHA)
    r, z = "(r/1[m])", "(pi*z/1[m])"
    g = f"(16*{r}^2 - pi^2*{r}^4)*sin{z}"
    moved = {
        "r": f"{4 * m!r}*{r}^3*sin{z}",
        "z": f"({m * math.pi!r}*cos{z} + {w!r})*{r}^4",
    }
    drop = q - 4 / 3 * MU * m
    force = {
        "r": f"{drop!r}*(32*{r} - 4*pi^2*{r}^3)*sin{z}",
        "z": f"{drop!r}*pi*(16*{r}^2 - pi^2*{r}^4)*cos{z} - {16 * MU * w!r}*{r}^2",
    }
    pull = {"r": f"{MU * (4 * w - 8 * m * math.pi)!r}*{r}^3", "z": "0"}  # on z = 1 m
    heat = _conditions(
        "type: temperature, boundaries: [x1, y0, y1], temperature: "
        f'{{expression: "{T_REF}[K] + {t!r}*{g}*1[K]"}}'
    )
    source = (  # -lap g, and the term in the displacement
        f"{-t!r}*(64 - 32*pi^2*{r}^2 + pi^4*{r}^4)*sin{z}*1[W/m^3] + "
        f"{READS!r}[W/m^4]*({moved['r']}*1[m] - displacement_r)"
    )

    def exact(x: Any) -> dict[str, Any]:
        import ufl

        waves = ufl.sin(ufl.pi * x[1])
        rise = (16 * x[0] ** 2 - ufl.pi**2 * x[0] ** 4) * waves
        along = (m * ufl.pi * ufl.cos(ufl.pi * x[1]) + w) * x[0] ** 4
        return {
            "temperature": T_REF + t * rise,
            "displacement": ufl.as_vector([4 * m * x[0] ** 3 * waves, along]),
            "pressure": q * rise,
        }

    return source, heat, _sections("x1, y0", moved, "y1", pull, force), exact


@pytest.mark.parametrize(
    ("space", "nu", "divisions"),
    [
        *(("2d", nu, (4, 8, 16)) for nu in (0.3, 0.4999, 0.5)),
        *(("2d_axisymmetric", nu, (4, 8, 16)) for nu in (0.4999, 0.5)),
        ("3d", 0.5, (3, 6)),
    ],
)
def test_mms(space: str, nu: float, divisions: tuple[int, ...], solve: Callable[..., Any]) -> None:
    import numpy as np
    import ufl

    if space == "2d_axisymmetric":
        source, heat, solid, exact = _manufactured_about_an_axis(nu)
    else:
        source, heat, solid, exact = _manufactured(nu, int(space[0]))
    size = f"[{', '.join(['1 m'] * (3 if space == '3d' else 2))}]"
    errors: dict[str, list[float]] = {}
    for n in divisions:
        given = {"space": space, "size": size, "h": 1 / n, "alpha": ALPHA, "k": "1 W/(m*K)"}
        text = _model(source, heat, solid, nu=nu, e=f"{2 * MU * (1 + nu)} Pa", **given)
        members, *_ = solve(f"mms_{space}_{nu}_{n}", text)
        mesh = members["heat"].context.mesh
        wanted = exact(ufl.SpatialCoordinate(mesh))
        for name, found in _parts(members).items():
            rise = wanted[name] - (T_REF if name == "temperature" else 0 * wanted[name])
            error = _norm(found - wanted[name], mesh) / _norm(rise, mesh)
            errors.setdefault(name, []).append(error)
    h = np.log(1 / np.array(divisions))
    rates = {name: np.polyfit(h, np.log(found), 1)[0] for name, found in errors.items()}
    print(f"MMS {space} nu={nu}: {rates}, {errors}")
    assert rates["temperature"] == pytest.approx(3, abs=0.4)
    assert rates["displacement"] == pytest.approx(3, abs=0.4)
    assert rates["pressure"] > 1.8


@pytest.mark.parametrize(("options", "nu", "most"), [("{}", 0.3, 1), (MIXED, 0.5, 2)])
def test_newtons_method_about_an_axis(
    options: str, nu: float, most: int, solve: Callable[..., Any]
) -> None:
    """A linear problem takes the iterations of a plane one: the matrix is the derivative.

    Integrated with its own, lower, degree it is not, in the terms in 1/r (ADR 0018): 9
    iterations in the mixed form, and an error in the other.
    """
    source, heat, solid, _ = _manufactured_about_an_axis(nu)
    given = {"space": "2d_axisymmetric", "size": "[1 m, 1 m]", "h": 0.25, "alpha": ALPHA}
    e = f"{2 * MU * (1 + nu)} Pa"
    text = _model(source, heat, solid, nu=nu, e=e, k="1 W/(m*K)", options=options, **given)
    *_, group = solve("about_an_axis", text)
    print(f"{options}: {group['iterations']} iterations")
    assert group["iterations"] <= most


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


def _apart(one: Mapping[str, _Member], other: Mapping[str, _Member]) -> dict[str, float]:
    """L2 differences of the fields of two runs, relative to the first, whose arrays they take.

    The meshes are alike, and so are the numbers of the unknowns.
    """
    mesh = one["heat"].context.mesh
    parts = _parts(one)
    sizes = {name: _norm(part, mesh) for name, part in parts.items()}
    for label in one:
        assert one[label].u.x.array.shape == other[label].u.x.array.shape
        one[label].u.x.array[:] -= other[label].u.x.array
    return {name: _norm(part, mesh) / sizes[name] for name, part in parts.items()}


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
    "explicit_state_variable": {
        "initial": MARCH,
        "march": SPAN,
        "k": '{expression: "50[W/(m*K)]*(1 + y1)"}',
        "states": 'state_variables: {y1: {physics: heat, initial: 0, coupling: explicit, rate: "'
        '0.001[1/s]*(temperature/300[K])^3*(1 - y1)"}}\n',
    },
    "highest_temperature": {  # the hot end falls again, below the start
        "initial": MARCH,
        "heat": _conditions(
            "type: temperature, boundaries: x0, temperature: "
            f'{{expression: "{T_REF}[K] + 100[K]*sin(pi*t/1500[s])"}}'
        ),
        "march": SPAN,
        "k": '{expression: "50[W/(m*K)]*(1 + 0.02[1/K]*(hottest - 293[K]))"}',
        "states": "state_variables: {hottest: {physics: heat, unit: K, initial: 293 K, "
        "maximum: temperature}}\n",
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
    errors = _apart(*found.values())
    print(f"{case}: {errors}")
    assert errors["temperature"] < 1e-8
    assert errors["displacement"] < 1e-8
    assert errors["pressure"] < 1e-7


# ------------------------------------------------------------------- hardly any strain
STILL = "1e7[W/m^4]*displacement_x"
"""A heat source that is zero in a body that does not move."""


@pytest.mark.parametrize("nu", [0.3, 0.5])
@pytest.mark.parametrize("read", ["temperature", "potential"])
def test_a_body_at_rest(read: str, nu: float, solve: Callable[..., Any]) -> None:
    """The strain is the round-off of T - T_ref, new in every iteration: nothing to converge."""
    given: dict[str, Any] = {}
    if read == "potential":  # the stiffness reads a field of a third physics
        given = {
            "further": ELECTRIC.replace(": 0 V", ": 1 V"),
            "couplings": "  joule: {type: joule_heating, "
            "physics: {electric: electric, heat: heat}}\n",
            "e": '{expression: "200e9[Pa]*(1 + electric_potential/1[V])"}',
        }
    text = _model(STILL, _ends(0, 0), FREE, nu=nu, **given)
    _, fields, group = solve(f"rest_{read}_{nu}", text)
    largest = max(abs(fields["displacement"].minimum), abs(fields["displacement"].maximum))
    print(f"at rest, {read}, nu={nu}: {largest} m, {group['iterations']}")
    assert largest < 1e-16  # of a body of 1 m; 1e-11 K would give 1.8e-16 m
    assert group["iterations"] <= 2


@pytest.mark.parametrize("rise", [1e-3, 1e-8])
def test_a_very_small_expansion(rise: float, solve: Callable[..., Any]) -> None:
    """Not taken for round-off: k and E change by their own value over the rise.

    A temperature near 293 K is known to 6e-14 K, so a rise of 1e-8 K to 6e-6.
    """
    text = "[{0}]*(1 + (temperature - 293.15[K])/{1!r}[K])"
    found = {}
    for strategy in ("segregated", "monolithic"):
        given = {
            "k": f'{{expression: "50{text.format("W/(m*K)", rise)}"}}',
            "e": f'{{expression: "200e9{text.format("Pa", rise)}"}}',
        }
        model = _model(STILL, _ends(rise, 0), FREE, step=_step(strategy), **given)
        _, fields, _ = solve(f"small_{strategy}", model)
        found[strategy] = fields["displacement"].maximum
    print(f"rise {rise} K: {found}")
    assert found["monolithic"] > 1e-5 * rise
    known = 1e-8 + 6e-13 / rise
    assert found["monolithic"] == pytest.approx(found["segregated"], rel=known, abs=0)


# ------------------------------------------------------------------------- enclosed

CLAMPED = _conditions("type: fixed, boundaries: [x0, x1, y0, y1]")


def _held_bar(length: float, hot: float, rate: float) -> tuple[float, Callable[[Any], Any]]:
    """Rise at the far end that keeps the volume, and the fields, of a bar between rollers.

    div u = 3 alpha dT and -k lap(dT) = rate u, with u = 0 at both ends and dT = hot at x = 0:
    the third derivative of dT is -c^3 dT. Then p = 4 mu alpha dT, of zero mean. The second value
    takes x (UFL) to dT, u and p.
    """
    import numpy as np

    alpha, k, mu = 12e-6, 50.0, 200e9 / 3
    c = (3 * alpha * rate / k) ** (1 / 3)
    slopes = c * np.array([-1, 0.5 + 0.75**0.5 * 1j, 0.5 - 0.75**0.5 * 1j])
    rows = np.array([slopes**2, slopes**2 * np.exp(slopes * length), np.ones(3)])
    a = np.linalg.solve(rows, [0, 0, hot])

    def fields(x: Any) -> tuple[Any, Any, Any]:
        import ufl

        def total(sizes: Any) -> Any:  # of the exponentials; the last two are conjugate
            waves, turn = ufl.exp(float(slopes[1].real) * x), float(slopes[1].imag) * x
            real, imaginary = 2 * float(sizes[1].real), 2 * float(sizes[1].imag)
            both = waves * (real * ufl.cos(turn) - imaginary * ufl.sin(turn))
            return float(sizes[0].real) * ufl.exp(-c * x) + both

        rise = total(a)
        return rise, -k / rate * total(a * slopes**2), 4 * mu * alpha * rise

    return float((a @ np.exp(slopes * length)).real), fields


@pytest.mark.parametrize("case", ["two_bodies", "3d"])
def test_enclosed_bodies_against_the_closed_form(case: str, solve: Callable[..., Any]) -> None:
    """Bars between rollers; two apart in one group have a level and a balance each."""
    import ufl

    rate, high = 2e8, 0.1  # W/m^4, m
    bars = [(0.0, 1.0, 100.0), (1.2, 0.6, -60.0)] if case == "two_bodies" else [(0.0, 1.0, 100.0)]
    found = [_held_bar(length, hot, rate) for _, length, hot in bars]
    if case == "two_bodies":
        given: dict[str, Any] = {"space": "2d", "regions": "a, b", "h": 0.05}
        shapes, sides = [], []
        for name, (start, length, _) in zip("ab", bars, strict=True):
            shapes.append(
                f"s{name}: {{primitive: rectangle, origin: [{start} m, 0 m], "
                f"size: [{length} m, {high} m]}}"
            )
            each = {"x0": "xmin", "x1": "xmax", "y0": "ymin", "y1": "ymax"}
            sides += [f"{name}_{side}: [s{name}.{at}]" for side, at in each.items()]
        given["names"] = ", ".join(side.split(":")[0] for side in sides)
        given["shape"] = (
            f"{{shapes: {{{', '.join(shapes)}}}, regions: {{a: sa, b: sb}}, "
            f"boundaries: {{{', '.join(sides)}}}}}"
        )
        prefixes = ["a_", "b_"]
    else:
        given = {"space": "3d", "size": f"[1 m, {high} m, {high} m]", "h": 0.05}
        prefixes = [""]
    axes = "xyz" if case == "3d" else "xy"
    ends = [
        f"type: temperature, boundaries: {prefix}{side}, temperature: {T_REF + rise!r} K"
        for prefix, (_, _, hot), (far, _) in zip(prefixes, bars, found, strict=True)
        for side, rise in (("x0", hot), ("x1", far))
    ]
    solid = _held(**{f"{p}{a}{end}": a for p in prefixes for a in axes for end in "01"})
    text = _model(f"{rate!r}[W/m^4]*displacement_x", _conditions(*ends), solid, **given)
    members, _, group = solve(f"held_{case}", text)
    mesh = members["heat"].context.mesh
    x = ufl.SpatialCoordinate(mesh)
    rise, moved, pressure = found[0][1](x[0])
    if case == "two_bodies":
        near = ufl.lt(x[0], 1.1)
        others = found[1][1](x[0] - bars[1][0])
        rise, moved, pressure = (
            ufl.conditional(near, one, other)
            for one, other in zip((rise, moved, pressure), others, strict=True)
        )
    exact = {
        "temperature": rise,
        "displacement": ufl.as_vector([moved, *[0] * (len(axes) - 1)]),
        "pressure": pressure,
    }
    parts = _parts(members)
    parts["temperature"] = parts["temperature"] - T_REF
    errors = {n: _norm(parts[n] - v, mesh) / _norm(v, mesh) for n, v in exact.items()}
    print(f"held {case}: far ends {[f for f, _ in found]}, {errors}, {group['iterations']}")
    assert errors["temperature"] < 1e-3
    assert errors["displacement"] < 1e-3
    assert errors["pressure"] < 1e-2
    assert group["iterations"] <= 3


def test_an_enclosed_body_in_time(solve: Callable[..., Any]) -> None:
    """The balance follows the temperature of every step, as in the loop."""
    found, source = {}, "5e8[W/m^4]*displacement_y"
    for strategy in ("segregated", "monolithic"):
        step = _step(strategy, "transient", SPAN)
        text = _model(source, _ends(100, -100), CLAMPED, step=step, initial=MARCH)
        found[strategy], *_ = solve(f"in_time_{strategy}", text)
    errors = _apart(*found.values())
    print(f"enclosed in time: {errors}")
    assert max(errors.values()) < 1e-8


@pytest.mark.parametrize("held", ["free", "enclosed"])
def test_the_continuation_gives_the_same(
    held: str, solve: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Newton's method made to fail at first; the pseudo-transient steps then lead to the end."""
    from omphys.infrastructure.fenicsx import nonlinear

    source, heat, solid = SOURCE, _ends(100, 0), FREE
    if held == "enclosed":
        source, heat, solid = "5e8[W/m^4]*displacement_y", _ends(100, -100), CLAMPED
    text = _model(source, heat, solid)
    direct, *_ = solve(f"direct_{held}", text)
    attempts: list[str] = []
    attempt = nonlinear._run

    def failing(problem: Any, *args: Any, **named: Any) -> bool:
        prefix = str(problem.solver.getOptionsPrefix())
        attempts.append(prefix)
        if "monolithic" in prefix and len(attempts) <= 2:  # with the rows weighted, and without
            return False
        return attempt(problem, *args, **named)

    monkeypatch.setattr(nonlinear, "_run", failing)
    marched, *_ = solve(f"marched_{held}", text)
    errors = _apart(direct, marched)
    print(f"continuation {held}: {errors}, {len(attempts)} solves")
    assert sum("ptc_" in prefix for prefix in attempts) > 3
    assert max(errors.values()) < 1e-8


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


def test_an_expansion_that_does_not_fit(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The enclosed body is refused with the converged fields, as in the segregated loop."""
    told = []
    for strategy in ("segregated", "monolithic"):
        text = _model(SOURCE, _ends(100, -100), CLAMPED, step=_step(strategy))
        report = run(write_model(strategy, text), shared_dir / strategy)
        assert not report.ok
        told += [str(p).split("solving: ")[1] for p in report.problems]
    print(told)
    assert "its thermal expansion does not fit" in told[1]
    assert told == [told[1]] * 2
