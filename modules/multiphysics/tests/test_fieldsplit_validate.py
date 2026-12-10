"""``solver: {linear_solver: fieldsplit}`` through ``omphys validate`` (ADR 0018, 2026-12-09).

The field split preconditions the block system of a monolithic coupled group:
accepted there and noted in the solve order; refused, at the line that sets
it, for a segregated step, a step without a coupled group, a block that names
no coupled physics, or a wrong type or block solver.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate

MODEL = """\
schema_version: 1
name: wire
geometry:
  space: 1d
  regions: [wire]
  boundaries: [terminal, ground_end]
  source: {{primitive: interval, size: [10 cm], sides: {{terminal: xmin, ground_end: xmax}}}}
materials:
  m:
    regions: [wire]
    properties:
      thermal_conductivity: 50 W/(m*K)
      electrical_conductivity: {sigma}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 1 V}}
      - {{type: ground, boundaries: ground_end}}
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [terminal, ground_end], temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    coupling_strategy: {strategy}
    steps:
      - type: stationary
        solver: {solver}
"""

SIGMA_T = "{table: {temperature: [300 K, 400 K], value: [1e6 S/m, 6e5 S/m]}}"


def _validate(
    tmp_path: Path, solver: str, strategy: str = "monolithic", sigma: str = SIGMA_T
) -> tuple[bool, list[str], str]:
    path = tmp_path / "model.yaml"
    text = MODEL.format(sigma=sigma, strategy=strategy, solver=solver)
    path.write_text(text, encoding="utf-8")
    report = validate(path)
    return report.ok, [str(p) for p in report.problems], "\n".join(n.message for n in report.notes)


@pytest.mark.parametrize(
    ("solver", "kind"),
    [
        ("{linear_solver: fieldsplit}", "multiplicative"),
        ("{linear_solver: fieldsplit, fieldsplit: {type: additive}}", "additive"),
        ("{linear_solver: fieldsplit, fieldsplit: {type: schur, blocks: {heat: lu}}}", "schur"),
    ],
)
def test_fieldsplit_is_accepted_for_a_monolithic_group(
    tmp_path: Path, solver: str, kind: str
) -> None:
    ok, problems, notes = _validate(tmp_path, solver)
    assert ok, problems
    assert "monolithic (one Newton's method over the group, with the step's solver " in notes
    assert f"settings, {kind} field-split preconditioner)" in notes, notes


@pytest.mark.parametrize(
    ("solver", "strategy", "sigma", "messages"),
    [
        (
            "{linear_solver: fieldsplit}",
            "segregated",
            SIGMA_T,
            [
                "studies.main.steps[0].solver.linear_solver: study main, step 1: linear_solver "
                "fieldsplit preconditions the block system of the monolithic strategy, and the "
                "step is solved segregated; set coupling_strategy: monolithic, or use "
                "linear_solver: iterative"
            ],
        ),
        (
            "{linear_solver: fieldsplit}",
            "monolithic",
            "1e6 S/m",  # constant sigma: a one-way chain, nothing to split
            ["no physics of the step are coupled; use linear_solver: iterative"],
        ),
        (
            "{linear_solver: fieldsplit, fieldsplit: {blocks: {solid: gamg}}}",
            "monolithic",
            SIGMA_T,
            [
                "studies.main.steps[0].solver.fieldsplit.blocks.solid: study main, step 1: "
                "fieldsplit block solid is not a physics of a coupled group of the step; "
                "coupled: electric, heat"
            ],
        ),
        (
            "{linear_solver: iterative, fieldsplit: {type: additive}}",
            "monolithic",
            SIGMA_T,
            ["fieldsplit settings are read only with linear_solver: fieldsplit, not iterative"],
        ),
        (
            "{linear_solver: fieldsplit, fieldsplit: {type: jacobi}}",
            "monolithic",
            SIGMA_T,
            ["fieldsplit.type", "'additive', 'multiplicative' or 'schur'"],
        ),
        (
            "{linear_solver: fieldsplit, fieldsplit: {blocks: {heat: ilu}}}",
            "monolithic",
            SIGMA_T,
            ["fieldsplit.blocks.heat", "'amg', 'hypre', 'gamg' or 'lu'"],
        ),
        (
            "{linear_solver: fieldsplit, fieldsplit: {type: schur, ksp: gmres}}",
            "monolithic",
            SIGMA_T,
            ["fieldsplit.ksp"],
        ),
    ],
)
def test_fieldsplit_problems_are_located(
    tmp_path: Path, solver: str, strategy: str, sigma: str, messages: list[str]
) -> None:
    ok, problems, _ = _validate(tmp_path, solver, strategy, sigma)
    assert not ok
    text = "\n".join(problems)
    for message in messages:
        assert message in text, text
