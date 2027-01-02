"""The messages that a run may show, read from the code (ADR 0073).

    uv run python scripts/run_messages.py              # how many of each package are translated
    uv run python scripts/run_messages.py --missing    # and those that are not, with their place
    uv run python scripts/run_messages.py --language es

A run tells the user its errors (``SimulationError`` and those that become one), its notes, its
warnings and the warnings of Python that become notes. Each one is put together in the code from
texts, values and other messages. This reads how, without running it: it follows the variables,
the conditions and the functions that lead to the text, and puts an example where a value goes.
The example is then given to the translator of the interface, so a missing sentence, a place of
the wrong kind and a changed text are all found.
"""

from __future__ import annotations

import argparse
import ast
import itertools
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from string import Formatter
from typing import TypeGuard

ROOT = Path(__file__).resolve().parents[1]
ERRORS = frozenset(
    {
        "SimulationError",
        "NewtonFailedError",
        "MissingFileError",
        "MeshFileError",
        "ContourError",
        "FreeCadError",
        "OpenEnclosureError",
    }
)
"""The errors of a run, and those that one of them passes on."""
KNOWN = "Field required"
"""A message with a translation, where another message goes."""
MOST = 48
DEEPEST = 6
MANY = 3
"""Methods of one name in several classes; with more, which one is called is not known."""
FEWEST = 4
"""Words of a text that is certainly a sentence."""
NOT_SAID = (
    "energy, integrated over time",
    "a block row without any form",
    " rows of values for ",
    " labels, or a row without ",
    "integrate needs the unknown function",
    "a constrained generalized-alpha Newton step needs",
    "a backward Euler stepper cannot take",
    "nodes of no cell",
    "fields that number no cells",
    "STL geometry is faceted",
    "a reflection cannot be placed",
    "Where the temperature is outside the tables",
    "net radiation sums to",
    "a bounding-volume hierarchy needs",
    "coords must have shape",
    "the patch size must be positive",
    "only a 2D (r, z) mesh can be revolved",
    "sectors must be at least 3",
    "vertices must have shape",
    "patches must give one patch index",
    "vertex coordinates must be finite",
    "a facet refers to a vertex that does not exist",
    "patch indices must be 0",
    "facets must have shape",
    "midpoints must give one node",
    "middle node coordinates must be finite",
    "rays must be at least 1",
    "max_subdivision must be between",
    "method must be one of ",
    "a function on a mesh that is not related",
    "heat of the wave given to the temperature",
    "heat of the walls given to the temperature",
    "the eigensolver was not freed either",  # a note in the traceback only
)
"""Texts of the engine that no user reads in a run: mistakes of a module, and what the manifest
says of a quantity."""
_ENGINE = re.compile(r"/infrastructure/(fenicsx|gmsh|freecad|io/meshes|radiation)/")
_WORD = re.compile(r"\b[a-z]{2,}\b")
_PIECES = re.compile(r"; |\. (?=[A-Z])|: |\{[^{}]*\}")
_NUMBER_SPEC = re.compile(r"[.,\d]*[gefdG%]$|,$")
_MESSAGE = re.compile(
    r"^(str\()?(\w+\.)*(error|exc|refusal|refused|reason|problem|failure|why|message|said|warning"
    r"|finding|hint|advice)(\.message|\.reason)?\)?$"
)
_SAID = re.compile("note|refusal|failure|advice|excess|warning|reason")
"""Attributes that hold a text for the user."""
_EMPTY = re.compile(r"\S  |\w :| $")
"""What a message that lacks a part looks like; a part may be empty until it is given."""
_COUNT = re.compile(r"^(len|sum|round|int|max|min|abs)\(|(^|\.)(count|cells|index|number|line)$")
_UNIT = re.compile(r"(^|\.|_)units?$|^unit_text\(")

