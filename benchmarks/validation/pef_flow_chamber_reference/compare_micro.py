r"""Stage 2b: the cell-scale electric model without pores, against the exact solution and E4.

**Exact solution.** A sphere with concentric shells in a uniform field
:math:`\mathbf{E}_0 = -g\,\hat{\mathbf{z}}` (potential :math:`g z` far away), steady
currents, one conductivity per layer: in each layer :math:`k` (0 the medium, then
the shells outside in, the last one the core) the potential is

.. math::

    \phi_k(\rho, \theta) = \left(A_k \rho + \frac{B_k}{\rho^2}\right)\cos\theta,

with :math:`A_0 = g` (the far field) and :math:`B_{\text{core}} = 0` (finite at the
centre); continuity of :math:`\phi` and of :math:`\sigma\,\partial\phi/\partial\rho`
at each interface gives the other coefficients (:class:`LayeredSphere`). The
transmembrane voltage is either the jump of the potential across the membrane,
:math:`\phi(R_1, \theta) - \phi(R_2, \theta)`, or :math:`|\mathbf{E}|\,d_m` on the
membrane's mid-line (the reference's definition); the same for the wall.

**Omphys runs** (``build_models.py micro_*``, ``omphys run`` or ``omphys sweep``):
point probes every few degrees on the faces and the mid-lines of the membrane and of
the wall give both definitions; the manifest gives the terminal current and the
mean of :math:`|\nabla V|\,d` over each shell (``output.region_integrals``).

* ``micro_far_L*``: the cell in a box ``FAR_BOX`` times its radius, against the
  exact solution (the box changes the field at the cell by about
  :math:`(R/L)^3`), on three meshes; errors as fractions of the exact value at the
  pole, and their rates of convergence.
* ``micro_L*``: the reference's box, for the cases ``MICRO_CASES``: values at the
  poles, terminal current, and the change between meshes. With the reference export
  E4 (folder in ``OMPHYS_REFERENCE_E4``), also against it.

The reference's values are private: the report goes to the terminal and to
``results/micro_comparison.md`` (git-ignored), and with ``--out DIR`` also to that
folder, with the Vm(theta) tables. Without ``parameters.local.yaml`` it prints
``skipped`` and exits with 0.

Usage (FEM environment)::

    python compare_micro.py [--out DIR] [variant ...]
"""

from __future__ import annotations

import csv
import json
import math
import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import numpy as np

CASE_DIR = Path(__file__).resolve().parent
LOCAL = CASE_DIR / "parameters.local.yaml"
RESULTS = CASE_DIR / "results"
E4_ROOT = "OMPHYS_REFERENCE_E4"  # folder of the reference export E4 (pore-free cell, stationary)
# Provisional tolerances against E4 (plan, stage 2b).
E4_POLE = 0.005
E4_RMS = 0.01
E4_CURRENT = 0.005


