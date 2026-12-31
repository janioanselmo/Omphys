"""Print the validation matrix of ``docs/explanation/validation-plan-2-0.md`` as Markdown.

    uv run python scripts/coverage_matrix.py           # the tables
    uv run python scripts/coverage_matrix.py --list heat_transfer 1d    # the tests of a cell

It reads the source of the integration tests; it runs none and needs no engine. A test is the
text of its function with the helpers, constants, fixtures and example files that it names. What
that text says decides the cells, and its docstring the kind of proof, so a count is of tests that
*mention* a combination: a zero is a strong sign that nothing tests it, a number is not a
proof that something does. Read the tests of a cell (``--list``) before relying on it.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path

ROOT = Path(__file__).parents[1]

SPACES = {
    "1D": r"\b1d\b|\binterval\b|create_unit_interval",
    "2D": r"\b2d\b(?!_)|create_unit_square",
    "Axisymmetric": r"2d_axisymmetric|\baxisymmetric\b",
    "3D": r"\b3d\b|create_unit_cube",
}
STUDIES = {
    "Stationary": r"\bstationary\b",
    "Transient, fixed step": r"\btransient\b",
    "Transient, adaptive step": r"adaptive\W+(tolerance|initial_step|min_step)|ADAPTIVE\b",
    "Modes": r"\beigen(value|frequency)\b",
    "Buckling": r"\bbuckling\b",
    "Adaptive mesh": r"target_energy_error|target_reached",
}
SOLVERS = {
    "Iterative": r"\biterative\b",
    "Field split": r"\bfieldsplit\b",
    "Segregated": r"\bsegregated\b",
    "Monolithic": r"\bmonolithic\b",
}
PHYSICS = {
    "heat_transfer": r"\bheat_transfer\b",
    "electric_currents": r"\belectric_currents\b",
    "electrostatics": r"\belectrostatics\b",
    "solid_mechanics": r"\bsolid_mechanics\b",
    "solid_mechanics_plane_stress": r"\bsolid_mechanics_plane_stress\b",
    "species_transport": r"\bspecies_transport\b",
    "laminar_flow": r"\blaminar_flow\b",
    "bioheat": r"\bbioheat\b",
    "pde": r"type\W+pde\b",
    "electromagnetic_waves": r"\belectromagnetic_waves\b",
    "cavity_modes": r"\bcavity_modes\b",
    "joule_heating": r"\bjoule_heating\b",
    "thermal_expansion": r"\bthermal_expansion\b",
    "electromagnetic_heating": r"\belectromagnetic_heating\b",
    "reactions": r"type\W+reactions\b",
    "flow + heat": r"(?s)\A(?=.*\blaminar_flow\b)(?=.*\b(heat_transfer|bioheat)\b)",
    "flow + species": r"(?s)\A(?=.*\blaminar_flow\b)(?=.*\bspecies_transport\b)",
}
# From the strongest: a test is counted once, in the first that its words match.
PROOFS = {
    "M": r"manufactured|\bmms\b",
    "R": r"open_reference|ngsolve|scikit-fem|cantera|festim|ghia|featflow|de vahl|published"
    r"|_reference\b",
    "A": r"analytic|closed[- ](form|solution)|\bexact|by hand|fourier|\blam[eé]\b|euler.bernoulli"
    r"|one-dimensional|series solution|theory",
}

# Test files that take their models from benchmarks/verification/adaptive_mesh, and what those are.
_ONE = "heat_transfer 2d stationary transient target_energy_error"
_SEVERAL = f"{_ONE} electric_currents joule_heating solid_mechanics thermal_expansion"
HELPED = {
    "test_adaptive_physics": f"{_ONE} bioheat electric_currents electrostatics species_transport "
    "type: pde",
    "test_adaptive_several_physics": _SEVERAL,
    "test_adaptive_steps": _SEVERAL,
    "test_adaptive_transient_coupled": _SEVERAL,
    "test_bioheat_adaptive_damage": "bioheat 2d transient target_energy_error",
    "test_heat_adaptive_curved": _ONE,
    "test_heat_adaptive_mesh": _ONE,
    "test_heat_adaptive_optimize": _ONE,
    "test_heat_adaptive_transient": _ONE,
    "test_solid_adaptive_mesh": "solid_mechanics 2d 3d stationary target_energy_error",
}


@dataclass(frozen=True, slots=True)
class Case:
    """A test function: where it is, what it runs and what it says that it proves."""

    where: str
    text: str
    proof: str


def _parts(node: ast.AST) -> Iterator[ast.AST]:
    """Walk ``node`` without the docstrings, which speak of other cases."""
    for child in ast.walk(node):
        if isinstance(child, ast.Expr) and isinstance(child.value, ast.Constant):
            child.value = ast.Constant(value="")
    yield from ast.walk(node)


@cache
def _examples() -> dict[str, str]:
    folder = ROOT / "examples"
    return {p.parent.name: p.read_text(encoding="utf-8") for p in folder.rglob("model.yaml")}


def _names(tree: ast.Module) -> dict[str, list[ast.stmt]]:
    """Return the statements of a module that define or change each of its names."""
    named: dict[str, list[ast.stmt]] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.ClassDef):
            named[node.name] = [node]
        elif isinstance(node, ast.Assign | ast.AnnAssign | ast.AugAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for name in (n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)):
                named.setdefault(name, []).append(node)
    return named


@cache
def _shared(path: Path) -> dict[str, list[ast.stmt]]:
    """Return the names of a ``conftest.py``."""
    return _names(ast.parse(path.read_text(encoding="utf-8"))) if path.is_file() else {}


def _tests(path: Path) -> Iterator[Case]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    page = ast.get_docstring(tree) or ""
    said = {
        n.name: ast.get_docstring(n) or "" for n in tree.body if isinstance(n, ast.FunctionDef)
    }
    named = _shared(path.parent / "conftest.py") | _names(tree)
    everything = "integration" in ast.unparse(ast.Module(named.get("pytestmark", []), []))
    for name in [n for n in said if n.startswith("test_")]:
        own = ast.unparse(named[name][0])
        if not everything and "mark.integration" not in own:
            continue
        seen, queue, texts = {name}, [name], []
        while queue:
            for stmt in named[queue.pop()]:
                nodes = list(_parts(stmt))
                texts.append(ast.unparse(stmt))
                used = {n.id for n in nodes if isinstance(n, ast.Name)}
                used |= {n.arg for n in nodes if isinstance(n, ast.arg)}
                fresh = (used & named.keys()) - seen
                seen |= fresh
                queue.extend(fresh)
        text = "\n".join([HELPED.get(path.stem, ""), *texts])
        if "examples" in text or "EXAMPLE" in text:
            text += "".join(m for n, m in _examples().items() if re.search(rf"\b{n}\b", text))
        words = f"{path.stem} {name} {said[name]}"
        proof = _proof(words) or _proof(page).lower()
        yield Case(f"{path.relative_to(ROOT).as_posix()}::{name}", text, proof)


def _proof(words: str) -> str:
    return next((k for k, p in PROOFS.items() if re.search(p, words, re.IGNORECASE)), "")


def cases() -> list[Case]:
    """Return every integration test of the core and of the modules."""
    files = sorted(ROOT.glob("core/tests/integration/test_*.py"))
    files += sorted(ROOT.glob("modules/*/tests/integration/test_*.py"))
    return [case for path in files for case in _tests(path)]


def _cell(found: list[Case]) -> str:
    """Count the tests and give the kinds of proof (lower case: said only by the file)."""
    if not found:
        return "**0**"
    kinds = [k for k in "MRA" if any(c.proof == k for c in found)]
    kinds += [k for k in "mra" if k.upper() not in kinds and any(c.proof == k for c in found)]
    return f"{len(found)} {''.join(kinds) or '-'}"


def table(columns: dict[str, str], found: list[Case]) -> str:
    """Return a row for each physics or coupling and a column for each pattern."""
    lines = [
        "| | " + " | ".join(columns) + " |",
        "| --- |" + " ---: |" * len(columns),
    ]
    for physics, pattern in PHYSICS.items():
        rows = [c for c in found if re.search(pattern, c.text)]
        cells = [_cell([c for c in rows if re.search(p, c.text)]) for p in columns.values()]
        lines.append(f"| `{physics}` | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(arguments: list[str] | None = None) -> int:
    """Print the tables, or the tests of a cell."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--list", nargs="+", metavar="WORD", help="physics, then any columns")
    chosen = parser.parse_args(arguments).list
    found = cases()
    if chosen:
        every = {k.lower(): p for d in (SPACES, STUDIES, SOLVERS) for k, p in d.items()}
        patterns = [PHYSICS[chosen[0]], *(every[c.lower()] for c in chosen[1:])]
        for case in found:
            if all(re.search(p, case.text) for p in patterns):
                sys.stdout.write(f"{case.proof or '-'} {case.where}\n")
        return 0
    for title, columns in (("Space", SPACES), ("Study", STUDIES), ("Solver", SOLVERS)):
        sys.stdout.write(f"### {title}\n\n{table(columns, found)}\n\n")
    sys.stdout.write(f"{len(found)} test functions.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