EXAMPLES = {
    "level_support.py: names[0]": "region a",
    "level_support.py: ', '.join(names[:-1])": (
        "region a, the piece of region b at x = 1 m, y = 2 m"
    ),
    "level_support.py: names[-1]": "region c",
    "coupled.py: '. '.join([said, *(text for text in found if text)])": KNOWN,
    "backend.py: '. '.join([said, *(text for text in found if text)])": KNOWN,
    "adaptive.py: ', '.join(names)": "physics a, step 3 of study b",
    "backend.py: need.via": "coupling c",
    "backend.py: self.note": KNOWN,
    "run_model.py: lowest": "-1.5 W/(m*K)",
    "run_model.py: bound": "0 W/(m*K)",
    "run_model.py: ', '.join((f'{name} = {value:.4g} m' for name, value in warning.point))": (
        "x = 1 m, y = 2 m"
    ),
    "backend.py: VTX_SKIPPED": KNOWN,
    "backend.py: check()": KNOWN,
    "direct.py: method": "conjugate gradients",
    "electrostatics.py: potential": "1.5",
    "electrostatics.py: charge": "1.5",
    "formulation.py: consequence": KNOWN,
    "formulation.py: note": KNOWN,
    "locations.py: ''.join((f'.{p}' for p in first['loc']))": ".shapes.box",
    "locations.py: first['msg']": KNOWN,
    "mesher.py: error": "gmsh",
    "preview.py: error": "gmsh",
    "correction.py: self.name": "surface-to-surface radiation in enclosure a",
    "enclosure.py: self.name": "surface-to-surface radiation in enclosure a",
    "csg.py: spec.inner_radius": "1 cm",
    "eigen.py: self.note": KNOWN,
    "eigen_quadratic.py: self.note": KNOWN,
    "eigen_quadratic.py: VTX_SKIPPED": KNOWN,
    "eigen.py: VTX_SKIPPED": KNOWN,
    "eigen.py: text": KNOWN,
    "free_level.py: forms.level.note(level.regions())": KNOWN,
    "eigen_quadratic.py: text": KNOWN,
    "nastran.py: kind.name": "triangle",
    "transforms.py: spec.angle": "90 deg",
    "xdmf_grid.py: kind.name": "triangle",
    "xdmf_grid.py: what": "geometry",
    "document.py: label": "Cut face",
    "document.py: self.objects[other].label": "Cut face",
    "document.py: container.label": "Cut face",
    "document.py: group.label": "Cut face",
    "document.py: other.label": "Cut face",
    "document.py: item.label": "Cut face",
    "freecad.py: shape.label": "Cut face",
    "freecad.py: label": "Cut face",
    "formulation.py: '; '.join(sorted([self._names(part) for part in zero]))": "a, b; c",
    "run_model.py: span": "1 to 2 K",
    "solved_field.py: text": KNOWN,
    "stl.py: solid.name": "part 1",
    "stl.py: names[outer.solid]": "part 1",
    "stl.py: names[inner.solid]": "part 2",
    "stl.py: crossing[0]": "part 1",
    "stl.py: geometry.names[s]": "part 1",
    "csg.py: value": "2 kg",
    "profiles.py: value": "2 kg",
    "outlines.py: value": "2 kg",
    "coupled.py: check()": KNOWN,
    "derived.py: self.note": KNOWN,
    "derived.py: VTX_SKIPPED": KNOWN,
    "meshfile.py: ', '.join(ranges)": "x = 0 m to 1 m, y = 0 m to 2 m",
    "meshfile.py: found.unusable[group]": "a surface that is not made of element faces",
    "meshfile.py: simplex.lower()": "triangle",
    "participant.py: found.limit": "minimum voltage",
    "recompute.py: ''.join((f'\\n  {line}' for line in lines[-_TAIL_LINES:]))": "\n  a line of it",
    "nonlocal_terms.py: ', '.join((term.name for term in terms))": (
        "surface-to-surface radiation in enclosure a"
    ),
    "transient.py: ', '.join(lagged)": "surface-to-surface radiation in enclosure a",
}
"""Examples of values whose code does not say what they are, by the file and the code."""

Function = ast.FunctionDef | ast.AsyncFunctionDef
Text = tuple["str | Hole", ...]


@dataclass(frozen=True, slots=True)
class Hole:
    """A value inside a message: the code that gives it and an example of it."""

    source: str
    example: str


@dataclass(frozen=True, slots=True)
class Message:
    """A message of a run and where the code says it."""

    file: str
    line: int
    text: Text

    @property
    def example(self) -> str:
        """The message with an example in the place of each value.

        One that starts in the middle goes on from the key of the model that has the problem.
        """
        file = self.file.rpartition("/")[2]
        said = ""
        for part in self.text:
            if isinstance(part, str):
                said += part
            elif re.search(r"(MUMPS|PETSc)[^)]*(error|reason) $", said):
                said += "-9"
            else:
                said += EXAMPLES.get(f"{file}: {part.source}", part.example)
        return f"name{said}" if said[:1] in (":", ".", " ") else said

    @property
    def shape(self) -> str:
        """The message with the code of each value."""
        return "".join(p if isinstance(p, str) else f"<{p.source}>" for p in self.text)