@dataclass(frozen=True)
class LayeredSphere:
    """Exact steady potential of concentric spherical layers in a uniform field.

    Parameters
    ----------
    radii : tuple of float
        Outer radius of each layer inside the medium, outside in (m), decreasing.
    sigmas : tuple of float
        Conductivity of the medium, then of each layer, outside in (S/m);
        ``len(sigmas) == len(radii) + 1``.
    gradient : float
        Far-field potential gradient along z, g (V/m): the potential tends to g z.
    """

    radii: tuple[float, ...]
    sigmas: tuple[float, ...]
    gradient: float

    def coefficients(self) -> tuple[np.ndarray, np.ndarray]:
        """Return A_k and B_k (k = 0 the medium, ..., the core), in V/m and V m^2."""
        n = len(self.radii)
        if len(self.sigmas) != n + 1 or list(self.radii) != sorted(self.radii, reverse=True):
            msg = "radii must decrease and there must be one more conductivity"
            raise ValueError(msg)
        # Unknowns: B_0, (A_k, B_k) for the shells, A_core.
        index: dict[tuple[str, int], int] = {("B", 0): 0}
        for k in range(1, n):
            index["A", k] = len(index)
            index["B", k] = len(index)
        index["A", n] = len(index)
        size = len(index)
        matrix = np.zeros((size, size))
        rhs = np.zeros(size)
        for i, a in enumerate(self.radii):  # interface between layers i and i + 1
            rows = (2 * i, 2 * i + 1)
            for k, sign in ((i, 1.0), (i + 1, -1.0)):
                sigma = self.sigmas[k]
                terms = {"A": (a, sigma), "B": (a**-2, -2 * sigma * a**-3)}
                for kind, (value, flux) in terms.items():
                    if kind == "A" and k == 0:
                        rhs[rows[0]] -= sign * value * self.gradient
                        rhs[rows[1]] -= sign * flux * self.gradient
                    elif (kind, k) in index:
                        matrix[rows[0], index[kind, k]] += sign * value
                        matrix[rows[1], index[kind, k]] += sign * flux
        solution = np.linalg.solve(matrix, rhs)
        a_coef = np.array([self.gradient] + [solution[index["A", k]] for k in range(1, n + 1)])
        b_coef = np.array([solution[index["B", k]] for k in range(n)] + [0.0])
        return a_coef, b_coef

    def layer(self, rho: float) -> int:
        """Index of the layer that holds the spherical radius ``rho``."""
        return sum(1 for a in self.radii if rho < a)

    def potential(self, rho: float, theta: np.ndarray) -> np.ndarray:
        """Potential at (rho, theta) minus that of the centre plane (V)."""
        a_coef, b_coef = self.coefficients()
        k = self.layer(rho)
        return (a_coef[k] * rho + b_coef[k] / rho**2) * np.cos(theta)

    def field_norm(self, rho: float, theta: np.ndarray) -> np.ndarray:
        """|E| at (rho, theta) (V/m)."""
        a_coef, b_coef = self.coefficients()
        k = self.layer(rho)
        radial = (a_coef[k] - 2 * b_coef[k] / rho**3) * np.cos(theta)
        polar = (a_coef[k] + b_coef[k] / rho**3) * np.sin(theta)
        return np.hypot(radial, polar)

    def shell_voltages(self, shell: int, theta: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Jump of the potential across shell ``shell`` (1 the outer) and |E| d on its mid-line."""
        outer, inner = self.radii[shell - 1], self.radii[shell]
        middle = (outer + inner) / 2
        # Evaluate the jump inside the shell, at its faces (the layer of a face is ambiguous).
        a_coef, b_coef = self.coefficients()
        jump = (
            a_coef[shell] * (outer - inner) + b_coef[shell] * (outer**-2 - inner**-2)
        ) * np.cos(theta)
        return jump, self.field_norm(middle, theta) * (outer - inner)

    def shell_max(self, shell: int) -> float:
        """Largest |E| d over shell ``shell`` (1 the outer), its faces included (V).

        |E|^2 = R(rho)^2 cos^2 + P(rho)^2 sin^2 is affine in cos^2, so its largest value
        over theta is max(|R|, |P|); over rho it is taken on a fine grid, ends included.
        """
        outer, inner = self.radii[shell - 1], self.radii[shell]
        a_coef, b_coef = self.coefficients()
        rho = np.linspace(inner, outer, 2001)
        radial = np.abs(a_coef[shell] - 2 * b_coef[shell] / rho**3)
        polar = np.abs(a_coef[shell] + b_coef[shell] / rho**3)
        return float(np.max(np.maximum(radial, polar)) * (outer - inner))


# --------------------------------------------------------------------------- Omphys runs


def _column(row: dict[str, str], field: str) -> float:
    (key,) = (k for k in row if k.startswith(f"{field} ["))
    return float(row[key])


def read_probes(path: Path, field: str) -> dict[str, float]:
    """Probe name -> value of ``field`` in a probe CSV file (stationary: one instant)."""
    with path.open(encoding="utf-8", newline="") as stream:
        return {row["probe"]: _column(row, field) for row in csv.DictReader(stream)}


@dataclass(frozen=True)
class MicroResult:
    """Quantities of one stationary run of the layered cell (SI units)."""

    theta_deg: np.ndarray
    vm_jump: np.ndarray
    vm_field: np.ndarray
    vw_jump: np.ndarray
    vw_field: np.ndarray
    pole_vm: float  # |E| d_m at the pole probe of the membrane (the 0 degree one without it)
    pole_vw: float  # |E| d_w at the pole probe of the wall (idem)
    current: float  # into the top terminal (A)
    current_balance: float  # top + bottom, relative to the current
    mean_vm: float
    mean_vw: float
    max_vm: float  # largest |E| d_m over the membrane, its faces included (region series)
    max_vw: float  # idem over the wall
    triangles: int
    elapsed: float


def read_run(
    folder: Path, d_membrane: float, d_wall: float, stem: str = "micro_electric"
) -> MicroResult:
    """Read the probes and the manifest of one run of ``model_micro`` (lengths in m)."""
    potential = read_probes(folder / f"{stem}_probes.csv", "electric_potential")
    norm = read_probes(folder / f"{stem}_electric_field_norm_probes.csv", "electric_field_norm")
    angles = sorted({int(name[-3:]) for name in potential if name.startswith("membrane_mid_")})

    def series(values: dict[str, float], prefix: str) -> np.ndarray:
        return np.array([values[f"{prefix}_{a:03d}"] for a in angles])

    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    currents = {
        b["boundary"]: b["value"]
        for b in manifest["boundary_quantities"]
        if b["name"] == "current"
    }
    regions = {
        q["name"]: q["value"]
        for q in manifest.get("region_quantities", [])
        if q["region"] is not None
    }
    current = -currents["top"]
    return MicroResult(
        theta_deg=np.array(angles, dtype=float),
        vm_jump=series(potential, "membrane_out") - series(potential, "membrane_in"),
        vm_field=series(norm, "membrane_mid") * d_membrane,
        vw_jump=series(potential, "wall_out") - series(potential, "membrane_out"),
        vw_field=series(norm, "wall_mid") * d_wall,
        pole_vm=norm.get("pole_membrane", norm["membrane_mid_000"]) * d_membrane,
        pole_vw=norm.get("pole_wall", norm["wall_mid_000"]) * d_wall,
        current=current,
        current_balance=(currents["top"] + currents["bottom"]) / current,
        mean_vm=regions.get("membrane_mean_vm", math.nan),
        mean_vw=regions.get("wall_mean_vw", math.nan),
        max_vm=regions.get("membrane_max_vm", math.nan),
        max_vw=regions.get("wall_max_vw", math.nan),
        triangles=int(manifest.get("mesh", {}).get("cells", 0)),
        elapsed=float(manifest.get("elapsed_s", math.nan)),
    )


def verification_errors(result: MicroResult, sphere: LayeredSphere) -> dict[str, float]:
    """Errors of each Vm(theta) and Vw(theta) definition against the exact solution.

    ``<name>``: the largest error over theta, as a fraction of the largest exact
    value; ``<name>_pole``: the relative error at the top pole.
    """
    theta = np.radians(result.theta_deg)
    vm_jump, vm_field = sphere.shell_voltages(2, theta)
    vw_jump, vw_field = sphere.shell_voltages(1, theta)
    errors = {}
    for name, found, exact in (
        ("vm_jump", result.vm_jump, vm_jump),
        ("vm_field", result.vm_field, vm_field),
        ("vw_jump", result.vw_jump, vw_jump),
        ("vw_field", result.vw_field, vw_field),
    ):
        errors[name] = float(np.max(np.abs(found - exact)) / np.max(np.abs(exact)))
        errors[f"{name}_pole"] = float((found[0] - exact[0]) / exact[0])
    for name, found, shell in (("vm_max", result.max_vm, 2), ("vw_max", result.max_vw, 1)):
        exact_max = sphere.shell_max(shell)
        errors[name] = float((found - exact_max) / exact_max)
    errors["vm_pole_probe"] = float((result.pole_vm - vm_field[0]) / vm_field[0])
    errors["vw_pole_probe"] = float((result.pole_vw - vw_field[0]) / vw_field[0])
    return errors


def effective_current(sphere: LayeredSphere, r_box: float, height: float) -> float:
    """Return the current through a box (radius r_box, height H) holding one cell, dilute limit.

    The medium's current sigma_0 g pi r^2, changed by the cell's dipole: with
    B_0 = beta g R^3, sigma_eff = sigma_0 (1 - 3 f beta), f the cell's volume fraction.
    """
    _, b_coef = sphere.coefficients()
    radius = sphere.radii[0]
    beta = b_coef[0] / (sphere.gradient * radius**3)
    fraction = (4 / 3) * radius**3 / (r_box**2 * height)
    return sphere.sigmas[0] * sphere.gradient * math.pi * r_box**2 * (1 - 3 * fraction * beta)


# --------------------------------------------------------------------------- E4


def read_csv_columns(path: Path) -> dict[str, np.ndarray]:
    """Return the numeric columns of a CSV table with one header line, by header."""
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    header, data = rows[0], np.array([[float(v) for v in row] for row in rows[1:] if row])
    return {name: data[:, i] for i, name in enumerate(header)}


def read_e4_summary(root: Path) -> list[dict[str, str]]:
    """Return the rows of ``e4_summary.csv`` (one per case and reference variant)."""
    path = root / "e4_summary.csv"
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _column_named(columns: Iterable[str], prefix: str) -> str:
    (name,) = (c for c in columns if c.startswith(prefix))
    return name


def _relative(found: float, row: dict[str, str], prefix: str) -> float:
    """Relative difference of magnitudes, ``found`` against the E4 column ``prefix...``."""
    reference = abs(float(row[_column_named(row, prefix)]))
    return (abs(found) - reference) / reference


def _rms(found: np.ndarray, theta: np.ndarray, table: dict[str, np.ndarray], prefix: str) -> float:
    """RMS of ``found`` minus the E4 profile at the angles ``theta``, over its largest value."""
    column = table[_column_named(table, prefix)]
    reference = np.interp(theta, table["theta (deg)"], column)
    return float(np.sqrt(np.mean((found - reference) ** 2)) / np.max(np.abs(reference)))


def _pass(error: float, tolerance: float) -> str:
    return "pass" if abs(error) <= tolerance else "FAIL"


def compare_e4(results: dict[str, MicroResult], root: Path, lines: list[str]) -> None:
    """Compare the finest reference-box run of each case with the E4 tables.

    E4 (``e4_notes.md`` in its folder): per case and reference variant,
    ``e4_<case>_<variant>_membrane.csv`` and ``..._wall.csv`` (columns
    ``theta (deg)``, ``Vm=|E|*d_m`` or ``Vw=|E|*d_w``, and the potential jump
    ``dV_membrane...``, on fine angle steps), and ``e4_summary.csv`` (pole values
    ``Vm_pole...``, ``Vw_pole...``, ``dV_membrane_pole`` and the terminal current
    ``I0_1``). Columns are found by the start of their names.
    Every reference variant found is compared; the profiles are interpolated to the
    Omphys angles.
    """
    summary = read_e4_summary(root)
    if not summary:
        lines.append(f"E4: no e4_summary.csv in {root}: skipped\n")
        return
    lines.append("## Against E4 (reference, pore-free, stationary)\n")
    lines.append(
        f"Tolerances (provisional): pole {E4_POLE:.1%}, Vm(theta) RMS {E4_RMS:.0%} of its "
        f"largest value, current {E4_CURRENT:.1%}. Relative errors, Omphys - reference.\n"
    )
    lines.append(
        "| case | reference variant | pole Vm (abs(E) d_m) | pole Vm (jump) | pole Vw | "
        "Vm(theta) RMS (abs(E) d_m) | Vm(theta) RMS (jump) | Vw(theta) RMS | current |"
    )
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for row in summary:
        case, variant = row["case"], row["variant"]
        if case not in results:
            continue
        result = results[case]
        membrane = root / f"e4_{case}_{variant}_membrane.csv"
        wall = root / f"e4_{case}_{variant}_wall.csv"
        if not (membrane.exists() and wall.exists()):
            continue
        tm, tw = read_csv_columns(membrane), read_csv_columns(wall)

        theta = result.theta_deg
        pole_vm = _relative(result.pole_vm, row, "Vm_pole")
        pole_jump = _relative(result.vm_jump[0], row, "dV_membrane_pole")
        pole_vw = _relative(result.pole_vw, row, "Vw_pole")
        rms_vm = _rms(result.vm_field, theta, tm, "Vm=")
        rms_jump = _rms(result.vm_jump, theta, tm, "dV_membrane")
        rms_vw = _rms(result.vw_field, theta, tw, "Vw=")
        current = _relative(result.current, row, "I0_1")
        lines.append(
            f"| {case} | {variant} | {pole_vm:+.2e} {_pass(pole_vm, E4_POLE)} | "
            f"{pole_jump:+.2e} {_pass(pole_jump, E4_POLE)} | "
            f"{pole_vw:+.2e} {_pass(pole_vw, E4_POLE)} | "
            f"{rms_vm:.2e} {_pass(rms_vm, E4_RMS)} | {rms_jump:.2e} {_pass(rms_jump, E4_RMS)} | "
            f"{rms_vw:.2e} | {current:+.2e} {_pass(current, E4_CURRENT)} |"
        )
    lines.append("")


# --------------------------------------------------------------------------- report


def _rates(errors: list[float]) -> str:
    return ", ".join(
        f"{math.log2(a / b):.2f}" if a > 0 and b > 0 else "-" for a, b in pairwise(errors)
    )


def main(argv: list[str]) -> None:
    """Compare the micro runs found in ``results/``; print and write the report."""
    out = None
    if "--out" in argv:
        at = argv.index("--out")
        out = Path(argv[at + 1])
        argv = argv[:at] + argv[at + 2 :]
    if not LOCAL.exists():
        print("parameters.local.yaml not available: skipped")
        return
    import yaml
    from build_models import MICRO_CASES, MICRO_VARIANTS, micro_lengths

    local = yaml.safe_load(LOCAL.read_text(encoding="utf-8"))
    if "micro" not in local:
        print("no micro block in parameters.local.yaml: skipped")
        return
    import pint

    ureg = pint.UnitRegistry()

    def si(text: str) -> float:
        return float(ureg.Quantity(text).to_base_units().magnitude)

    micro, params = local["micro"], local["parameters"]
    radius, d_wall, d_membrane = (si(micro[k]) for k in ("R_cell", "d_wall", "d_membrane"))
    sigmas = (
        si(params["sigma"]),
        si(micro["sigma_wall"]),
        si(micro["sigma_membrane"]),
        si(micro["sigma_cytoplasm"]),
    )
    radii = (radius, radius - d_wall, radius - d_wall - d_membrane)
    h_channel = si(params["H_channel"])
    variants = argv or [v for v in MICRO_VARIANTS if (RESULTS / v).is_dir()]
    lines = ["# Stage 2b: cell-scale electric model without pores (PRIVATE)\n"]

    far = [v for v in variants if MICRO_VARIANTS[v][1] == "far"]
    if far:
        v_applied = si(local["cases"][MICRO_CASES[0]]["V_applied"])
        sphere = LayeredSphere(radii, sigmas, v_applied / h_channel)
        lines.append("## Verification: the cell in a large box against the exact solution\n")
        lines.append(
            "Largest error over theta, as a fraction of the largest exact value "
            "(relative error at the top pole in brackets).\n"
        )
        lines.append(
            "| variant | triangles | Vm jump | Vm = abs(E) d_m | Vw jump | Vw = abs(E) d_w "
            "| pole probes Vm, Vw | current | mean Vm | largest Vm, Vw (region max) |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        history: dict[str, list[float]] = {}
        for variant in far:
            lengths = micro_lengths(local, "far")
            result = read_run(RESULTS / variant, d_membrane, d_wall)
            errors = verification_errors(result, sphere)
            box = lengths["r_micro"] * 1e-6, lengths["micro_distance"] * 1e-6
            current = effective_current(sphere, *box)
            current_error = (result.current - current) / current
            for key in ("vm_jump", "vm_field", "vw_jump", "vw_field"):
                history.setdefault(key, []).append(errors[key])
            lines.append(
                f"| {variant} | {result.triangles} | "
                + " | ".join(
                    f"{errors[k]:.2e} ({errors[k + '_pole']:+.1e})"
                    for k in ("vm_jump", "vm_field", "vw_jump", "vw_field")
                )
                + f" | {errors['vm_pole_probe']:+.1e}, {errors['vw_pole_probe']:+.1e}"
                + f" | {current_error:+.1e} | {result.mean_vm:.6g} V"
                + f" | {errors['vm_max']:+.1e}, {errors['vw_max']:+.1e} |"
            )
        if len(far) > 1:
            lines.append("")
            lines.append(
                "Rates (log2 of the error ratio between levels): "
                + "; ".join(f"{k} {_rates(v)}" for k, v in history.items())
            )
        lines.append("")

    real = [v for v in variants if MICRO_VARIANTS[v][1] == "real"]
    finest: dict[str, MicroResult] = {}
    if real:
        lines.append("## The reference's box, cases " + ", ".join(MICRO_CASES) + "\n")
        lines.append(
            "| variant | case | V_applied | pole Vm (abs(E) d_m) | Vm jump at the pole | "
            "pole Vw | Vw jump | max Vm(theta) | current | mean Vm | balance |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        previous: dict[str, MicroResult] = {}
        for variant in real:
            for i, case in enumerate(MICRO_CASES):
                folder = RESULTS / variant / f"point_{i:03d}"
                if not folder.is_dir():
                    continue
                result = read_run(folder, d_membrane, d_wall)
                lines.append(
                    f"| {variant} | {case} | {local['cases'][case]['V_applied']} | "
                    f"{result.pole_vm:.6g} V | {result.vm_jump[0]:.6g} V | "
                    f"{result.pole_vw:.6g} V | {result.vw_jump[0]:.6g} V | "
                    f"{np.max(result.vm_field):.6g} V | {result.current:.6g} A | "
                    f"{result.mean_vm:.6g} V | {result.current_balance:.1e} |"
                )
                if case in previous:
                    old = previous[case]
                    lines.append(
                        f"|  | change from the coarser mesh | | "
                        f"{(result.pole_vm - old.pole_vm) / result.pole_vm:+.1e} | "
                        f"{(result.vm_jump[0] - old.vm_jump[0]) / result.vm_jump[0]:+.1e} | "
                        f"{(result.pole_vw - old.pole_vw) / result.pole_vw:+.1e} | "
                        f"{(result.vw_jump[0] - old.vw_jump[0]) / result.vw_jump[0]:+.1e} | | "
                        f"{(result.current - old.current) / result.current:+.1e} | | |"
                    )
                previous[case] = result
                finest[case] = result
                v_applied = si(local["cases"][case]["V_applied"])
                sphere = LayeredSphere(radii, sigmas, v_applied / h_channel)
                if out is not None:
                    _write_profile(out / f"{variant}_{case}_profile.csv", result, sphere)
        if finest:
            case, result = next(iter(finest.items()))
            sphere = LayeredSphere(
                radii, sigmas, si(local["cases"][case]["V_applied"]) / h_channel
            )
            exact_vm = sphere.shell_voltages(2, np.array([0.0]))[1][0]
            lines.append("")
            lines.append(
                f"Box effect ({case}, finest mesh): pole Vm differs from the infinite-medium "
                f"solution by {(result.pole_vm - exact_vm) / exact_vm:+.2%}."
            )
        lines.append("")
        e4 = os.environ.get(E4_ROOT)
        if e4 and Path(e4).is_dir():
            compare_e4(finest, Path(e4), lines)
        else:
            lines.append(f"E4: {E4_ROOT} not set or not a folder: skipped\n")

    report = "\n".join(lines) + "\n"
    print(report)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "micro_comparison.md").write_text(report, encoding="utf-8")
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        (out / "micro_comparison.md").write_text(report, encoding="utf-8")


def _write_profile(path: Path, result: MicroResult, sphere: LayeredSphere) -> None:
    """Write Vm(theta) and Vw(theta), both definitions, with the infinite-medium solution."""
    path.parent.mkdir(parents=True, exist_ok=True)
    theta = np.radians(result.theta_deg)
    vm_jump, vm_field = sphere.shell_voltages(2, theta)
    vw_jump, vw_field = sphere.shell_voltages(1, theta)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "theta [deg]",
                "Vm_field [V]",
                "Vm_jump [V]",
                "Vw_field [V]",
                "Vw_jump [V]",
                "Vm_field_infinite [V]",
                "Vm_jump_infinite [V]",
                "Vw_field_infinite [V]",
                "Vw_jump_infinite [V]",
            ]
        )
        for row in zip(
            result.theta_deg,
            result.vm_field,
            result.vm_jump,
            result.vw_field,
            result.vw_jump,
            vm_field,
            vm_jump,
            vw_field,
            vw_jump,
            strict=True,
        ):
            writer.writerow([repr(float(v)) for v in row])


if __name__ == "__main__":
    main(sys.argv[1:])