@dataclass(frozen=True)
class _Scope:
    """Where a piece of code stands: its file, its function and the class of it."""

    module: _Module
    function: Function | None = None
    owner: str = ""

    @cached_property
    def assigned(self) -> dict[str, list[ast.expr]]:
        """What each name is given in the function; ``+=`` counts as the sum."""
        return _assigned(ast.walk(self.function)) if self.function is not None else {}

    @cached_property
    def parameters(self) -> list[str]:
        if self.function is None:
            return []
        given = self.function.args
        return [a.arg for a in (*given.posonlyargs, *given.args, *given.kwonlyargs)]


@dataclass
class _Module:
    path: Path
    tree: ast.Module
    scopes: dict[int, _Scope] = field(default_factory=dict)

    @cached_property
    def assigned(self) -> dict[str, list[ast.expr]]:
        return _assigned(self.tree.body)


def _assigned(nodes: Iterable[ast.AST]) -> dict[str, list[ast.expr]]:
    found: dict[str, list[ast.expr]] = defaultdict(list)
    added: list[tuple[str, ast.expr]] = []
    for node in nodes:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found[target.id].append(node.value)
                elif isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                    for name, value in _looped(target, ast.Tuple([node.value])):
                        found[name].append(value)
        elif isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value is not None:
            if isinstance(node.target, ast.Name):
                found[node.target.id].append(node.value)
        elif isinstance(node, ast.For | ast.comprehension):
            for name, value in _looped(node.target, node.iter):
                found[name].append(value)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            added.append((node.target.id, node.value))
    for name, value in added:
        found[name] += [ast.BinOp(old, ast.Add(), value) for old in found[name]]
    return found


def _looped(target: ast.expr, values: ast.expr) -> Iterator[tuple[str, ast.expr]]:
    """Yield what the names of a loop over values written there are given."""
    if not isinstance(values, ast.Tuple | ast.List):
        return
    for value in values.elts:
        if isinstance(target, ast.Name):
            yield target.id, value
        elif isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple):
            for name, part in zip(target.elts, value.elts, strict=False):
                yield from _looped(name, ast.Tuple([part]))


def _name(node: ast.AST) -> str:
    return str(getattr(node, "attr", getattr(node, "id", "")))


class Code:
    """The code of some folders, and the texts that its expressions give."""

    def __init__(self, folders: Iterable[Path]) -> None:
        self.modules: list[_Module] = []
        self._functions: dict[str, list[_Scope]] = defaultdict(list)
        self._calls: dict[str, list[tuple[ast.Call, _Scope]]] = defaultdict(list)
        self._attributes: dict[str, list[tuple[ast.expr, _Scope]]] = defaultdict(list)
        self._fields: dict[tuple[Path, str], list[tuple[str, int]]] = defaultdict(list)
        self._sizes: Counter[tuple[Path, str]] = Counter()
        self._just: dict[int, ast.expr] = {}
        for folder in folders:
            for file in sorted(folder.rglob("*.py")):
                module = _Module(file, ast.parse(file.read_text(encoding="utf-8")))
                self.modules.append(module)
                self._enter(module.tree, _Scope(module))

    def _enter(self, node: ast.AST, scope: _Scope) -> None:
        lines = getattr(node, "body", None)
        for before, after in itertools.pairwise(lines if isinstance(lines, list) else []):
            self._see(before, after)
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, Function):
                inner = _Scope(scope.module, child, scope.owner)
                self._functions[child.name].append(inner)
                self._keep(child, inner)
            elif isinstance(child, ast.ClassDef):
                inner = _Scope(scope.module, scope.function, child.name)
            elif isinstance(child, ast.Call):
                self._calls[_name(child.func)].append((child, scope))
                for given in child.keywords:
                    self._attributes[given.arg or ""].append((given.value, scope))
            elif isinstance(child, ast.Assign):
                for target in child.targets:
                    if isinstance(target, ast.Attribute):
                        self._attributes[target.attr].append((child.value, scope))
            elif isinstance(child, ast.AnnAssign) and scope.owner and scope.function is None:
                field = (scope.module.path, _name(child.target))
                self._fields[field].append((scope.owner, self._sizes[field[0], scope.owner]))
                self._sizes[field[0], scope.owner] += 1
                if child.value is not None:
                    self._attributes[_name(child.target)].append((child.value, scope))
            scope.module.scopes[id(child)] = inner
            self._enter(child, inner)

    def _see(self, before: ast.stmt, after: ast.stmt) -> None:
        """Remember what a name was given in the line before the one that raises it."""
        if not isinstance(before, ast.Assign) or not isinstance(after, ast.Raise):
            return
        names = {t.id for t in before.targets if isinstance(t, ast.Name)}
        for node in ast.walk(after):
            if isinstance(node, ast.Name) and node.id in names:
                self._just[id(node)] = before.value

    def _keep(self, node: ast.AST, scope: _Scope) -> None:
        """Remember what a property gives, as that of an attribute."""
        if isinstance(node, Function) and any(_name(d) == "property" for d in node.decorator_list):
            self._attributes[node.name] += [(value, scope) for value in _returned(node)]

    # ------------------------------------------------------------------ what is said
    def messages(self) -> Iterator[Message]:
        """Yield the messages of a run, each once."""
        seen: set[str] = set()
        for expression, scope in self._sinks():
            for text in self.texts(expression, scope):
                message = Message(
                    scope.module.path.relative_to(ROOT).as_posix(), expression.lineno, text
                )
                if not any(isinstance(p, str) and re.search("[a-z]{2}", p) for p in text):
                    continue
                # Two spaces: a text that is empty at first and has something when it is said.
                if message.example not in seen and not _EMPTY.search(message.example):
                    seen.add(message.example)
                    yield message

    def _sinks(self) -> Iterator[tuple[ast.expr, _Scope]]:
        for name in ERRORS:
            for call, scope in self._calls[name]:
                if call.args:
                    yield call.args[0], scope
        for call, scope in self._calls["warn"]:
            if call.args and _name(getattr(call.func, "value", call)) == "warnings":
                yield call.args[0], scope
        for call, scope in self._calls["emit"]:
            yield from ((said, scope) for said in _of_event(call))
        for call, scope in self._calls["append"]:
            if isinstance(call.func, ast.Attribute) and _is_notes(call.func.value):
                yield call.args[0], scope
        for call, scope in self._calls["extend"]:
            if isinstance(call.func, ast.Attribute) and _is_notes(call.func.value):
                yield from self._listed(call.args[0], scope)
        for module in self.modules:
            for node in ast.walk(module.tree):
                scope = module.scopes.get(id(node), _Scope(module))
                if isinstance(node, ast.Assign) and any(map(_is_notes, node.targets)):
                    yield from self._listed(node.value, scope)
                elif isinstance(node, Function) and _is_rule(node):  # of a result (ADR 0086)
                    yield from ((y.value, scope) for y in ast.walk(node) if _yields(y))
                    for value in _returned(node):
                        yield from self._listed(value, scope)

    def _listed(
        self, node: ast.expr, scope: _Scope, seen: frozenset[int] = frozenset()
    ) -> Iterator[tuple[ast.expr, _Scope]]:
        """Yield the texts of a list: written there, added to it or given by a function."""
        if id(node) in seen:
            return
        seen |= {id(node)}
        if isinstance(node, ast.List | ast.Tuple):
            for part in node.elts:
                if isinstance(part, ast.Starred):
                    yield from self._listed(part.value, scope, seen)
                else:
                    yield part, scope
        elif isinstance(node, ast.ListComp | ast.GeneratorExp):
            if isinstance(node.elt, ast.Name):
                yield from self._listed(node.generators[-1].iter, scope, seen)
            else:
                yield node.elt, scope
        elif isinstance(node, ast.IfExp):
            for part in (node.body, node.orelse):
                yield from self._listed(part, scope, seen)
        elif isinstance(node, ast.BinOp):
            for part in (node.left, node.right):
                yield from self._listed(part, scope, seen)
        elif isinstance(node, ast.Name) and scope.function is not None:
            for value in scope.assigned.get(node.id, ()):
                yield from self._listed(value, scope, seen)
            for call in ast.walk(scope.function):
                if isinstance(call, ast.Call) and _name(call.func) in ("append", "extend"):
                    if _name(getattr(call.func, "value", call)) != node.id or not call.args:
                        continue
                    if _name(call.func) == "append":
                        yield call.args[0], scope
                    else:
                        yield from self._listed(call.args[0], scope, seen)
        elif isinstance(node, ast.Call):
            for called in self._functions[_name(node.func)]:
                if called.function is not None and "str" in ast.unparse(
                    called.function.returns or ast.Name("Any")
                ):
                    for value in _returned(called.function):
                        yield from self._listed(value, called, seen)
                    for each in ast.walk(called.function):
                        if _yields(each):
                            yield each.value, called

    # ------------------------------------------------------------------ what a text is
    def texts(
        self,
        node: ast.expr,
        scope: _Scope,
        given: dict[str, list[Text]] | None = None,
        depth: int = 0,
    ) -> list[Text]:
        """Return the texts that an expression may give (none for ``None`` and an empty one)."""
        given = given or {}
        again: Callable[[ast.expr], list[Text]] = lambda part: self.texts(  # noqa: E731
            part, scope, given, depth + 1
        )
        if isinstance(node, ast.Constant):
            number = isinstance(node.value, int | float) and not isinstance(node.value, bool)
            return [(str(node.value),)] if number or isinstance(node.value, str) else []
        if isinstance(node, ast.JoinedStr):
            return _joined([self._place(part, again) for part in node.values])
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return _joined([again(node.left), again(node.right)])
        if isinstance(node, ast.IfExp):
            return _each([*again(node.body), *again(node.orelse)])
        if isinstance(node, ast.BoolOp):
            values = node.values if isinstance(node.op, ast.Or) else node.values[-1:]
            return _each([text for value in values for text in again(value)])
        if depth > DEEPEST:
            return [_hole(node)]
        if isinstance(node, ast.NamedExpr):
            return again(node.value)
        if isinstance(node, ast.Name):
            return self._named(node, scope, given, depth)
        if isinstance(node, ast.Call):
            return self._called(node, scope, given, depth)
        if isinstance(node, ast.Attribute) and _SAID.search(node.attr):
            kept = self._attributes[node.attr]
            here = self._of_field(node.attr, scope) or [
                (value, where) for value, where in kept if where.module is scope.module
            ]
            texts = [
                text
                for value, where in here or kept
                for text in self.texts(value, where, None, depth + 2)
            ]
            return [t for t in _each(texts) if any(isinstance(p, str) for p in t)] or [_hole(node)]
        if isinstance(node, ast.Subscript):
            return self._of_table(node.value, scope) or [_hole(node)]
        return [_hole(node)]

    def _of_field(self, name: str, scope: _Scope) -> list[tuple[ast.expr, _Scope]]:
        """Return what is given for a field of a class of this file where it is made."""
        return [
            (given.value, where)
            for owner, _ in self._fields[scope.module.path, name]
            for call, where in self._calls[owner]
            for given in call.keywords
            if given.arg == name
        ] + [
            (call.args[at], where)
            for owner, at in self._fields[scope.module.path, name]
            for call, where in self._calls[owner]
            if at < len(call.args)
        ]

    def _of_table(self, table: ast.expr, scope: _Scope) -> list[Text]:
        """Return the words of a table such as ``{2: "face", 1: "edge"}``."""
        if isinstance(table, ast.Name):
            name = table.id
            found = scope.assigned.get(name) or scope.module.assigned.get(name, [])
            if not found and name.isupper():
                found = [v for m in self.modules for v in m.assigned.get(name, ())][:1]
            table = found[0] if found else table
        if not isinstance(table, ast.Dict):
            return []
        words = [v.value for v in table.values if isinstance(v, ast.Constant)]
        return _each([(word,) for word in words if isinstance(word, str) and word])

    def _place(self, part: ast.expr, again: Callable[[ast.expr], list[Text]]) -> list[Text]:
        if not isinstance(part, ast.FormattedValue):
            return again(part)
        if part.format_spec is not None or part.conversion == ord("r"):
            number = again(part.value) if isinstance(part.value, ast.Name) else []
            if len(number) == 1 and re.fullmatch(r"\d+(\.\d+)?", _written(number[0])):
                return [(f"{float(_written(number[0])):g}",)]
            return [_hole(part)]
        return again(part.value) or [()]

    def _named(
        self, node: ast.Name, scope: _Scope, given: dict[str, list[Text]], depth: int
    ) -> list[Text]:
        if node.id in given:
            return given[node.id]
        if id(node) in self._just and node.id not in map(_name, ast.walk(self._just[id(node)])):
            values = [self._just[id(node)]]
        elif node.id in scope.assigned:
            values = scope.assigned[node.id]
        elif node.id in scope.parameters:
            return self._from_callers(node, scope, depth)
        elif node.id in scope.module.assigned:
            values = scope.module.assigned[node.id]
        elif node.id.isupper():
            values = [v for m in self.modules for v in m.assigned.get(node.id, ())][:1]
        else:
            values = []
        texts = [
            text
            for value in values
            if not any(isinstance(n, ast.Name) and n.id == node.id for n in ast.walk(value))
            or isinstance(value, ast.BinOp)
            for text in self.texts(value, scope, given, depth + 1)
        ]
        return _each(texts) or ([] if values else [_hole(node)])

    def _from_callers(self, node: ast.Name, scope: _Scope, depth: int) -> list[Text]:
        """Return what those who call a function give for one of its parameters."""
        assert scope.function is not None
        name = scope.function.name
        at = scope.parameters.index(node.id) - (scope.parameters[0] in ("self", "cls"))
        annotated = {
            a.arg: a.annotation for a in ast.walk(scope.function) if isinstance(a, ast.arg)
        }
        if _name(annotated[node.id] or node) == "int":
            return [(Hole(node.id, "3"),)]
        if "str" not in ast.unparse(annotated[node.id] or ast.Name("Any")) or depth > DEEPEST - 2:
            return [_hole(node)]
        found: list[Text] = []
        shared = len(self._functions[name]) > 1
        for call, where in self._calls[name if name != "__init__" else scope.owner]:
            if (shared or name.startswith("_")) and where.module is not scope.module:
                continue  # it may be another function of the same name
            passed = {k.arg: k.value for k in call.keywords}
            value = passed.get(node.id, call.args[at] if 0 <= at < len(call.args) else None)
            if value is not None:
                found += self.texts(value, where, None, depth + 2)
        said = [text for text in _each(found) if any(isinstance(p, str) for p in text)]
        return said or [_hole(node)]

    def _called(
        self, node: ast.Call, scope: _Scope, given: dict[str, list[Text]], depth: int
    ) -> list[Text]:
        name = _name(node.func)
        inside = node.func.value if isinstance(node.func, ast.Attribute) else None
        if name == "str" and node.args:
            return self.texts(node.args[0], scope, given, depth + 1)
        if name in ("removeprefix", "removesuffix", "strip", "lstrip", "rstrip") and inside:
            return self.texts(inside, scope, given, depth + 1)
        if name == "format" and inside is not None:
            return self._formatted(inside, node, scope, given, depth)
        if name == "get" and inside is not None and (words := self._of_table(inside, scope)):
            return words
        if name == "join" and isinstance(inside, ast.Constant):
            each = node.args[0]
            if isinstance(each, ast.GeneratorExp | ast.ListComp):
                said = self.texts(each.elt, scope, given, depth + 1)
                if any(re.search(r"[a-z]{3}", p) for t in said for p in t if isinstance(p, str)):
                    return _each(
                        [
                            (*a, str(inside.value), *b)
                            for a, b in zip(said, reversed(said), strict=True)
                        ]
                    )
            return [_hole(node)]
        names = [v.id for v in scope.assigned.get(name, ()) if isinstance(v, ast.Name)] or [name]
        wanted = [
            f
            for f in itertools.chain.from_iterable(self._functions[n] for n in names)
            if f.function is not None
            and "str" in ast.unparse(f.function.returns or ast.Name("Any"))
            and "list" not in ast.unparse(f.function.returns or ast.Name("Any"))
        ]
        here = [f for f in wanted if f.module is scope.module]
        if isinstance(node.func, ast.Name) or _name(inside or node) == "self":
            wanted = here or wanted
        elif len(wanted) > MANY:
            wanted = here
        texts: list[Text] = []
        for called in wanted:
            assert called.function is not None
            names = called.parameters[called.parameters[:1] in (["self"], ["cls"]) :]
            passed = {**dict(zip(names, node.args, strict=False))}
            passed |= {k.arg: k.value for k in node.keywords if k.arg is not None}
            bound = {
                key: self.texts(value, scope, given, depth + 2) for key, value in passed.items()
            }
            for returned in _returned(called.function):
                texts += self.texts(returned, called, bound, depth + 1)
        return _each(texts) or [_hole(node)]

    def _formatted(
        self,
        inside: ast.expr,
        node: ast.Call,
        scope: _Scope,
        given: dict[str, list[Text]],
        depth: int,
    ) -> list[Text]:
        """Return what ``"... {name}".format(name=...)`` gives."""
        passed: dict[str | None, ast.expr] = {str(n): v for n, v in enumerate(node.args)}
        passed |= {k.arg: k.value for k in node.keywords}
        found: list[Text] = []
        for text in self.texts(inside, scope, given, depth + 1):
            count = itertools.count()
            parts: list[list[Text]] = []
            for part in text:
                if not isinstance(part, str):
                    parts.append([(part,)])
                    continue
                for piece in re.split(r"(\{[^{}]*\})", part):
                    if not piece.startswith("{"):
                        parts.append([(piece,)])
                        continue
                    key, _, spec = piece[1:-1].partition(":")
                    raw = key.endswith("!r")
                    key = key.removesuffix("!r") or str(next(count))
                    value = passed.get(key)
                    if value is None or spec or raw:
                        parts.append([(Hole(piece, _example(key, spec, raw=raw)),)])
                    else:
                        parts.append(self.texts(value, scope, given, depth + 1) or [()])
            found += _joined(parts)
        return _each(found)


def _returned(function: Function) -> Iterator[ast.expr]:
    """Yield what a function returns, and not what the functions inside it do."""
    left: list[ast.AST] = list(function.body)
    while left:
        node = left.pop(0)
        if isinstance(node, ast.Return) and node.value is not None:
            yield node.value
        if not isinstance(node, Function | ast.Lambda | ast.ClassDef):
            left += ast.iter_child_nodes(node)


def _written(text: Text) -> str:
    return "".join(part if isinstance(part, str) else "" for part in text)


def _is_notes(node: ast.AST) -> bool:
    if isinstance(node, ast.Subscript):
        return isinstance(node.slice, ast.Constant) and node.slice.value == "notes"
    return _name(node) in ("notes", "_notes")


def _is_rule(node: Function) -> bool:
    """Say whether a function is a rule about a solved field, or helps one."""
    given = ast.unparse(node.args)
    return "SolvedField" in given and "str" in ast.unparse(node.returns or ast.Name("Any"))


def _yields(node: ast.AST) -> TypeGuard[ast.Yield]:
    return isinstance(node, ast.Yield) and node.value is not None


def _of_event(call: ast.Call) -> Iterator[ast.expr]:
    """Yield the message of a ``warning`` or an ``error`` that is sent to the interface."""
    first = call.args[0] if call.args else None
    if not isinstance(first, ast.Constant) or first.value not in ("warning", "error"):
        return
    yield from (k.value for k in call.keywords if k.arg == "message")
    for given in call.args[1:]:
        if isinstance(given, ast.Dict):
            for key, value in zip(given.keys, given.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == "message":
                    yield value


def _joined(parts: list[list[Text]]) -> list[Text]:
    """Return each way to join the parts; with too many ways, each text of a part at least once."""
    if any(not part for part in parts):
        parts = [part or [()] for part in parts]
    ways = 1
    for part in parts:
        ways *= len(part)
    if ways <= MOST:
        chosen: Iterable[tuple[Text, ...]] = itertools.product(*parts)
    else:
        chosen = (
            tuple(part[n % len(part)] for part in parts) for n in range(max(map(len, parts)))
        )
    return _each([tuple(itertools.chain(*texts)) for texts in chosen])


def _each(texts: list[Text]) -> list[Text]:
    return list(dict.fromkeys(texts))[:MOST]


def _hole(node: ast.expr) -> Text:
    spec, raw = "", False
    if isinstance(node, ast.FormattedValue):
        raw = node.conversion == ord("r")
        if isinstance(node.format_spec, ast.JoinedStr):
            spec = "".join(
                str(v.value) for v in node.format_spec.values if isinstance(v, ast.Constant)
            )
        node = node.value
    source = ast.unparse(node)
    return (Hole(source, _example(source, spec, raw=raw)),)


def _example(source: str, spec: str, *, raw: bool) -> str:
    if spec.endswith("%"):
        return "1.5%"
    if _NUMBER_SPEC.search(spec):
        return "1.5"
    if raw:
        return "'a b'"
    if source.startswith("'; '.join"):
        return KNOWN
    if re.match(r"' or '\.join|either\(|one_of\(", source):
        return "a, b or c"
    if match := re.match(r"'( and | x )'\.join", source):
        return match[1].join("ab")
    if ".join(" in source:
        return "a, b"
    if _COUNT.search(source):
        return "3"
    if re.search(r"(^|[._])path$|\bPath\(|executable|^command\[0\]|EXECUTABLE", source):
        return "C:/a case/case.msh"
    if re.search(r"path\.name$|file\.name$|^file$|\.file$", source):
        return "a case.msh"
    if re.search(r"expression\)?$|spec\.steady$|\['error'\]$", source):
        return "2 * x + 1: a (b)"
    if _UNIT.search(source):
        return "W/m^2"
    return KNOWN if _MESSAGE.search(source) else "name"


def packages() -> list[str]:
    """Return ``core`` and the names of the modules."""
    return ["core", *sorted(p.parent.name for p in ROOT.glob("modules/*/src"))]


def _folder(name: str) -> Path:
    return ROOT / ("core/src" if name == "core" else f"modules/{name}/src")


def known(name: str, language: str) -> dict[str, str]:
    """Return the translations that the interface has for the messages of a package.

    A module may use the core's; the core puts texts of any module in its messages.
    """
    import translations

    found = translations.messages("core", language)
    for each in packages() if name == "core" else [name]:
        found = {**translations.messages(each, language), **found}
    return found


def code() -> Code:
    """Return the code of ``core`` and of the modules, read once."""
    return Code(map(_folder, packages()))


def by_package(messages: Iterable[Message]) -> dict[str, list[Message]]:
    """Return the messages that ``core`` and each module say."""
    every = list(messages)
    starts = {name: _folder(name).relative_to(ROOT).as_posix() for name in packages()}
    return {n: [m for m in every if m.file.startswith(f"{start}/")] for n, start in starts.items()}


def unseen(every: Code, messages: Iterable[Message], language: str) -> list[str]:
    """Return the texts of the engine that are in no message found here and in no translation.

    What this does not follow, such as a text that comes back from a solver, is then not
    forgotten: it needs its translation too, or a line in :data:`NOT_SAID`.
    """
    import translations

    found = "\0".join(p for m in messages for p in m.text if isinstance(p, str))
    keys = "\0".join(
        text
        for n in packages()
        for k in translations.messages(n, language)
        for text, *_ in _parsed(k)
    )
    left = []
    for module in every.modules:
        file = module.path.relative_to(ROOT).as_posix()
        if not _ENGINE.search(file):
            continue
        for node in _written_texts(module.tree):
            text = str(node.value)
            pieces = [p.strip(" ;.:,()") for p in _PIECES.split(text)]
            if text in found or any(said in text for said in NOT_SAID):
                continue
            if not all(p in keys for p in pieces if len(_WORD.findall(p)) >= 2):
                left.append(f"{file}:{node.lineno}: {text!r}")
    return left


def _parsed(text: str) -> Iterator[tuple[str, str | None, str | None, str | None]]:
    return iter(Formatter().parse(text))


def _written_texts(tree: ast.Module) -> Iterator[ast.Constant]:
    """Yield the texts of four words or more, but not those that explain the code."""
    notes = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _name(node.func) == "Field":  # of a key of the model
            notes |= set(map(id, ast.walk(node)))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in notes
        ) and len(_WORD.findall(node.value)) >= FEWEST:
            yield node


def untranslated(messages: Iterable[Message], texts: Mapping[str, str]) -> list[Message]:
    """Return the messages that ``texts`` do not translate whole."""
    from omphys_gui.model.messages import Messages

    translate = Messages(texts, str).told
    return [m for m in messages if translate(m.example) is None]


def main() -> None:
    """Report how many are translated, or what is left."""
    import translations

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])  # type: ignore[union-attr]
    parser.add_argument("--missing", action="store_true", help="list those that are not")
    parser.add_argument("--language", choices=translations.LANGUAGES, help="only this one")
    asked = parser.parse_args()
    found = by_package(code().messages())
    for language in (asked.language,) if asked.language else translations.LANGUAGES:
        print(f"{language}:")
        for name, messages in found.items():
            left = untranslated(messages, known(name, language))
            for message in left if asked.missing else ():
                print(f"{message.file}:{message.line}\n    {message.shape}\n    {message.example}")
            print(f"{name:14}{len(messages) - len(left):5} of {len(messages)}")


if __name__ == "__main__":
    main()
