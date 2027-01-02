r"""Solve random models whose solution is known, and see that the run gives it (test B6).

    python scripts/random_solutions.py --minutes 60                 # new seeds, for a long run
    python scripts/random_solutions.py --seed 7 --cases 200         # the same models every time
    python scripts/random_solutions.py --seed 7 --cases 200 --part 1/2    # half of them
    python scripts/random_solutions.py --repeat solid 7 --keep case.yaml  # one model again

It needs the FEM stack (the other scripts of the kind do not). A case is a family and a seed. The
seed draws the space, the regions and their materials, the place and the turn of the body, the
conditions, the sources, the units, the degree, the steps and the solvers of a valid model file.

**Why the solution is known.** Every field is drawn first, as a polynomial of the coordinates, of
the degree of the elements at most and of the first degree in time. The sources and the boundary
data follow from it by exact derivatives, made here and not by Omphys. Such a field is in the
finite element space and the time schemes integrate it exactly, so the run has to give it *to the
tolerance of its solvers on any mesh*: there is no discretisation error to allow for. In a body of
several regions the field is made for the jump of the material: the flux is continuous, or jumps by
the source of the interface, and the field jumps by its contact resistance. A nonlinear or coupled
model has its sources written so that the same fields solve it.

The same solution is asked for in any units, turned, moved and with the regions in any order, so
those invariances, linearity and superposition are all in the one comparison.

**What is compared**, in SI: the largest difference in the domain (by a region integral of the
model), the probes at every output instant (read here, without the expressions of Omphys), the
flows, forces and reactions through the boundaries against the exact integrals, and the derived
fields at the probes.

**What counts as a finding.** A run that ends well and differs by more than is accepted: 1e-6 of
the size of the field with the direct solver, 1e-4 with an iterative one or a segregated loop,
which stop at a tolerance. It is solved again with half the cells and steps and with tight
tolerances, and a stationary model from the solution itself: what this mends is reported as
``mesh``, ``tolerance`` or ``start`` (the equations may have another solution), the rest as
``wrong``. A run that says why it stops, or warns that its solution is not to be trusted, is
counted, not reported; an exception, a model that ``omphys validate``
refuses (the generator writes valid ones only) and a run over the limits are reported. Each finding
is given with the fewest choices that still show it, and the command that repeats it. Exits with 1
if any was found.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import re
import select
import shlex
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
import traceback
import warnings
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from itertools import count as integers
from itertools import product
from pathlib import Path
from typing import Any, TextIO

SECONDS = 400.0
"""The most that a case may take, its second solutions included."""
CASES_OF_A_PROCESS = 40
"""The forms that a process compiled stay in its memory: a new one starts after so many cases."""
ROUNDING = 1e-9
"""Error accepted as a part of the value itself: a small field on a large base."""
FLOW_FACTOR = 30.0
"""A flow is a derivative: its error may be so many times that of the field."""
WARNED = ("below_minimum", "Do not trust the results")
"""What a run says of a solution that is not to be trusted."""
REPORTED = ("wrong", "start", "mesh", "tolerance", "exception", "refused", "limits", "generator")

Powers = tuple[int, int, int, int]
ZERO: Powers = (0, 0, 0, 0)
TIME = 3
EPSILON_0 = 8.8541878188e-12
STEFAN_BOLTZMANN = 5.670374419e-8


# ------------------------------------------------------------------------------ polynomials
class Poly:
    """A polynomial of three coordinates and time; powers of r may be negative."""

    __slots__ = ("terms",)

    def __init__(self, terms: Mapping[Powers, float] | None = None) -> None:
        self.terms = {p: c for p, c in (terms or {}).items() if c != 0.0}

    @classmethod
    def of(cls, value: float) -> Poly:
        """Return a constant."""
        return cls({ZERO: float(value)})

    @classmethod
    def variable(cls, axis: int) -> Poly:
        """Return a coordinate (0 to 2) or the time (3)."""
        return cls({_power(axis, 1): 1.0})

    def __add__(self, other: Poly | float) -> Poly:
        """Return the sum."""
        other = _poly(other)
        terms = dict(self.terms)
        for powers, c in other.terms.items():
            terms[powers] = terms.get(powers, 0.0) + c
        return Poly(terms)

    __radd__ = __add__

    def __neg__(self) -> Poly:
        """Return the opposite."""
        return self * -1.0

    def __sub__(self, other: Poly | float) -> Poly:
        """Return the difference."""
        return self + -_poly(other)

    def __rsub__(self, other: float) -> Poly:
        """Return the difference from a number."""
        return _poly(other) - self

    def __mul__(self, other: Poly | float) -> Poly:
        """Return the product."""
        terms: dict[Powers, float] = {}
        for (a, c), (b, d) in product(self.terms.items(), _poly(other).terms.items()):
            powers = (a[0] + b[0], a[1] + b[1], a[2] + b[2], a[3] + b[3])
            terms[powers] = terms.get(powers, 0.0) + c * d
        return Poly(terms)

    __rmul__ = __mul__

    def __pow__(self, exponent: int) -> Poly:
        """Return a power that is not negative."""
        result = Poly.of(1.0)
        for _ in range(exponent):
            result = result * self
        return result

    def diff(self, axis: int) -> Poly:
        """Return the derivative along a coordinate or in time."""
        terms: dict[Powers, float] = {}
        for powers, c in self.terms.items():
            if powers[axis]:
                lower = list(powers)
                lower[axis] -= 1
                terms[(lower[0], lower[1], lower[2], lower[3])] = c * powers[axis]
        return Poly(terms)

    def integral(self, axis: int) -> Poly:
        """Return the primitive along a coordinate that is zero at its origin."""
        terms: dict[Powers, float] = {}
        for powers, c in self.terms.items():
            higher = list(powers)
            higher[axis] += 1
            terms[(higher[0], higher[1], higher[2], higher[3])] = c / higher[axis]
        return Poly(terms)

    def over(self, axis: int) -> Poly:
        """Return the polynomial divided by a coordinate."""
        return self * Poly({_power(axis, -1): 1.0})

    def at(self, values: Mapping[int, Poly | float]) -> Poly:
        """Put polynomials or numbers in place of variables (of powers that are not negative)."""
        result = Poly()
        for powers, c in self.terms.items():
            term = Poly.of(c)
            for axis, power in enumerate(powers):
                if axis in values:
                    term = term * _poly(values[axis]) ** power
                elif power:
                    term = term * Poly({_power(axis, power): 1.0})
            result = result + term
        return result

    def __call__(self, point: Sequence[float], time: float = 0.0) -> float:
        """Return the value at a point, in SI."""
        values = (*point, *(0.0,) * (3 - len(point)), time)
        return math.fsum(
            c * math.prod(v**p for v, p in zip(values, powers, strict=True) if p)
            for powers, c in self.terms.items()
        )

    @property
    def constant(self) -> float | None:
        """The value of a polynomial that is one number."""
        return self.terms.get(ZERO, 0.0) if not any(map(any, self.terms)) else None

    @property
    def timed(self) -> bool:
        """Whether it depends on time."""
        return any(powers[TIME] for powers in self.terms)


def _power(axis: int, power: int) -> Powers:
    powers = [0, 0, 0, 0]
    powers[axis] = power
    return (powers[0], powers[1], powers[2], powers[3])


def _poly(value: Poly | float) -> Poly:
    return value if isinstance(value, Poly) else Poly.of(value)


# ------------------------------------------------------------------------------ the draw
UNITS: dict[str, tuple[tuple[str, float], ...]] = {
    "m": (("m", 1.0), ("mm", 1e-3), ("cm", 1e-2), ("um", 1e-6)),
    "s": (("s", 1.0), ("ms", 1e-3), ("min", 60.0), ("h", 3600.0)),
    "K": (("K", 1.0), ("mK", 1e-3)),
    "V": (("V", 1.0), ("mV", 1e-3), ("kV", 1e3)),
    "Pa": (("Pa", 1.0), ("kPa", 1e3), ("MPa", 1e6), ("N/mm^2", 1e6)),
    "N/m^3": (("N/m^3", 1.0), ("kN/m^3", 1e3), ("N/cm^3", 1e6)),
    "m/s": (("m/s", 1.0), ("mm/s", 1e-3), ("cm/min", 1e-2 / 60)),
    "kg/m^3": (("kg/m^3", 1.0), ("g/cm^3", 1e3), ("kg/L", 1e3)),
    "Pa*s": (("Pa*s", 1.0), ("mPa*s", 1e-3)),
    "W/(m*K)": (("W/(m*K)", 1.0), ("W/(cm*K)", 1e2), ("mW/(m*K)", 1e-3)),
    "J/(kg*K)": (("J/(kg*K)", 1.0), ("kJ/(kg*K)", 1e3), ("J/(g*K)", 1e3)),
    "W/m^2": (("W/m^2", 1.0), ("kW/m^2", 1e3), ("W/cm^2", 1e4)),
    "W/m^3": (("W/m^3", 1.0), ("MW/m^3", 1e6), ("W/cm^3", 1e6)),
    "W/(m^2*K)": (("W/(m^2*K)", 1.0), ("W/(cm^2*K)", 1e4)),
    "m^2*K/W": (("m^2*K/W", 1.0), ("cm^2*K/W", 1e-4)),
    "mol/m^3": (("mol/m^3", 1.0), ("mmol/L", 1.0), ("mol/L", 1e3)),
    "m^2/s": (("m^2/s", 1.0), ("cm^2/s", 1e-4), ("mm^2/s", 1e-6)),
    "mol/(m^2*s)": (("mol/(m^2*s)", 1.0), ("mmol/(cm^2*s)", 10.0)),
    "mol/(m^3*s)": (("mol/(m^3*s)", 1.0), ("mol/(L*min)", 1e3 / 60)),
    "1/s": (("1/s", 1.0), ("1/min", 1 / 60)),
    "S/m": (("S/m", 1.0), ("mS/cm", 0.1)),
    "A/m^2": (("A/m^2", 1.0), ("mA/cm^2", 10.0)),
    "A/m^3": (("A/m^3", 1.0), ("A/cm^3", 1e6)),
    "ohm*m^2": (("ohm*m^2", 1.0), ("ohm*cm^2", 1e-4)),
    "C/m^2": (("C/m^2", 1.0), ("nC/cm^2", 1e-5)),
    "C/m^3": (("C/m^3", 1.0), ("uC/m^3", 1e-6)),
}
"""Units a quantity may be written in, with their size in SI; the first is the SI unit."""


class Draw:
    """The choices of a case, each from its name and the seed alone.

    So leaving one out (``without``: it takes its first, simplest value) moves no other, and a
    finding can be reduced one choice at a time.
    """

    def __init__(self, family: str, seed: int, without: Iterable[str] = ()) -> None:
        self._start = f"{family} {seed} "
        self.without = frozenset(without)
        self.taken: dict[str, Any] = {}
        """What was drawn and is not the simplest, by name."""

    def choice[T](self, name: str, options: Sequence[T], weights: Sequence[float] = ()) -> T:
        """Return one of the options; the first is the simplest."""
        rng = random.Random(self._start + name)
        at = rng.choices(range(len(options)), weights or None)[0]
        if name in self.without:
            at = 0
        if at:
            self.taken[name] = options[at]
        return options[at]

    def chance(self, name: str, probability: float) -> bool:
        """Return whether something is in the model."""
        return self.choice(name, (False, True), (1 - probability, probability))

    def number(self, name: str, low: float, high: float) -> float:
        """Return a number in a range, with three decimals of it."""
        part = round(random.Random(self._start + name).random(), 3)
        return low + (high - low) * part

    def size(self, name: str, low: float, high: float) -> float:
        """Return a positive number whose logarithm is uniform, with three digits."""
        value = math.exp(self.number(name, math.log(low), math.log(high)))
        return float(f"{value:.3g}")


# ------------------------------------------------------------------------------ the body
@dataclass(frozen=True)
class Side:
    """A flat face of a region, on the outside or where the physics ends."""

    name: str
    region: int
    axis: int
    """Of the frame of the body."""
    sign: int
    shape: str
    """``shape.side`` in the model; empty for an interface to a region without the physics."""


AXES = {"1d": "x", "2d": "xy", "2d_axisymmetric": "rz", "3d": "xyz"}


class Body:
    """Layers of a turned and moved box, or a whole with a round hole."""

    def __init__(
        self,
        draw: Draw,
        *,
        spaces: Sequence[str] = tuple(AXES),
        most: int = 4,
        holes: bool = True,
        rings: bool = True,
    ) -> None:
        """Draw the body; without ``rings`` the layers of a round one are along its axis."""
        self.space = draw.choice("space", spaces, (4, 6, 5, 2)[-len(spaces) :])
        self.axes = AXES[self.space]
        self.dim = len(self.axes)
        self.round = self.space == "2d_axisymmetric"
        self.length = draw.size("length", 1e-4, 10.0)
        count = draw.choice("layers", range(1, most + 1), (3, 3, 2, 1)[:most])
        self.stack = draw.choice("stack axis", range(self.dim)) if count > 1 else 0
        if self.round and count > 1 and not rings:
            self.stack = 1
        self.sizes = [
            self.length * (1.0 if a == 0 else draw.choice(f"side {a}", (1.0, 0.6, 1.5)))
            for a in range(self.dim)
        ]
        parts = [draw.choice(f"thickness {i}", (1.0, 0.5, 0.3)) for i in range(count)]
        edges = [sum(parts[:i]) / sum(parts) * self.sizes[self.stack] for i in range(count + 1)]
        self.edges = edges
        self.names = [f"part{i}" for i in range(count)]
        self.origin = [
            self.length * (draw.choice(f"origin {a}", (0.0, 0.25, 1.5, -0.7))) for a in self.axes
        ]
        if self.round:
            self.origin[0] = abs(self.origin[0])
        self.on_axis = self.round and self.origin[0] == 0.0
        self.turn = [[float(i == j) for j in range(self.dim)] for i in range(self.dim)]
        self.turns: dict[str, Any] | None = None
        if self.dim > 1 and not self.round and draw.chance("turned", 0.4):
            angle = draw.choice("angle", (30.0, 90.0, 137.0, -45.0))
            about = draw.choice("turned about", "zxy") if self.dim == 3 else "z"
            self.turns = {"angle": f"{angle} deg"}
            if self.dim == 3:
                self.turns["axis"] = about
            self.turn = _turn(angle, about, self.dim)
        # The physics is on some of the layers only: the others have no field.
        self.first, self.last = 0, count
        if count > 1 and draw.chance("part without the physics", 0.2):
            if draw.choice("which part", ("last", "first")) == "first":
                self.first = 1
            else:
                self.last = count - 1
        self.hole = holes and self.dim > 1 and draw.chance("hole", 0.15)

    @property
    def active(self) -> range:
        """The layers where the physics is."""
        return range(self.first, self.last)

    @property
    def regions(self) -> list[str]:
        """Names of the layers where the physics is."""
        return [self.names[i] for i in self.active]

    def local(self, axis: int) -> Poly:
        """Return a coordinate of the frame of the body, zero at its corner."""
        place = Poly()
        for i in range(self.dim):
            place = place + (Poly.variable(i) - self.origin[i]) * self.turn[i][axis]
        return place

    def to_global(self, place: Sequence[float]) -> list[float]:
        """Return the coordinates of a point of the frame of the body."""
        return [
            self.origin[i] + sum(self.turn[i][a] * place[a] for a in range(self.dim))
            for i in range(self.dim)
        ]

    def vector(self, local: Sequence[Poly]) -> list[Poly]:
        """Turn a vector of the frame of the body to the axes of the model."""
        return [
            sum((local[a] * self.turn[i][a] for a in range(self.dim)), Poly())
            for i in range(self.dim)
        ]

    def normal(self, side: Side) -> list[float]:
        """Return the outward normal of a side."""
        return [side.sign * self.turn[i][side.axis] for i in range(self.dim)]

    def box(self, region: int) -> list[tuple[float, float]]:
        """Return the ends of a layer along each axis of the body."""
        ends = [(0.0, size) for size in self.sizes]
        ends[self.stack] = (self.edges[region], self.edges[region + 1])
        return ends

    def hole_of(self, region: int) -> tuple[list[float], float]:
        """Return the centre, in the frame of the body, and the radius of the hole of a layer."""
        box = self.box(region)
        return [(a + b) / 2 for a, b in box], 0.25 * min(b - a for a, b in box)

    def sides(self) -> list[Side]:
        """Return the flat faces of the part with the physics, without the axis of a round body."""
        found = []
        for i in self.active:
            for axis in range(self.dim):
                for sign in (-1, 1):
                    if self.on_axis and axis == 0 and sign < 0 and (self.stack or i == 0):
                        continue
                    end = "xyz"[axis] + ("min" if sign < 0 else "max")
                    shape = f"{self.names[i]}_shape.{end}"
                    if axis == self.stack:
                        other = i + sign
                        if other in self.active:
                            continue
                        if 0 <= other < len(self.names):
                            shape = ""
                    found.append(Side(f"{self.names[i]}_{end}", i, axis, sign, shape))
        return found

    def points(self, draw: Draw, region: int, count: int = 2) -> Iterator[list[float]]:
        """Give points inside a layer, in its frame, away from its faces and its hole."""
        centre, radius = self.hole_of(region)
        for k in range(count):
            place = []
            for axis, (low, high) in enumerate(self.box(region)):
                part = draw.number(f"point {region} {k} {axis}", 0.05, 0.2)
                if draw.number(f"point {region} {k} {axis} end", 0, 1) > 0.5:
                    part = 1 - part
                place.append(low + part * (high - low))
            if not self.hole or math.dist(place, centre) > 1.1 * radius:
                yield place

    def integral(self, side: Side, of: Poly, time: float) -> float:
        """Integrate a polynomial of the coordinates over a side (Gauss, 4 points an axis)."""
        nodes = (0.8611363115940526, 0.3399810435848563)
        weights = (0.3478548451374538, 0.6521451548625461)
        rule = [(s * n, w) for n, w in zip(nodes, weights, strict=True) for s in (-1, 1)]
        box = self.box(side.region)
        free = [a for a in range(self.dim) if a != side.axis]
        total = []
        for chosen in product(rule, repeat=len(free)):
            place = [0.0] * self.dim
            place[side.axis] = box[side.axis][side.sign > 0]
            weight = 1.0
            for axis, (node, w) in zip(free, chosen, strict=True):
                low, high = box[axis]
                place[axis] = (low + high) / 2 + node * (high - low) / 2
                weight *= w * (high - low) / 2
            point = self.to_global(place)
            total.append(weight * of(point, time) * (2 * math.pi * point[0] if self.round else 1))
        return math.fsum(total)


def _turn(degrees: float, about: str, dim: int) -> list[list[float]]:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    if dim == 2:
        return [[c, -s], [s, c]]
    k = "xyz".index(about)
    i, j = (k + 1) % 3, (k + 2) % 3
    turn = [[float(a == b) for b in range(3)] for a in range(3)]
    turn[i][i], turn[i][j], turn[j][i], turn[j][j] = c, -s, s, c
    return turn


# ------------------------------------------------------------------------------ the model
@dataclass(frozen=True)
class Known:
    """A field, or a component of one, and what it has to be."""

    physics: str
    name: str
    """In an expression of the model."""
    field: str
    component: int | None
    unit: str
    degree: int
    values: Mapping[int, Any]
    """By region: a polynomial, or for a derived field any function of a point and a time."""
    size: float
    """What an error is compared with."""
    broken: bool = False
    """Whether it jumps on an interface: Omphys gives no region integrals of such a field."""


@dataclass(frozen=True)
class Flow:
    """A quantity of the boundaries and what it has to be."""

    physics: str
    quantity: str
    sides: tuple[str, ...]
    """Empty for the sum of all the boundaries."""
    value: Callable[[float], float]
    size: float


@dataclass
class Model:
    """A model file under construction, with what its results have to be."""

    draw: Draw
    body: Body
    span: float = 0.0
    """Length of the transient step; 0 in a stationary one."""
    materials: dict[int, dict[str, Any]] = field(default_factory=dict)
    physics: dict[str, dict[str, Any]] = field(default_factory=dict)
    couplings: dict[str, dict[str, Any]] = field(default_factory=dict)
    known: list[Known] = field(default_factory=list)
    derived: list[Known] = field(default_factory=list)
    """Derived fields, compared at the probes only."""
    flows: list[Flow] = field(default_factory=list)
    settings: dict[str, Any] = field(default_factory=dict)
    """Of the step of the study."""
    accepted: float = 1e-6
    """Error accepted, as a part of the size of the field."""
    finer: int = 1
    """Divides the cells and the steps."""
    tight: bool = False
    started: bool = False
    """Whether a stationary step starts at the solution."""
    starts: dict[str, dict[str, Any]] = field(default_factory=dict)
    """The solution as an initial value, of each physics that may have others."""

    # -- values
    def unit(self, si: str) -> tuple[str, float]:
        """Return the unit that the model writes a quantity in, and its size."""
        return self.draw.choice(f"unit {si}", UNITS.get(si, ((si, 1.0),)))

    def quantity(self, value: float, si: str) -> str | float:
        """Write a constant."""
        if si == "1":
            return value
        name, size = self.unit(si)
        return f"{value / size!r} {name}"

    def text(self, of: Poly, si: str) -> str:
        """Write a polynomial in the language of the expressions."""
        name, size = self.unit(si)
        metre, second = self.unit("m"), self.unit("s")
        names = (*self.body.axes, *"?" * (3 - self.body.dim), "t")
        parts = []
        for powers, c in sorted(of.terms.items()) or [(ZERO, 0.0)]:
            c /= size
            factors = ""
            for variable, power in zip(names, powers, strict=True):
                unit, scale = second if variable == "t" else metre
                c *= scale**power
                if power:
                    what = f"{variable}/1[{unit}]"
                    factors += ("*" if power > 0 else "/") + f"({what})"
                    factors += f"^{abs(power)}" if abs(power) > 1 else ""
            sign = "-" if c < 0 else "+"
            parts.append(f"{sign} {abs(c)!r}" + (f"[{name}]" if si != "1" else "") + factors)
        return " ".join(parts).removeprefix("+ ")

    def value(self, of: Poly, si: str, extra: str = "") -> Any:
        """Write a polynomial as a constant, if it is one, or as an expression."""
        constant = of.constant
        if constant is not None and not extra:
            return self.quantity(constant, si)
        return {"expression": self.text(of, si) + extra}

    def add_field(self, known: Known) -> None:
        """Keep what a field has to be."""
        self.known.append(known)

    # -- the file
    def document(self) -> dict[str, Any]:
        """Return the model file."""
        body, draw = self.body, self.draw
        metres = self.quantity
        conditions = [c for p in self.physics.values() for c in p.get("boundary_conditions", ())]
        used = {b for c in conditions for b in c["boundaries"]}
        sides = {s.name: s for s in body.sides()}
        outer = {n: s.shape for n, s in sides.items() if n in used and s.shape}
        outer |= {n: f"{n}.outer" for n in used if n not in sides and n.startswith("hole")}
        order = sorted(body.names, key=lambda n: draw.number(f"order of {n}", 0, 1))
        if "order of the regions" in draw.without or not draw.chance("order of the regions", 0.5):
            order = list(body.names)
        interfaces = {}
        for name in sorted(used - set(outer)):
            left = body.first - 1 if name.endswith("min") else body.last - 1
            if name.startswith("joint"):
                left = int(name[5:])
            between = [body.names[left], body.names[left + 1]]
            interfaces[name] = {"between": self.between(name, between)}
        source: dict[str, Any]
        whole = len(body.names) == 1 and body.turns is None and not body.hole
        if body.dim == 1 and len(body.names) > 1:
            order = list(body.names)
            thick = zip(body.names, body.edges, body.edges[1:], strict=False)
            source = {
                "primitive": "interval",
                "layers": {n: metres(b - a, "m") for n, a, b in thick},
                "origin": [metres(body.origin[0], "m")],
                "sides": {n: s.partition(".")[2] for n, s in outer.items()},
            }
        elif whole and (body.dim == 1 or not draw.chance("one shape", 0.3)):
            source = {
                "primitive": ("interval", "rectangle", "box")[body.dim - 1],
                "size": [metres(s, "m") for s in body.sizes],
                "origin": [metres(o, "m") for o in body.origin],
                "sides": {n: s.partition(".")[2] for n, s in outer.items()},
            }
        else:
            source = self._shapes(outer)
        geometry = {
            "space": body.space,
            "regions": order,
            "boundaries": sorted(outer),
            "interfaces": interfaces,
            "source": source,
        }
        cells = draw.choice("cells", ((4, 3, 2), (7, 4, 3), (13, 6, 4))) if body.dim else ()
        mesh = {"max_size": metres(body.length / cells[body.dim - 1] / self.finer, "m")}
        entries: list[dict[str, Any]] = []
        for i, properties in sorted(self.materials.items()):
            same = [e for e in entries if e["properties"] == properties]
            if same:
                same[0]["regions"].append(body.names[i])
            else:
                entries.append({"regions": [body.names[i]], "properties": properties})
        materials = {
            f"material{i}": {
                "regions": e["regions"],
                "properties": {
                    k: v if isinstance(v, dict) else {"value": v}
                    for k, v in e["properties"].items()
                },
            }
            for i, e in enumerate(entries)
        }
        labels = sorted(self.physics, key=lambda p: draw.number(f"order of {p}", 0, 1))
        physics = {label: self.physics[label] for label in labels}
        if self.started:
            physics |= {n: physics[n] | {"initial": v} for n, v in self.starts.items()}
        document = {
            "schema_version": 1,
            "name": "random",
            "geometry": geometry,
            "mesh": mesh,
            "materials": materials,
            "physics": physics,
            "couplings": self.couplings,
            "studies": {"main": {"steps": [self._step()]}},
            "probes": self._probes(),
            "output": self._output(),
        }
        return {k: v for k, v in document.items() if v}

    def between(self, name: str, regions: list[str]) -> list[str]:
        """Return the regions of an interface, the first one drawn."""
        return regions[::-1] if self.draw.chance(f"{name} the other way", 0.5) else regions

    def _shapes(self, outer: Mapping[str, str]) -> dict[str, Any]:
        body = self.body
        metres = self.quantity
        shapes: dict[str, Any] = {}
        regions: dict[str, Any] = {}
        for i, name in enumerate(body.names):
            box = body.box(i)
            corner = [body.origin[a] + box[a][0] for a in range(body.dim)]
            shape: dict[str, Any] = {
                "primitive": ("interval", "rectangle", "box")[body.dim - 1],
                "size": [metres(high - low, "m") for low, high in box],
                "origin": [metres(c, "m") for c in corner],
            }
            if body.turns:
                centre = [metres(o, "m") for o in body.origin]
                shape["rotate"] = {**body.turns, "center": centre}
            shapes[f"{name}_shape"] = shape
            regions[name] = f"{name}_shape"
            if body.hole and i in body.active:
                place, radius = body.hole_of(i)
                shapes[f"hole{i}"] = {
                    "primitive": "disk" if body.dim == 2 else "sphere",
                    "radius": metres(radius, "m"),
                    "center": [metres(c, "m") for c in body.to_global(place)],
                }
                regions[name] = {"difference": [f"{name}_shape", f"hole{i}"]}
        sides = {n: [s] for n, s in outer.items()}
        return {"shapes": shapes, "regions": regions, "boundaries": sides}

    def _step(self) -> dict[str, Any]:
        step: dict[str, Any] = {"type": "stationary"}
        if self.span:
            count = self.draw.choice("steps", (3, 1, 2.5, 6)) * self.finer
            step = {
                "type": "transient",
                "span": {
                    "end": self.quantity(self.span, "s"),
                    "step": self.quantity(self.span / count, "s"),
                },
            }
        solver = dict(self.settings.get("solver", {}))
        if self.tight:
            solver["relative_tolerance"] = 1e-12
        rest = {k: v for k, v in self.settings.items() if k != "solver"}
        if self.tight and "coupling" in rest:
            rest["coupling"] = {**rest["coupling"], "tolerance": 1e-11, "max_iterations": 300}
        return step | rest | ({"solver": solver} if solver else {})

    def _probes(self) -> dict[str, Any]:
        return {
            f"at{i}_{k}": {"point": [self.quantity(c, "m") for c in self.body.to_global(place)]}
            for i in self.body.active
            for k, place in enumerate(self.body.points(self.draw, i))
        }

    def _output(self) -> dict[str, Any]:
        integrals = {
            f"error_{k.physics}_{k.name}_{i}": {
                "expression": f"abs({k.name} - ({self.text(k.values[i], k.unit)}))",
                "operation": "max",
                "regions": [self.body.names[i]],
                "physics": k.physics,
                "points_degree": k.degree,
            }
            for k in self.known
            if not any(other.broken for other in self.known)
            for i in self.body.active
        }
        return {"formats": [], "region_integrals": integrals}


# ------------------------------------------------------------------------------ one scalar field
@dataclass(frozen=True)
class Kind:
    """How a physics with one scalar field is written in a model."""

    type: str
    field: str
    unit: str
    flux: str
    source_unit: str
    conductivity: tuple[str, str]
    """Name and unit of the property that multiplies the gradient."""
    range: tuple[float, float]
    source: tuple[str, str]
    """Type and key."""
    fixed: str
    inward: tuple[str, str]
    flow: str
    robin: tuple[str, str, str, str] | None = None
    """Type, coefficient, outer value, and unit of the coefficient."""
    contact: tuple[str, str, str] | None = None
    """Type, key and unit of the resistance."""
    jump: tuple[str, str] | None = None
    """Type and key of a source on an interface."""
    advected: bool = False
    stores: bool = False
    reads: bool = False
    """Whether its source and its conductivity may read fields."""
    degrees: tuple[int, ...] = (1, 2, 3)
    base: tuple[float, float] = (-10.0, 10.0)
    size: tuple[float, float] = (0.01, 100.0)


KINDS = {
    "heat": Kind(
        *("heat_transfer", "temperature", "K", "W/m^2", "W/m^3"),
        *(("thermal_conductivity", "W/(m*K)"), (0.03, 400.0), ("heat_source", "power_density")),
        *("temperature", ("heat_flux", "heat_flux"), "heat_flow"),
        robin=("convection", "heat_transfer_coefficient", "external_temperature", "W/(m^2*K)"),
        contact=("thermal_contact", "contact_resistance", "m^2*K/W"),
        jump=("surface_heat_source", "heat_flux"),
        advected=True,
        stores=True,
        reads=True,
        base=(280.0, 900.0),
        size=(0.1, 100.0),
    ),
    "species": Kind(
        *("species_transport", "concentration", "mol/m^3", "mol/(m^2*s)", "mol/(m^3*s)"),
        *(("diffusivity", "m^2/s"), (1e-11, 1e-4), ("species_source", "production_rate")),
        *("concentration", ("molar_flux", "molar_flux"), "molar_flow"),
        robin=("mass_transfer", "mass_transfer_coefficient", "external_concentration", "m/s"),
        contact=("partition", "", ""),
        advected=True,
        stores=True,
        reads=True,
        degrees=(1, 2),
        base=(3.0, 4.0),
        size=(0.5, 2.5),
    ),
    "electric": Kind(
        *("electric_currents", "electric_potential", "V", "A/m^2", "A/m^3"),
        *(("electrical_conductivity", "S/m"), (1e-6, 1e6), ("current_source", "current_source")),
        *("electric_potential", ("normal_current_density", "current_density"), "current"),
        contact=("electrical_contact", "contact_resistance", "ohm*m^2"),
    ),
    "electrostatic": Kind(
        *("electrostatics", "electric_potential", "V", "C/m^2", "C/m^3"),
        ("relative_permittivity", "1"),
        (1.0, 80.0),
        *(("space_charge_density", "space_charge_density"), "electric_potential"),
        *(("surface_charge_density", "surface_charge_density"), "charge"),
        contact=("thin_dielectric_layer", "", ""),
        jump=("surface_charge_density", "surface_charge_density"),
    ),
    "equation": Kind(
        *("pde", "u", "mol/m^3", "mol/(m^2*s)", "mol/(m^3*s)"),
        *(("diffusion", "m^2/s"), (1e-9, 10.0), ("", ""), "u", ("flux", "flux"), "flow"),
        advected=True,
        stores=True,
        reads=True,
    ),
}


class Scalar:
    """A physics with one scalar field: its solution first, then its data."""

    def __init__(
        self,
        model: Model,
        label: str,
        *,
        degree: int | None = None,
        along: bool = False,
        contacts: bool = True,
        suits: Stream | None = None,
    ) -> None:
        """Draw the solution.

        ``degree`` is the most of the polynomial. With ``along`` the field of a body of several
        layers varies along the stack only. ``suits`` is a flow of the same fluid, whose diffusion
        is not much smaller than the viscosity.
        """
        self.model, self.label, self.kind = model, label, KINDS[label]
        draw, body, kind = model.draw, model.body, self.kind
        active = list(body.active)
        degrees = kind.degrees[:2] if body.dim == 3 else kind.degrees  # the third is slow there
        self.degree = draw.choice(f"{label} degree", degrees)
        exact = min(self.degree, degree or self.degree)
        self.exact = exact
        # Material of each layer, along the axes of the body (or of the crystal, in one layer).
        first = draw.size(f"{label} material", *kind.range)
        low, high = kind.range
        if suits is not None:
            prandtl = draw.size(f"{label} Prandtl", 0.1, 10.0)
            first = suits.viscosity / prandtl
            first *= (
                draw.size(f"heat capacity {active[0]}", 200.0, 5e3)
                if label == "heat"
                else 1 / suits.density
            )
            first = float(f"{first:.3g}")
            low, high = 0.0, math.inf
        self.principal: dict[int, list[float]] = {}
        anisotropic = body.dim > 1 and draw.chance(f"{label} anisotropic", 0.25)
        for i in active:
            mean = first
            if i != active[0]:
                ratio = draw.choice(f"{label} material of layer {i}", (1.0, 3.0, 0.2, 100.0, 0.01))
                mean = min(max(first * ratio, low), high)
            self.principal[i] = [
                mean * (draw.choice(f"{label} axis {a}", (1.0, 0.2, 3.0)) if anisotropic else 1.0)
                for a in range(body.dim)
            ]
        self.frame = body.turn
        if anisotropic and len(body.names) == 1 and not body.on_axis:
            angle = draw.choice(f"{label} turned crystal", (0.0, 25.0, 70.0))
            if angle:
                about = "z" if body.dim == 2 else draw.choice(f"{label} crystal about", "zxy")
                self.frame = _times(body.turn, _turn(angle, about, body.dim))
        # The solution: a polynomial across the layers, and one along them for each.
        self.timed = False
        self.size = draw.size(f"{label} size", *kind.size)
        self.base = float(f"{draw.number(f'{label} base', *kind.base):.4g}")
        self.scale = dict.fromkeys(active, 1.0)
        self.contact: dict[int, float] = {}
        """Conductance of the interfaces with a contact, by the layer before."""
        self.jump: dict[int, float] = {}
        joints = active[:-1]
        for i in joints:
            self.scale[i + 1] = self.scale[i]
            if kind.contact and contacts and draw.chance(f"{label} contact {i}", 0.3):
                mean = min(self.principal[i][body.stack], self.principal[i + 1][body.stack])
                biot = draw.choice(f"{label} contact size {i}", (1.0, 30.0, 0.1))
                self.contact[i] = float(f"{mean / body.length * biot:.3g}")
                if label == "species":
                    ratio = draw.choice(f"species partition {i}", (1.0, 2.0, 0.3))
                    self.scale[i + 1] = self.scale[i] / ratio
                    if draw.chance(f"species equilibrium {i}", 0.5):
                        self.contact[i] = math.inf
            elif kind.jump and draw.chance(f"{label} source on interface {i}", 0.3):
                self.jump[i] = draw.choice(f"{label} jump {i}", (0.5, -1.0))
        # An electric current takes one constant as its start, if it has displacement currents.
        may = label == "electric" and bool(model.span) and len(active) == 1
        self.displaced = may and draw.chance("electric with displacement current", 0.5)
        self.rising = self.displaced or bool(model.span and kind.stores and self.contact)
        """Whether the field starts uniform: a start that jumps cannot be written."""
        if self.rising:
            self.jump = {}  # constant, so there from the start
        self.timed = bool(model.span) and (self.rising or draw.chance(f"{label} in time", 0.85))
        if self.rising and label == "species":
            self.base = 0.0
        raw = self._raw(exact, along and len(active) > 1)
        factor = self.size / self._largest(raw)
        self.jump = {i: g * self.flux_unit * factor for i, g in self.jump.items()}
        self.part = {i: raw[i] * (1 / self._largest(raw)) for i in active}
        """Of the size of the field, about its base; of use without a contact only."""
        self.values = {i: (raw[i] * factor + self.base) * self.scale[i] for i in active}
        self.cyclic = False
        self.plain = not self.contact and not self.jump and len(set(self.scale.values())) == 1
        self.name = "c" if kind.type == "pde" else kind.field
        # Storage.
        self.storage = dict.fromkeys(active, 1.0 if kind.stores else 0.0)
        if label == "heat":
            self.density = {i: draw.size(f"density {i}", 1.0, 1e4) for i in active}
            self.heat_capacity = {i: draw.size(f"heat capacity {i}", 200.0, 5e3) for i in active}
            if suits is not None:
                self.density = dict.fromkeys(active, suits.density)
            self.storage = {i: self.density[i] * self.heat_capacity[i] for i in active}
        elif label == "equation":
            value = draw.size("equation damping", 0.1, 10.0)
            self.storage = dict.fromkeys(active, value)
        self.extra: list[tuple[Scalar, float]] = []
        """Terms of the source that read other fields: a rate times the field less its solution."""
        self.power: dict[int, Poly] = {}
        """Sources that a coupling writes into the physics."""
        self.flow: list[Poly] | None = None
        """Velocity that another physics solves."""
        self.cross = {i: Poly.of(1.0) for i in active}
        self.cross_text = ""
        """What multiplies the property: in the solution, and as the model says it."""
        self.nonlinear = False
        model.add_field(
            Known(
                *(label, self.name, self.name, None, kind.unit, self.degree, self.values),
                size=self.size,
                broken=bool(self.contact),
            )
        )

    def resize(self, size: float) -> None:
        """Give the field another size and no base."""
        size = float(f"{size:.3g}")
        self.values = {i: (v - self.base) * (size / self.size) for i, v in self.values.items()}
        self.jump = {i: g * (size / self.size) for i, g in self.jump.items()}
        self.size, self.base = size, 0.0
        old = next(k for k in self.model.known if k.physics == self.label)
        self.model.known.remove(old)
        self.model.add_field(replace(old, values=self.values, size=size))

    @property
    def rate(self) -> float:
        """Size of the terms of the equation."""
        largest = max(max(k) for k in self.principal.values()) * self.epsilon
        return largest * self.size / self.model.body.length**2

    @property
    def epsilon(self) -> float:
        """What multiplies the property, in SI."""
        return EPSILON_0 if self.label == "electrostatic" else 1.0

    @property
    def flux_unit(self) -> float:
        """A flux that suits the first material."""
        first = self.principal[self.model.body.first][self.model.body.stack]
        return first * self.epsilon / self.model.body.length

    def _time(self, name: str) -> Poly:
        if not self.timed:
            return Poly.of(1.0)
        if self.rising:
            return Poly.variable(TIME) * (1 / self.model.span)
        slope = self.model.draw.choice(f"{name} in time", (1.0, -0.5, 0.0, 2.0))
        return Poly.variable(TIME) * (slope / self.model.span) + 1.0

    def _raw(self, exact: int, along: bool) -> dict[int, Poly]:
        body, draw, label = self.model.body, self.model.draw, self.label
        layered = len(body.active) > 1
        places = [body.local(a) for a in range(body.dim)]
        common = Poly()
        for powers in product(range(exact + 1), repeat=body.dim):
            if not 0 < sum(powers) <= exact or (layered and (along or powers[body.stack])):
                continue
            if body.on_axis and powers[0] % 2:
                continue
            name = f"{label} term {''.join(map(str, powers))}"
            c = draw.choice(name, (1.0, 0.0, -0.7, 0.4))
            term = self._time(name) * c
            for place, power in zip(places, powers, strict=True):
                term = term * (place * (1 / body.length)) ** power
            common = common + term
        if not layered:
            return {body.first: common}
        # Along the stack the flux is one polynomial, but for the sources on the interfaces.
        s = Poly.variable(0)
        flux = Poly()
        on_axis = body.on_axis and body.stack == 0
        for power in range(exact):
            if on_axis and power == 0:
                continue
            name = f"{label} flux {power}"
            c = draw.choice(name, (1.0, 0.0, -2.0))
            flux = flux + self._time(name) * (s * (1 / body.length)) ** power * c
        flux = flux * self.flux_unit
        found: dict[int, Poly] = {}
        rise = Poly()
        place = places[body.stack]
        time = {TIME: Poly.variable(TIME)}
        for i in body.active:
            k = self.principal[i][body.stack] * self.epsilon * self.scale[i]
            slope = flux * (1 / k)
            start = body.edges[i]
            rise = rise - slope.integral(0).at({0: start})
            found[i] = common + (rise + slope.integral(0)).at({0: place})
            if i + 1 in body.active:
                end = body.edges[i + 1]
                rise = rise + slope.integral(0).at({0: end})
                here = flux.at({0: end} | time)
                if i in self.contact:
                    rise = rise + here * (1 / (self.contact[i] * self._conductance(i)))
                if i in self.jump:
                    flux = flux - self.jump[i] * self.flux_unit
        return found

    def _conductance(self, i: int) -> float:
        """Return what turns the contact of an interface to a jump of the unscaled field."""
        return self.epsilon * self.scale[i]

    def _largest(self, values: Mapping[int, Poly]) -> float:
        body = self.model.body
        times = (0.0, self.model.span)
        places = [
            (body.to_global(p), i) for i in body.active for p in product(*map(_ends, body.box(i)))
        ]
        return max((abs(values[i](p, t)) for p, i in places for t in times), default=1.0) or 1.0

    def tensor(self, i: int) -> list[list[float]]:
        """Return the property of a layer in the axes of the model."""
        n = self.model.body.dim
        k, turn = self.principal[i], self.frame
        return [
            [math.fsum(turn[r][a] * k[a] * turn[c][a] for a in range(n)) for c in range(n)]
            for r in range(n)
        ]

    def read_by(self, other: Scalar, *, kind: str) -> None:
        """Have a term of another physics read this field."""
        draw = self.model.draw
        name = f"{other.label} reads {self.label}"
        sign = draw.choice(f"{name}: sign", (1.0, -1.0))
        if kind == "source":
            # Zero in the solution: what it reads less what that has to be.
            rate = sign * 0.3 * other.rate / self.size
            other.extra.append((self, rate))
        else:
            share = sign * 0.4
            for i in other.cross:
                other.cross[i] = other.cross[i] * (self.part[i] * share + 1.0)
            other.cross_text += f"*({self.ramp(share)})"
            other.nonlinear = True

    def ramp(self, share: float) -> str:
        """Write ``1 + share * (field - base) / size``."""
        model, unit = self.model, self.kind.unit
        low = model.text(Poly.of(self.base), unit)
        size = model.text(Poly.of(self.size), unit)
        return f"1 + {share!r}*({self.name} - {_in_brackets(low)})/{size}"

    # -- the data
    def write(self) -> None:
        """Write the physics, with the sources and conditions that the solution needs."""
        model, kind, label = self.model, self.kind, self.label
        draw, body = model.draw, model.body
        self._terms()
        entry: dict[str, Any] = {"type": kind.type}
        if kind.degrees[0] != self.degree or draw.chance(f"{label} degree written", 0.3):
            entry["discretization"] = {"degree": self.degree}
        if len(body.names) > len(body.active):
            entry["regions"] = body.regions
        conditions = self._conditions()
        if label == "equation":
            entry["equation"] = self._equation()
            sources = []
        else:
            sources = self._sources()
        entry["boundary_conditions"] = conditions + self._interfaces()
        entry["sources"] = sources
        if model.span and (kind.stores or self.permittivity):
            entry["initial"] = {self.name: self._initial()}
        elif not model.span:
            model.starts[label] = {self.name: self._initial()}
            if self.nonlinear and not self.contact:
                # In the middle of its values: far from them a property may be negative.
                entry["initial"] = {self.name: model.quantity(self.base, kind.unit)}
        entry |= self.options
        model.physics[label] = {k: v for k, v in entry.items() if v}
        if (
            label == "electric"
            and len(body.names) == 1
            and not (self.cross_text or self.permittivity)
        ):
            # The current density, of which a polynomial of the potential has a polynomial.
            size = self.flux_unit * self.size * max(max(k) for k in self.principal.values())
            size /= self.principal[body.first][body.stack]
            for a in range(body.dim):
                values = {body.first: -self.conducted[body.first][a]}
                name = f"current_density_{body.axes[a]}"
                known = Known(
                    label, name, "current_density", a, "A/m^2", self.degree, values, size
                )
                model.derived.append(known)

    def _terms(self) -> None:
        """Draw the other terms of the equation and make the source and the flux."""
        model, kind, label = self.model, self.kind, self.label
        draw, body = model.draw, model.body
        n = range(body.dim)
        self.options: dict[str, Any] = {}
        # The advection of heat takes no conductivity that reads a field.
        fixed = label == "heat" and self.flow is not None
        if self.plain and kind.reads and not fixed and draw.chance(f"{label} nonlinear", 0.25):
            self.read_by(self, kind="property")
        if self.plain and draw.chance(f"{label} graded", 0.2):
            ramp = body.local(0) * (0.4 / body.length) + 1.0
            self.cross = {i: c * ramp for i, c in self.cross.items()}
            self.cross_text += f"*({model.text(ramp, '1')})"
        typical = (
            max(max(k) / (self.storage[i] or 1.0) for i, k in self.principal.items()) / body.length
        )
        # A given velocity, the same everywhere.
        self.velocity = [0.0] * body.dim
        fixed = label == "heat" and self.nonlinear
        may = kind.advected and not self.contact and not self.flow and not fixed
        if may and draw.chance(f"{label} carried", 0.3):
            speed = typical * draw.size(f"{label} Peclet", 0.1, 50.0)
            for a in n if not body.round else (1,):
                part = draw.choice(f"{label} velocity {a}", (1.0, -0.6, 0.0))
                self.velocity[a] = float(f"{speed * part:.3g}")
        carried = self.flow or [Poly.of(v) for v in self.velocity]
        # Consumption in proportion to the field, and one that is not.
        self.reaction = 0.0
        self.saturating: tuple[float, float] | None = None
        what = draw.choice(
            f"{label} consumption", ("none", "first order", "saturating"), (6, 3, 1)
        )
        rate = self.rate / self.size * draw.choice(f"{label} consumption size", (1.0, 10.0))
        if what != "none" and label in ("species", "equation", "heat"):
            self.reaction = float(f"{rate:.3g}")
            if what == "saturating" and label == "species" and not self.contact:
                self.saturating = (self.reaction * self.base, self.base)
                self.reaction = 0.0
        self.outer = float(f"{self.base + self.size * draw.choice('blood', (0.0, 1.0)):.5g}")
        # The flux (the gradient times the property, and what the equation adds to it).
        self.permittivity = 0.0
        if self.displaced:
            # One for which both currents matter in the time of the step.
            relaxation = model.span * draw.size("electric relaxation", 0.1, 10.0)
            relative = relaxation * self.principal[body.first][0] / EPSILON_0
            self.permittivity = float(f"{max(relative, 1.0):.3g}")
        self.drift, self.added = [0.0] * body.dim, [Poly() for _ in n]
        if label == "equation" and not body.round:
            for a in n:
                if draw.chance(f"equation drift {a}", 0.2):
                    self.drift[a] = float(f"{typical * self.storage[body.first]:.3g}")
                if draw.chance(f"equation flux {a}", 0.2):
                    slope = self.rate * body.length
                    self.added[a] = (body.local(0) * (1 / body.length) + 0.5) * slope
        self.fluxes: dict[int, list[Poly]] = {}
        self.conducted: dict[int, list[Poly]] = {}
        """The part of the flux that is the property times the gradient."""
        self.source: dict[int, Poly] = {}
        for i in body.active:
            u, k = self.values[i], self.tensor(i)
            slopes = [u.diff(a) for a in n]
            self.conducted[i] = [
                sum((slopes[b] * k[a][b] for b in n), Poly()) * self.cross[i] * self.epsilon
                for a in n
            ]
            flux = [
                self.conducted[i][a]
                + u * self.drift[a]
                - self.added[a]
                + slopes[a].diff(TIME) * (EPSILON_0 * self.permittivity)
                for a in n
            ]
            storage = self.storage[i]
            source = u.diff(TIME) * storage - divergence(body, flux) + u * self.reaction
            for a in n:
                source = source + carried[a] * slopes[a] * storage
            if label == "heat" and self.reaction:
                source = source - self.reaction * self.outer
            self.fluxes[i], self.source[i] = flux, source - self.power.get(i, 0.0)
        self.options = {}
        if self.permittivity:
            self.options["options"] = {"formulation": "electroquasistatic"}

    def _property(self, i: int) -> Any:
        """Write the property of a layer that multiplies the gradient."""
        model, (_, si) = self.model, self.kind.conductivity
        k, draw = self.principal[i], model.draw

        def written(value: float) -> Any:
            text = model.quantity(value, si)
            if not self.cross_text:
                return text
            constant = model.text(Poly.of(value), si)
            return {"expression": constant + self.cross_text}

        if len(set(k)) == 1:
            return written(k[0])
        if not self.cross_text and draw.chance(f"{self.label} tensor", 0.5):
            rows = self.tensor(i)
            n = range(len(rows))
            rows = [[(rows[a][b] + rows[b][a]) / 2 for b in n] for a in n]
            return {"tensor": [[model.quantity(c, si) for c in row] for row in rows]}
        found: dict[str, Any] = {"principal": [written(value) for value in k]}
        turn = self.frame
        if len(k) == 2:
            angle = math.degrees(math.atan2(turn[1][0], turn[0][0]))
            if angle:
                found["orientation"] = {"angle": f"{angle!r} deg"}
        else:
            axes = {f"e{a + 1}": [turn[r][a] for r in range(3)] for a in (0, 1)}
            found["orientation"] = {"axes": axes}
        return found

    def _sources(self) -> list[dict[str, Any]]:
        model, kind, label = self.model, self.kind, self.label
        body = model.body
        found: list[dict[str, Any]] = []
        for i in body.active:
            properties = model.materials.setdefault(i, {})
            properties[kind.conductivity[0]] = self._property(i)
            if label == "heat":
                properties["density"] = model.quantity(self.density[i], "kg/m^3")
                properties["heat_capacity"] = model.quantity(self.heat_capacity[i], "J/(kg*K)")
            if self.permittivity:
                properties["relative_permittivity"] = self.permittivity
            extra = self._extra(i)
            if self.source[i].terms or extra:
                value = model.value(self.source[i], kind.source_unit, extra)
                source, key = kind.source
                found.append({"type": source, "regions": [body.names[i]], key: value})
        letters = body.axes
        if self.flow is not None:
            entry: dict[str, Any] = {"type": "advection"}
            entry |= {f"velocity_{a}": {"expression": f"velocity_{a}"} for a in letters}
            found.append(entry)
        elif any(self.velocity):
            entry = {"type": "advection"}
            for a, v in zip(letters, self.velocity, strict=True):
                if v or not model.draw.chance(f"{label} zero velocity left out", 0.5):
                    entry[f"velocity_{a}"] = model.quantity(v, "m/s")
            if self.nonlinear:  # the stabilisation takes no property that reads the field
                entry["streamline_stabilization"] = 0
            found.append(entry)
        if self.reaction and label == "species":
            found.append(
                {"type": "reaction", "rate_constant": model.quantity(self.reaction, "1/s")}
            )
        if self.reaction and label == "heat":
            self.options["type"] = "bioheat"
            self.options["parameters"] = {
                "blood_density": "1 g/cm^3",
                "blood_heat_capacity": "4 kJ/(kg*K)",
                "arterial_temperature": model.quantity(self.outer, "K"),
            }
            for i in body.active:
                rate = model.quantity(self.reaction / 4e6, "1/s")
                model.materials[i]["blood_perfusion_rate"] = rate
        if self.saturating:
            most, half = self.saturating
            found.append(
                {
                    "type": "michaelis_menten",
                    "maximum_rate": model.quantity(most, "mol/(m^3*s)"),
                    "michaelis_constant": model.quantity(half, "mol/m^3"),
                }
            )
        return found

    def _extra(self, i: int) -> str:
        """Write the terms of the source that are zero in the solution, or not polynomials."""
        model = self.model
        unit, size = model.unit(self.kind.source_unit)
        text = ""
        for other, rate in self.extra:
            per = f"1[{model.unit(other.kind.unit)[0]}]"
            part = rate / size * model.unit(other.kind.unit)[1]
            solution = model.text(other.values[i], other.kind.unit)
            sign = "-" if part < 0 else "+"
            text += f" {sign} {abs(part)!r}[{unit}]*({other.name} - ({solution}))/{per}"
        if self.saturating:
            most, half = self.saturating
            solution = f"({model.text(self.values[i], self.kind.unit)})"
            constant = model.text(Poly.of(half), self.kind.unit)
            text += f" + {most / size!r}[{unit}]*{solution}/({constant} + {solution})"
        return text

    def _initial(self) -> Any:
        """Write the start: one expression for all the layers."""
        model, body = self.model, self.model.body
        unit = self.kind.unit
        start = {i: v.at({TIME: 0.0}) for i, v in self.values.items()}
        *others, last = body.active
        if not others or self.rising or all(start[i].terms == start[last].terms for i in others):
            return model.value(start[last], unit)
        place = model.text(body.local(body.stack), "m")
        text = model.text(start[last], unit)
        for i in reversed(others):
            edge = model.text(Poly.of(body.edges[i + 1]), "m")
            text = f"if({place} < {edge}, {model.text(start[i], unit)}, {text})"
        return {"expression": text}

    def _conditions(self) -> list[dict[str, Any]]:
        model, kind, label = self.model, self.kind, self.label
        draw, body = model.draw, model.body
        unit = kind.unit
        sides = body.sides()
        carried = self.flow or [Poly.of(v) for v in self.velocity]
        drift = [Poly.of(-d) for d in self.drift]
        chosen: dict[str, str] = {}
        inward: dict[str, Poly] = {}
        for side in sides:
            normal = body.normal(side)
            flux = sum(
                (f * c for f, c in zip(self.fluxes[side.region], normal, strict=True)), Poly()
            )
            through = sum((v * c for v, c in zip(carried, normal, strict=True)), Poly())
            if label == "species":
                flux = flux - self.values[side.region] * through
            inward[side.name] = flux
            against = through + sum((v * c for v, c in zip(drift, normal, strict=True)), Poly())
            entering = (
                any(
                    against(body.to_global(p), t) < -1e-9 * body.length / (model.span or 1.0)
                    for p in product(*map(_ends, body.box(side.region)))
                    for t in (0.0, model.span)
                    if math.isclose(p[side.axis], body.box(side.region)[side.axis][side.sign > 0])
                )
                and against.terms != {}
            )
            kinds = ["fixed", "flux"]
            if kind.robin or label == "equation":
                kinds.append("robin")
            if label == "heat":
                kinds.append("radiation")
            what = draw.choice(f"{label} on {side.name}", kinds, (4, 3, 2, 1)[: len(kinds)])
            if what == "radiation" and not self._radiates(side, inward[side.name]):
                what = "flux"  # no surroundings are cold enough
            chosen[side.name] = "fixed" if entering else what
        stores = bool(model.span) and kind.stores
        loose = self.cyclic and not model.span and "fixed" not in chosen.values()
        if loose or (
            not stores and not body.hole and not {"fixed", "robin"} & set(chosen.values())
        ):
            chosen[sides[0].name] = "fixed"
        found: list[dict[str, Any]] = []
        together = draw.chance(f"{label} fixed sides in one condition", 0.5)
        for side in sides:
            i, what = side.region, chosen[side.name]
            where = {"boundaries": [side.name]}
            u, g = self.values[i], inward[side.name]
            if what == "fixed":
                same = [c for c in found if c["type"] == self._fixed and c[".region"] == i]
                if same and together:
                    same[0]["boundaries"].append(side.name)
                    continue
                value = {kind.fixed if label != "equation" else self.name: model.value(u, unit)}
                found.append({"type": self._fixed, **where, **value, ".region": i})
            elif what == "flux":
                if g.terms or draw.chance(f"{label} zero flux written on {side.name}", 0.5):
                    found.append({"type": kind.inward[0], **where})
                    found[-1][kind.inward[1]] = model.value(g, kind.flux)
            elif what == "radiation":
                emissivity = draw.choice(f"emissivity of {side.name}", (1.0, 0.3))
                text = (
                    f"(({model.text(u, 'K')})^4 + ({model.text(g, 'W/m^2')})"
                    f"/{emissivity * STEFAN_BOLTZMANN!r}[W/(m^2*K^4)])^0.25"
                )
                found.append({"type": "radiation", **where, "emissivity": emissivity})
                found[-1]["ambient_temperature"] = {"expression": text}
                self.nonlinear = True
            else:
                h = self.flux_unit * draw.choice(f"{label} Biot on {side.name}", (1.0, 20.0, 0.1))
                h = float(f"{h:.3g}")
                if label == "equation":
                    found.append({"type": "flux", **where})
                    found[-1]["flux"] = model.value(g + u * h, kind.flux)
                    found[-1]["absorption"] = model.quantity(h, "m/s")
                else:
                    assert kind.robin is not None
                    name, coefficient, outer, si = kind.robin
                    found.append({"type": name, **where, coefficient: model.quantity(h, si)})
                    found[-1][outer] = model.value(u + g * (1 / h), unit)
            if what != "fixed":
                self._add_flow((side,), inward)
        for entry in found:
            entry.pop(".region", None)
        if body.hole:
            for i in body.active:
                key = kind.fixed if label != "equation" else self.name
                entry = {"type": self._fixed, "boundaries": [f"hole{i}"]}
                found.append(entry | {key: model.value(self.values[i], unit)})
        else:
            self._add_flow(tuple(sides), inward, total=True)
        return found

    def _radiates(self, side: Side, inward: Poly) -> bool:
        """Whether surroundings above 0 K give the flux on the whole side, at all times."""
        body, u = self.model.body, self.values[side.region]
        ends = [_ends(e) for e in body.box(side.region)]
        places = [[low + (high - low) * k / 4 for k in range(5)] for low, _, high in ends]
        places[side.axis] = [ends[side.axis][-1 if side.sign > 0 else 0]]
        times = [self.model.span * k / 4 for k in range(5)]
        for place in product(*places):
            p = body.to_global(place)
            for t in times:
                # With the lower emissivity of the two; the flux then cools a surface above 0 K.
                if (
                    u(p, t) <= 0
                    or u(p, t) ** 4 * 0.9 + inward(p, t) / (0.3 * STEFAN_BOLTZMANN) <= 0
                ):
                    return False
        return True

    @property
    def _fixed(self) -> str:
        return "dirichlet" if self.label == "equation" else self.kind.fixed

    def _add_flow(
        self, sides: tuple[Side, ...], inward: Mapping[str, Poly], *, total: bool = False
    ) -> None:
        """Keep the flow that leaves through some sides (the charge is that on them)."""
        body = self.model.body
        sign = 1.0 if self.label == "electrostatic" else -1.0

        def value(time: float) -> float:
            return sign * math.fsum(body.integral(s, inward[s.name], time) for s in sides)

        area = body.length ** (body.dim - 1 + body.round)
        size = max(max(k) for k in self.principal.values()) * self.epsilon / body.length
        names = () if total else tuple(s.name for s in sides)
        flow = Flow(self.label, self.kind.flow, names, value, size * self.size * area)
        self.model.flows.append(flow)

    def _interfaces(self) -> list[dict[str, Any]]:
        """Write the contacts and the sources of the interfaces."""
        model, label = self.model, self.label
        draw, body = model.draw, model.body
        found: list[dict[str, Any]] = []
        for i, conductance in self.contact.items():
            name = f"joint{i}"
            where = {"boundaries": [name]}
            turned = model.between(name, ["a", "b"]) == ["b", "a"]
            if label == "species":
                k = self.scale[i] / self.scale[i + 1]
                entry = {
                    "type": "partition",
                    **where,
                    "partition_coefficient": 1 / k if turned else k,
                }
                if math.isfinite(conductance):
                    rate = conductance * (k if turned else 1.0)
                    entry["transfer_coefficient"] = model.quantity(rate, "m/s")
            elif label == "electrostatic" or (
                label == "electric" and draw.chance(f"electric film {i}", 0.5)
            ):
                thickness = float(f"{body.length * 1e-3:.3g}")
                film = "dielectric" if label == "electrostatic" else "resistive"
                entry = {"type": f"thin_{film}_layer", **where}
                entry["thickness"] = model.quantity(thickness, "m")
                name, unit = self.kind.conductivity
                entry[name] = model.quantity(conductance * thickness, unit)
            else:
                assert self.kind.contact is not None
                kind, key, unit = self.kind.contact
                entry = {"type": kind, **where, key: model.quantity(1 / conductance, unit)}
            found.append(entry)
        for i, value in self.jump.items():
            assert self.kind.jump is not None
            kind, key = self.kind.jump
            entry = {"type": kind, "boundaries": [f"joint{i}"]}
            found.append(entry | {key: model.quantity(value, self.kind.flux)})
        return found

    def _equation(self) -> dict[str, Any]:
        """Write the equation of a ``pde`` in one of its forms."""
        model, body, kind = self.model, self.model.body, self.kind
        letters = body.axes
        forms = ("coefficient", "general", "weak")[: 3 if len(body.active) == 1 else 2]
        form = model.draw.choice("equation form", forms)
        rate = "1/s"
        found: dict[str, Any] = {"form": form, "field": self.name, "unit": kind.unit}
        found["source_unit"] = kind.source_unit
        common: dict[str, Any] = {}
        if model.span or model.draw.chance("equation damping in a stationary step", 0.3):
            common["damping"] = self.storage[body.first]
        regions: dict[int, dict[str, Any]] = {i: {} for i in body.active}
        storage = self.storage[body.first]
        for i in body.active:
            source = (self.source[i], kind.source_unit, self._extra(i))
            if form == "coefficient":
                k = self.tensor(i)
                matrix = [[self._scaled(c) for c in row] for row in k]
                regions[i]["diffusion"] = (
                    matrix[0][0] if len(set(self.principal[i])) == 1 else matrix
                )
                regions[i]["source"] = model.value(*source)
                continue
            # The flux and the other terms written out, with the derivatives of the field.
            slopes = [f"diff({self.name}, {a})" for a in letters]
            flux = []
            for a, row in enumerate(self.tensor(i)):
                terms = "".join(
                    f" - {model.text(Poly.of(c), 'm^2/s')}{self.cross_text}*{slope}".replace(
                        "- -", "+ "
                    )
                    for c, slope in zip(row, slopes, strict=True)
                    if c
                )
                terms += f" - {model.text(Poly.of(self.drift[a]), 'm/s')}*{self.name}"
                flux.append(
                    f"{terms} + {model.text(self.added[a], kind.flux)}".replace("+ -", "- ")
                )
            lost = f"{model.text(Poly.of(self.reaction), rate)}*{self.name}"
            for v, slope in zip(self.velocity, slopes, strict=True):
                lost += f" + {model.text(Poly.of(v * storage), 'm/s')}*{slope}"
            gained = f"{model.text(source[0], kind.source_unit)}{source[2]}"
            if form == "general":
                regions[i]["flux"] = [{"expression": f"{f} "} for f in flux]
                regions[i]["source"] = {"expression": f"{gained} - ({lost})"}
            else:
                test = f"test({self.name})"
                found["weak"] = [
                    {"expression": f"({f})*dot(grad({a}), grad({test}))"}
                    for f, a in zip(flux, letters, strict=True)
                ]
                found["weak"].append({"expression": f"({gained})*{test}"})
                found["weak"].append({"expression": f"-({lost})*{test}"})
        if form == "coefficient":
            if self.reaction:
                common["absorption"] = model.quantity(self.reaction, rate)
            for key, vector in (
                ("convection", self.velocity),
                ("conservative_convection", self.drift),
            ):
                if any(vector):
                    each = storage if key == "convection" else 1.0
                    common[key] = [model.quantity(v * each, "m/s") for v in vector]
            if any(a.terms for a in self.added):
                common["conservative_source"] = [model.value(a, kind.flux) for a in self.added]
        first, *others = body.active
        found["coefficients"] = common | regions[first]
        if others:
            found["by_region"] = [
                {"regions": [body.names[i]], "coefficients": regions[i]} for i in others
            ]
        return {k: v for k, v in found.items() if v}

    def _scaled(self, value: float) -> Any:
        if not self.cross_text or not value:
            return self.model.quantity(value, "m^2/s")
        constant = self.model.text(Poly.of(value), "m^2/s")
        return {"expression": _in_brackets(constant) + self.cross_text}


def _in_brackets(text: str) -> str:
    return f"({text})" if text.startswith("-") else text


def _ends(pair: tuple[float, float]) -> tuple[float, float, float]:
    return pair[0], (pair[0] + pair[1]) / 2, pair[1]


def _times(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    n = range(len(a))
    return [[sum(a[i][k] * b[k][j] for k in n) for j in n] for i in n]


def divergence(body: Body, flux: Sequence[Poly]) -> Poly:
    """Return the divergence of a vector, with the radius of a round body."""
    total = sum((flux[a].diff(a) for a in range(body.dim)), Poly())
    return total + flux[0].over(0) if body.round else total


# ------------------------------------------------------------------------------ vector fields
def solenoidal(model: Model, label: str) -> list[Poly]:
    """Draw a vector of degree 2 without divergence, in the axes of the model."""
    draw, body = model.draw, model.body

    def c(name: str) -> float:
        return draw.choice(f"{label} {name}", (1.0, 0.0, -0.6, 0.3))

    if body.round:
        r, z = (Poly.variable(a) * (1 / body.length) for a in (0, 1))
        a, b = c("stretch"), c("bend")
        return [
            r * a + r * z * b,
            z * (-2 * a) - z**2 * b + r**2 * c("profile") + c("speed"),
        ]
    places = [body.local(a) * (1 / body.length) for a in range(body.dim)]
    local = [Poly() for _ in range(body.dim)]
    for a, b in ((0, 1), (1, 2), (2, 0))[: 1 if body.dim == 2 else 3]:
        # The curl of a polynomial of degree 3 normal to the plane of two axes.
        p, q = places[a], places[b]
        stream = q * c(f"{a}{b} speed") + p * q * c(f"{a}{b} stretch")
        stream = stream + p**2 * q * c(f"{a}{b} bend") + q**3 * c(f"{a}{b} profile")
        stream = stream + p**2 * 0.5 * c(f"{a}{b} turn")
        # Derivatives along the axes of the body.
        local[a] = local[a] + _along(stream, body, b)
        local[b] = local[b] - _along(stream, body, a)
    return body.vector(local)


def _along(of: Poly, body: Body, axis: int) -> Poly:
    return sum((of.diff(i) * (body.turn[i][axis] * body.length) for i in range(body.dim)), Poly())


def largest(model: Model, values: Mapping[int, Sequence[Poly]]) -> float:
    """Return the largest component of a vector at the corners and the middles of the layers."""
    body = model.body
    return max(
        abs(component(body.to_global(p), t))
        for i, vector in values.items()
        for component in vector
        for p in product(*map(_ends, body.box(i)))
        for t in (0.0, model.span)
    )


Matrix = list[list[Poly]]


class Solid:
    """A solid: its displacement first, then the loads that give it."""

    def __init__(
        self,
        model: Model,
        *,
        mixed: bool = False,
        heat: Scalar | None = None,
        springs: bool = True,
    ) -> None:
        """Draw the displacement; ``heat`` gives the temperature of its thermal strain."""
        self.model, self.heat = model, heat
        draw, body = model.draw, model.body
        active = list(body.active)
        self.plane_stress = body.space == "2d" and not mixed and draw.chance("plane stress", 0.4)
        self.mixed = mixed
        # A temperature that varies makes a displacement of the second degree.
        self.degree = 2 if mixed or heat is not None else draw.choice("solid degree", (1, 2))
        first = draw.size("Young's modulus", 1e5, 2e11)
        self.young, self.poisson, self.expansion = {}, {}, {}
        ratios = (0.3, 0.0, 0.45, 0.49, 0.4999, 0.5)[
            : 3 if not mixed else 6 if heat is None else 5
        ]
        for i in active:
            ratio = draw.choice(f"stiffness of layer {i}", (1.0, 3.0, 0.1, 100.0))
            self.young[i] = float(f"{first * (ratio if i != active[0] else 1.0):.3g}")
            self.poisson[i] = draw.choice(f"Poisson's ratio of layer {i}", ratios)
            self.expansion[i] = draw.size(f"expansion of layer {i}", 1e-7, 1e-4)
        self.free = float(draw.choice("temperature without strain", (293.15, 350.0)))
        self.size = float(f"{body.length * draw.size('strain', 1e-7, 1e-3):.3g}")
        self.springs: dict[int, tuple[float, float]] = {}
        self.may_spring = springs
        self.pressure: Poly | None = None
        """Of a material that keeps its volume."""
        if len(active) > 1:
            self.values = self._layers()
        elif mixed and self.poisson[active[0]] == 0.5:
            self.values = {active[0]: self._scaled(solenoidal(model, "solid"))}
            stiffness = self.young[active[0]] * self.size / body.length
            slope = Poly.variable(body.dim - 1) * (1 / body.length)
            self.pressure = (slope * draw.choice("pressure slope", (1.0, 0.0)) + 0.5) * stiffness
        else:
            self.values = {active[0]: self._scaled(self._whole())}

    def _scaled(self, vector: Sequence[Poly]) -> list[Poly]:
        size = largest(self.model, {self.model.body.first: vector}) or 1.0
        return [v * (self.size / size) for v in vector]

    def _whole(self) -> list[Poly]:
        """Draw a displacement of one region, any polynomial of the degree."""
        body, draw = self.model.body, self.model.draw
        if body.round:
            r, z = (Poly.variable(a) * (1 / body.length) for a in (0, 1))
            terms = [[r, r * r, r * z], [Poly.of(1.0), z, r * r, z * z]]
            if body.on_axis:
                terms[0].remove(terms[0][1])  # not smooth at the axis
            else:
                terms[1].append(r)
        else:
            places = [body.local(a) * (1 / body.length) for a in range(body.dim)]
            every = [Poly.of(1.0), *places]
            every += [places[a] * places[b] for a in range(body.dim) for b in range(a, body.dim)]
            terms = [list(every) for _ in range(body.dim)]
        found = []
        for a, each in enumerate(terms):
            total = Poly()
            for k, term in enumerate(each):
                if max(map(sum, term.terms), default=0) <= self.degree:
                    total = total + term * draw.choice(
                        f"solid {a} term {k}", (1.0, 0.0, -0.5, 0.3)
                    )
            found.append(total)
        return found

    def _layers(self) -> dict[int, list[Poly]]:
        """Draw a displacement whose traction is the same on both sides of each interface."""
        body, draw = self.model.body, self.model.draw
        others = [a for a in range(body.dim) if a != body.stack]
        place, s = body.local(body.stack), Poly.variable(0)
        strains = {a: draw.choice(f"strain along {a}", (0.0, 1.0, -0.5)) for a in others}
        stress = {}
        for a in range(body.dim):
            stress[a] = Poly.of(draw.choice(f"stress {a}", (1.0, 0.0, -0.7)))
            if self.degree > 1:
                slope = draw.choice(f"stress {a} slope", (0.0, 1.0, -2.0))
                stress[a] = stress[a] + s * (slope / body.length)
        if body.round:
            strains = dict.fromkeys(others, 0.0)
            stress[0] = Poly()
        scale = self.size / body.length
        modulus = self.young[body.first]
        rise = {a: Poly() for a in range(body.dim)}
        found = {}
        for i in body.active:
            lame, shear, thermal = self._moduli(i)
            start, end = body.edges[i], body.edges[i + 1]
            vector = []
            for a in range(body.dim):
                if a == body.stack:
                    held = lame * sum(strains.values()) * scale
                    slope = (stress[a] * modulus * scale - held) * (1 / (lame + 2 * shear))
                    if self.heat is not None:
                        # Of the temperature along the stack, in its own coordinate.
                        warm = self._along_stack(i) - self.free
                        slope = slope + warm * (thermal / (lame + 2 * shear))
                else:
                    slope = stress[a] * (modulus * scale / shear)
                primitive = slope.integral(0)
                rise[a] = rise[a] - primitive.at({0: start})
                component = (rise[a] + primitive).at({0: place})
                if a != body.stack:
                    component = component + body.local(a) * (strains[a] * scale)
                vector.append(component)
                rise[a] = rise[a] + primitive.at({0: end})
            found[i] = body.vector(vector)
            springs = self.may_spring and i + 1 in body.active and not body.round
            if springs and draw.chance(f"springs {i}", 0.25):
                ratio = draw.choice(f"spring stiffness {i}", (1.0, 30.0))
                stiff = float(f"{ratio * modulus / body.length:.3g}")
                self.springs[i] = (stiff, stiff / 2)
                for a in range(body.dim):
                    spring = stiff if a == body.stack else stiff / 2
                    traction = stress[a].at({0: end}) * (modulus * scale)
                    rise[a] = rise[a] + traction * (1 / spring)
        self.size = max(self.size, largest(self.model, found))
        return found

    def _along_stack(self, i: int) -> Poly:
        """Return the temperature of a layer as a polynomial of the distance along the stack."""
        assert self.heat is not None
        body = self.model.body
        line = [
            body.origin[j] + Poly.variable(0) * body.turn[j][body.stack] for j in range(body.dim)
        ]
        return self.heat.values[i].at(dict(enumerate(line)))

    def _moduli(self, i: int) -> tuple[float, float, float]:
        """Return Lamé's two (that of plane stress in it) and the stress of a unit of warmth."""
        young, poisson = self.young[i], self.poisson[i]
        shear = young / (2 * (1 + poisson))
        if self.plane_stress:
            return (
                young * poisson / (1 - poisson**2),
                shear,
                young * self.expansion[i] / (1 - poisson),
            )
        if poisson == 0.5:
            return 0.0, shear, 0.0
        lame = young * poisson / ((1 + poisson) * (1 - 2 * poisson))
        return lame, shear, young * self.expansion[i] / (1 - 2 * poisson)

    def stress(self, i: int) -> tuple[Matrix, Poly]:
        """Return the stress of a layer in the plane or space of the model, and the hoop stress."""
        body = self.model.body
        u, n = self.values[i], range(body.dim)
        lame, shear, thermal = self._moduli(i)
        strain = [[(u[a].diff(b) + u[b].diff(a)) * 0.5 for b in n] for a in n]
        hoop = u[0].over(0) if body.round else Poly()
        mean = (sum((strain[a][a] for a in n), Poly()) + hoop) * lame
        if self.pressure is not None:
            mean = -self.pressure
        if self.heat is not None:
            mean = mean - (self.heat.values[i] - self.free) * thermal
        stress = [[strain[a][b] * (2 * shear) + (mean if a == b else 0.0) for b in n] for a in n]
        return stress, hoop * (2 * shear) + mean

    def write(self, *, moving: bool = False) -> None:
        """Write the physics; with ``moving`` it flies, pushed by a uniform force."""
        model, label = self.model, "solid"
        draw, body = model.draw, model.body
        n = range(body.dim)
        letters = body.axes
        entry: dict[str, Any] = {"type": "solid_mechanics"}
        if self.plane_stress:
            entry["type"] += "_plane_stress"
        if self.degree != 1 or draw.chance("solid degree written", 0.3):
            entry["discretization"] = {"degree": self.degree}
        if self.mixed:
            entry["options"] = {"formulation": "mixed"}
        if len(body.names) > len(body.active):
            entry["regions"] = body.regions
        push = [0.0] * body.dim
        values = self.values
        if moving:
            density = draw.size("density", 1e2, 1e4)
            for a in n if not body.round else (1,):
                part = draw.choice(f"acceleration {a}", (1.0, 0.0, -0.4))
                push[a] = float(f"{part * self.size / model.span**2:.3g}")
            entry["dynamics"] = "dynamic"
            entry["initial"] = {}
            speed = [0.0] * body.dim
            for a in n if not body.round else (1,):
                part = draw.choice(f"speed {a}", (1.0, 0.0, -2.0))
                speed[a] = float(f"{part * self.size / model.span:.3g}")
                start = self._start(a)
                entry["initial"][f"displacement_{letters[a]}"] = start
                if speed[a]:
                    entry["initial"][f"velocity_{letters[a]}"] = model.quantity(speed[a], "m/s")
            if body.round:
                entry["initial"]["displacement_r"] = self._start(0)
            time = Poly.variable(TIME)
            values = {
                i: [u[a] + time * speed[a] + time**2 * (push[a] / 2) for a in n]
                for i, u in values.items()
            }
            self.size += max(abs(speed[a] * model.span) + abs(push[a]) * model.span**2 for a in n)
        sources, stresses = [], {}
        for i in body.active:
            stress, hoop = stresses[i] = self.stress(i)
            force = []
            for a in n:
                total = sum((stress[a][b].diff(b) for b in n), Poly())
                if body.round:
                    total = total + (stress[a][0] - (hoop if a == 0 else 0.0)).over(0)
                force.append(-total)
            properties = model.materials.setdefault(i, {})
            properties["youngs_modulus"] = model.quantity(self.young[i], "Pa")
            properties["poissons_ratio"] = self.poisson[i]
            if moving:
                properties["density"] = model.quantity(density, "kg/m^3")
                force = [f + density * p for f, p in zip(force, push, strict=True)]
            if self.heat is not None:
                properties["thermal_expansion_coefficient"] = f"{self.expansion[i]!r} 1/K"
            given = {
                f"force_density_{letters[a]}": model.value(force[a], "N/m^3")
                for a in n
                if force[a].terms
            }
            if given:
                sources.append({"type": "body_force", "regions": [body.names[i]], **given})
        entry["boundary_conditions"] = self._conditions(stresses, held=not moving)
        entry["sources"] = sources
        for i, (normal, tangential) in self.springs.items():
            where: dict[str, Any] = {"boundaries": [f"joint{i}"]}
            where["normal_stiffness"] = model.quantity(normal, "N/m^3")
            where["tangential_stiffness"] = model.quantity(tangential, "N/m^3")
            entry["boundary_conditions"].append({"type": "elastic_interface", **where})
        model.physics[label] = {k: v for k, v in entry.items() if v}
        if len(body.names) == 1 and not moving:
            self._von_mises(*stresses[body.first])
        for a, letter in enumerate(letters):
            component = {i: u[a] for i, u in values.items()}
            model.add_field(
                Known(
                    *(label, f"displacement_{letter}" if body.dim > 1 else "displacement_x"),
                    *(
                        "displacement",
                        a,
                        "m",
                        self.degree,
                        component,
                        self.size,
                        bool(self.springs),
                    ),
                )
            )

    def _von_mises(self, stress: Matrix, hoop: Poly) -> None:
        """Keep the von Mises stress of a solid of one region, where its projection is exact."""
        n = range(len(stress))

        def value(point: Sequence[float], time: float = 0.0) -> float:
            s = [[stress[a][b](point, time) for b in n] for a in n]
            normal = [s[a][a] for a in n]
            if len(normal) == 2:
                normal.append(0.0 if self.plane_stress else hoop(point, time))
            shear = math.fsum(s[a][b] ** 2 for a in n for b in n if a < b)
            x, y, z = normal
            return math.sqrt(((x - y) ** 2 + (y - z) ** 2 + (z - x) ** 2) / 2 + 3 * shear)

        size = self.young[self.model.body.first] * self.size / self.model.body.length
        values = {self.model.body.first: value}
        name = "von_mises_stress"
        known = Known("solid", name, name, None, "Pa", self.degree, values, size)
        self.model.derived.append(known)

    def _start(self, axis: int) -> Any:
        """Write the displacement at the start, for all the layers."""
        model, body = self.model, self.model.body
        *others, last = body.active
        text = model.value(self.values[last][axis], "m")
        place = model.text(body.local(body.stack), "m")
        for i in reversed(others):
            edge = model.text(Poly.of(body.edges[i + 1]), "m")
            rest = (
                text["expression"]
                if isinstance(text, dict)
                else model.text(self.values[last][axis], "m")
            )
            here = model.text(self.values[i][axis], "m")
            text = {"expression": f"if({place} < {edge}, {here}, {rest})"}
        return text

    def _conditions(
        self, stresses: Mapping[int, tuple[Matrix, Poly]], *, held: bool
    ) -> list[dict[str, Any]]:
        model, body, draw = self.model, self.model.body, self.model.draw
        n, letters = range(body.dim), body.axes
        found: list[dict[str, Any]] = []
        sides = body.sides()
        straight = body.turns is None
        tractions: dict[str, list[Poly]] = {}
        loaded = None
        if self.pressure is not None:
            loaded = sides[-1].name  # the level of the pressure
        holders: dict[int, list[Side]] = {a: [] for a in n}
        for side in sides:
            normal = body.normal(side)
            stress = stresses[side.region][0]
            traction = [sum((stress[a][b] * normal[b] for b in n), Poly()) for a in n]
            tractions[side.name] = traction
            kinds = ("fixed", "traction", "roller", "pressure")
            what = draw.choice(f"solid on {side.name}", kinds, (3, 3, 1, 1))
            if not held or side.name == loaded:
                what = "traction"
            elif side is sides[0]:
                what = "fixed"
            if what in ("roller", "pressure") and (not straight or body.dim == 1):
                what = "traction"
            where: dict[str, Any] = {"boundaries": [side.name]}
            move = {
                f"displacement_{letters[a]}": model.value(self.values[side.region][a], "m")
                for a in n
            }
            loads = {f"traction_{letters[a]}": model.value(traction[a], "Pa") for a in n}
            across = letters[side.axis]
            for a in n:
                if what == "fixed" or what == ("roller" if a == side.axis else "pressure"):
                    holders[a].append(side)
            if what == "fixed":
                found.append({"type": "prescribed_displacement", **where, **move})
            elif what == "traction":
                found.append({"type": "traction", **where, **loads})
            elif what == "roller":
                name = f"displacement_{across}"
                found.append({"type": "prescribed_displacement", **where, name: move.pop(name)})
                loads.pop(f"traction_{across}")
                found.append({"type": "traction", **where, **loads})
            else:
                move.pop(f"displacement_{across}")
                found.append({"type": "prescribed_displacement", **where, **move})
                push = traction[side.axis] * -float(side.sign)
                found.append({"type": "pressure", **where, "pressure": model.value(push, "Pa")})
        if body.hole:
            for i in body.active:
                move = {
                    f"displacement_{letters[a]}": model.value(self.values[i][a], "m") for a in n
                }
                where = {"boundaries": [f"hole{i}"]}
                found.append({"type": "prescribed_displacement", **where, **move})
        if held and not body.hole:
            self._reactions(holders, tractions)
        return found

    def _reactions(
        self, holders: Mapping[int, list[Side]], tractions: Mapping[str, list[Poly]]
    ) -> None:
        """Keep the sum of the forces of the supports, which share those of their corners."""
        model, body = self.model, self.model.body
        area = body.length ** (body.dim - 1 + body.round)
        for a, letter in enumerate(body.axes):
            held = holders[a]
            if not held or (body.round and a == 0):
                continue

            def force(time: float, a: int = a, held: Sequence[Side] = held) -> float:
                return math.fsum(body.integral(s, tractions[s.name][a], time) for s in held)

            size = max(self.young.values()) * self.size / body.length * area
            names = tuple(s.name for s in held)
            model.flows.append(Flow("solid", f"reaction_force_{letter}", names, force, size))


class Stretched:
    """A hyperelastic solid whose displacement is linear, so that its stress is uniform."""

    def __init__(self, model: Model) -> None:
        """Draw the material and the gradient of the displacement."""
        self.model = model
        draw, body = model.draw, model.body
        self.law = draw.choice("law", ("neo_hookean", "saint_venant_kirchhoff"))
        self.plane_stress = body.space == "2d" and draw.chance("plane stress", 0.4)
        self.young = draw.size("Young's modulus", 1e5, 2e11)
        self.poisson = draw.choice("Poisson's ratio", (0.3, 0.0, 0.45))
        self.degree = draw.choice("solid degree", (1, 2))
        largest = draw.choice("stretch", (0.02, 0.01, 0.04))
        n = range(body.dim)
        self.slopes = [
            [largest * draw.choice(f"stretch {a}{b}", (1.0, 0.0, -0.7)) for b in n] for a in n
        ]
        if body.round:
            self.slopes[0][1] = self.slopes[1][0] = 0.0

    def nominal(self) -> list[list[float]]:
        """Return the first Piola-Kirchhoff stress, in the plane of the model in two dimensions."""
        n = range(3)
        shear = self.young / (2 * (1 + self.poisson))
        lame = self.young * self.poisson / ((1 + self.poisson) * (1 - 2 * self.poisson))
        size = self.model.body.dim
        f = [
            [float(a == b) + (self.slopes[a][b] if a < size and b < size else 0.0) for b in n]
            for a in n
        ]
        if self.model.body.round:
            f[2][2] = f[0][0]  # the hoop stretch
        if self.plane_stress:
            f[2][2] = self._thickness(f, lame, shear)
        inverse, jacobian = _inverse(f)
        if self.law == "neo_hookean":
            volume = lame * math.log(jacobian)
            return [
                [shear * (f[a][b] - inverse[b][a]) + volume * inverse[b][a] for b in n] for a in n
            ]
        green = [[(sum(f[k][a] * f[k][b] for k in n) - float(a == b)) / 2 for b in n] for a in n]
        trace = lame * sum(green[a][a] for a in n)
        second = [[2 * shear * green[a][b] + (trace if a == b else 0.0) for b in n] for a in n]
        return _times(f, second)

    def _thickness(self, f: list[list[float]], lame: float, shear: float) -> float:
        """Return the stretch of the thickness that leaves no stress across a plate."""
        area = f[0][0] * f[1][1] - f[0][1] * f[1][0]
        if self.law == "saint_venant_kirchhoff":
            trace = sum(f[a][b] ** 2 for a in (0, 1) for b in (0, 1))
            return math.sqrt(1 - lame / (lame + 2 * shear) * (trace - 2))
        low, high = 0.1, 10.0
        for _ in range(200):
            middle = (low + high) / 2
            if shear * (middle**2 - 1) + lame * math.log(area * middle) > 0:
                high = middle
            else:
                low = middle
        return (low + high) / 2

    def write(self) -> None:
        """Write the physics."""
        model, body, draw = self.model, self.model.body, self.model.draw
        n, letters = range(body.dim), body.axes
        zero = [0.0 if body.round and a == 0 else body.origin[a] for a in n]
        u = [sum(((Poly.variable(b) - zero[b]) * self.slopes[a][b] for b in n), Poly()) for a in n]
        stress = self.nominal()
        conditions: list[dict[str, Any]] = []
        area = body.length ** (body.dim - 1 + body.round)
        size = largest(model, {body.first: u}) or body.length * 0.01
        # A body that is pushed and held by one side only may also settle bent: two solutions.
        pushed = any(stress[a][a] < sum(abs(stress[a][b]) for b in range(3) if b != a) for a in n)
        fixed: list[tuple[Side, list[float]]] = []
        for side in body.sides():
            normal = body.normal(side)
            where: dict[str, Any] = {"boundaries": [side.name]}
            opposite = pushed and bool(fixed) and side.axis == fixed[0][0].axis
            if not fixed or draw.chance(f"solid on {side.name}", 0.3) or opposite:
                fixed.append((side, normal))
                move = {f"displacement_{letters[a]}": model.value(u[a], "m") for a in n}
                conditions.append({"type": "prescribed_displacement", **where, **move})
                continue
            pull = [sum(stress[a][b] * normal[b] for b in n) for a in n]
            loads = {f"traction_{letters[a]}": model.quantity(pull[a], "Pa") for a in n}
            conditions.append({"type": "traction", **where, **loads})
        if body.hole:
            move = {f"displacement_{letters[a]}": model.value(u[a], "m") for a in n}
            where = {"boundaries": [f"hole{body.first}"]}
            conditions.append({"type": "prescribed_displacement", **where, **move})
        else:
            for a in n if not body.round else (1,):

                def force(time: float, a: int = a) -> float:
                    pulls = [
                        (side, Poly.of(sum(stress[a][b] * normal[b] for b in n)))
                        for side, normal in fixed
                    ]
                    return math.fsum(body.integral(side, pull, time) for side, pull in pulls)

                name = f"reaction_force_{letters[a]}"
                names = tuple(side.name for side, _ in fixed)
                model.flows.append(Flow("solid", name, names, force, self.young * area * 0.01))
        name = "solid_mechanics_plane_stress" if self.plane_stress else "solid_mechanics"
        entry: dict[str, Any] = {"type": name, "options": {"material_model": self.law}}
        entry["discretization"] = {"degree": self.degree}
        entry["boundary_conditions"] = conditions
        entry["sources"] = []
        if body.round:
            # The hoop stress and the radial one balance where they are the same: here they are.
            entry.pop("sources")
        model.physics["solid"] = entry
        model.materials[body.first] = {
            "youngs_modulus": model.quantity(self.young, "Pa"),
            "poissons_ratio": self.poisson,
        }
        for a, letter in enumerate(letters):
            known = (f"displacement_{letter}", "displacement", a, "m", self.degree)
            model.add_field(Known("solid", *known, {body.first: u[a]}, size))


def _inverse(m: list[list[float]]) -> tuple[list[list[float]], float]:
    def minor(a: int, b: int) -> float:
        i, j = (k for k in range(3) if k != a)
        p, q = (k for k in range(3) if k != b)
        return float((-1) ** (a + b) * (m[i][p] * m[j][q] - m[i][q] * m[j][p]))

    jacobian = sum(m[0][b] * minor(0, b) for b in range(3))
    return [[minor(b, a) / jacobian for b in range(3)] for a in range(3)], jacobian


class Stream:
    """A laminar flow: its velocity and pressure first, then the force that gives them."""

    def __init__(self, model: Model) -> None:
        """Draw the velocity, of degree 2, and the pressure, of degree 1."""
        self.model = model
        draw, body = model.draw, model.body
        self.degree = 2 if body.dim == 3 else draw.choice("flow degree", (2, 3), (4, 1))
        self.density = draw.size("fluid density", 1.0, 1e4)
        self.viscosity = draw.size("viscosity", 1e-5, 10.0)
        self.inertia = not draw.chance("Stokes flow", 0.25)
        reynolds = draw.size("Reynolds", 0.01, 20.0)
        self.size = float(f"{reynolds * self.viscosity / (self.density * body.length):.3g}")
        self.straight = body.turns is None and not body.hole and draw.chance("channel", 0.4)
        if self.straight:
            along = body.dim - 1 if body.round else 0
            across = Poly.variable(0 if body.round else 1)
            first = 0.0 if body.round else body.origin[1]
            s = (across - first) * (1 / body.length)
            profile = 1.5 - s**2 * draw.choice("channel bend", (1.0, 0.0, 0.5))
            velocity = [profile if a == along else Poly() for a in range(body.dim)]
        else:
            velocity = solenoidal(model, "flow")
        time = Poly.of(1.0)
        if model.span:
            time = (
                Poly.variable(TIME) * (draw.choice("flow in time", (1.0, 0.0, -0.5)) / model.span)
                + 1.0
            )
        found = largest(model, {body.first: [v * time for v in velocity]}) or 1.0
        self.velocity = [v * time * (self.size / found) for v in velocity]
        stress = max(self.viscosity * self.size / body.length, self.density * self.size**2)
        # In time, but for the corner, where the pressure is a constant.
        level = draw.choice("pressure level", (0.0, 1.0, 5.0))
        corner = body.to_global([low for low, _ in body.box(0)])
        slope = Poly()
        for a in range(body.dim):
            part = draw.choice(f"pressure slope {a}", (1.0, 0.0, -0.5))
            if self.straight and a != along:
                part = 0.0
            slope = slope + (Poly.variable(a) - corner[a]) * (part / body.length)
        self.pressure = (slope * time + level) * stress
        self.stress = max(stress, largest(model, {body.first: [self.pressure]}))
        self.along = along if self.straight else 0
        self.extra: list[tuple[Scalar, float]] = []

    def write(self) -> None:
        """Write the physics."""
        model, body, draw = self.model, self.model.body, self.model.draw
        n, letters, u = range(body.dim), body.axes, self.velocity
        properties = model.materials.setdefault(body.first, {})
        written = model.materials[body.first].get("density")
        properties["density"] = written or model.quantity(self.density, "kg/m^3")
        properties["dynamic_viscosity"] = model.quantity(self.viscosity, "Pa*s")
        force: dict[str, Any] = {}
        for a in n:
            total = self.pressure.diff(a) + u[a].diff(TIME) * self.density
            shear = [(u[a].diff(b) + u[b].diff(a)) * self.viscosity for b in n]
            total = total - divergence(body, shear)
            if body.round and a == 0:
                total = total + u[0].over(0).over(0) * (2 * self.viscosity)
            if self.inertia:
                total = total + sum((u[b] * u[a].diff(b) for b in n), Poly()) * self.density
            extra = ""
            if a == n[-1]:
                name, size = model.unit("N/m^3")
                for other, rate in self.extra:
                    unit, scale = model.unit(other.kind.unit)
                    solution = model.text(other.values[body.first], other.kind.unit)
                    extra += f" + {rate * scale / size!r}[{name}]"
                    extra += f"*({other.name} - ({solution}))/1[{unit}]"
            if total.terms or extra:
                force[f"force_density_{letters[a]}"] = model.value(total, "N/m^3", extra)
        conditions: list[dict[str, Any]] = []
        sides = body.sides()
        speed = {f"velocity_{letters[a]}": model.value(u[a], "m/s") for a in n if u[a].terms}
        left_open = False
        for side in sides:
            where: dict[str, Any] = {"boundaries": [side.name]}
            if self.straight and side.axis == self.along and side.sign > 0:
                # A developed flow leaves with the pressure of the section.
                end = body.to_global([high for _, high in body.box(0)])[self.along]
                outer = self.pressure.at({self.along: end})
                conditions.append(
                    {"type": "outlet", **where, "pressure": model.value(outer, "Pa")}
                )
                left_open = True
            elif self.straight and side.axis != self.along and self._still(side) == "symmetry":
                kind = draw.choice(f"flow on {side.name}", ("symmetry", "slip"))
                conditions.append({"type": kind, **where})
            elif draw.chance(f"wall on {side.name}", 0.3):
                moving = {f"wall_{k}": v for k, v in speed.items()}
                conditions.append({"type": "wall", **where, **moving})
            else:
                conditions.append({"type": "inlet_velocity", **where, **speed})
        if body.hole:
            conditions.append(
                {"type": "inlet_velocity", "boundaries": [f"hole{body.first}"], **speed}
            )
        if not left_open:
            corner = body.to_global([low for low, _ in body.box(0)])
            point: dict[str, Any] = {"type": "pressure_point", "boundaries": [sides[0].name]}
            point |= {
                f"point_{a}": model.quantity(c, "m") for a, c in zip(letters, corner, strict=True)
            }
            value = self.pressure(corner)
            conditions.append(point | {"pressure": model.quantity(value, "Pa")})
        entry: dict[str, Any] = {"type": "laminar_flow"}
        if self.degree != 2 or draw.chance("flow degree written", 0.3):
            entry["discretization"] = {"degree": self.degree}
        if not self.inertia:
            entry["options"] = {"inertia": False}
        entry["boundary_conditions"] = conditions
        if force:
            entry["sources"] = [{"type": "body_force", "regions": [body.names[0]], **force}]
        if model.span:
            start = {f"velocity_{letters[a]}": model.value(u[a].at({TIME: 0.0}), "m/s") for a in n}
            entry["initial"] = start
        model.physics["flow"] = entry
        for a, letter in enumerate(letters):
            known = (f"velocity_{letter}", "velocity", a, "m/s", self.degree)
            model.add_field(Known("flow", *known, {body.first: u[a]}, self.size))
        values = {body.first: self.pressure}
        model.add_field(
            Known("flow", "pressure", "pressure", None, "Pa", self.degree - 1, values, self.stress)
        )

    def _still(self, side: Side) -> str:
        """Tell whether the velocity of a channel does not change across a side."""
        body = self.model.body
        slope = self.velocity[self.along].diff(side.axis)
        place = body.to_global([high if side.sign > 0 else low for low, high in body.box(0)])
        still = abs(slope(place, 0.0)) < 1e-9 * self.size / body.length
        return "symmetry" if still else "wall"


# ------------------------------------------------------------------------------ the families
def _span(model: Model, label: str) -> None:
    """Draw whether the step is transient, and its length from the diffusion of a physics."""
    draw, first = model.draw, model.body.first
    if not draw.chance("transient", 0.45):
        return
    kind = KINDS[label]
    rate = draw.size(f"{label} material", *kind.range)
    if label == "heat":
        density = draw.size(f"density {first}", 1.0, 1e4)
        rate /= density * draw.size(f"heat capacity {first}", 200.0, 5e3)
    elif label == "equation":
        rate /= draw.size("equation damping", 0.1, 10.0)
    elif not kind.stores:
        rate = model.body.length**2
    share = draw.size("span", 0.03, 10.0)
    model.span = float(f"{share * model.body.length**2 / rate:.3g}")


def _solver(model: Model, *, grouped: str = "no", schemes: Sequence[str] = ()) -> None:
    """Draw the settings of the step.

    ``grouped`` tells whether its physics read one another: ``no``, ``one way`` or ``both ways``.
    """
    draw, settings = model.draw, model.settings
    broken = any(known.broken for known in model.known)
    options = ["direct", "iterative"]
    stream = "flow" in model.physics
    if grouped == "both ways" and not broken and draw.chance("monolithic", 0.5):
        settings["coupling_strategy"] = "monolithic"
        if not stream:
            options.append("fieldsplit")
    elif grouped != "no":
        settings["coupling"] = {"tolerance": 1e-9, "max_iterations": 100}
        model.accepted = 1e-4
        if stream:
            options = ["direct"]
    linear = draw.choice("linear solver", options)
    if linear != "direct":
        settings["solver"] = {"linear_solver": linear}
        model.accepted = 1e-4
    if model.span:
        scheme = draw.choice("scheme", schemes or ("backward_euler", "crank_nicolson"))
        if scheme != "backward_euler":
            settings["scheme"] = scheme
        if draw.chance("adaptive steps", 0.2) and (grouped == "no" or scheme != "bdf2"):
            settings["adaptive"] = {"tolerance": 1e-3}


def scalar(draw: Draw) -> Model:
    """Write one physics with a scalar field."""
    label = draw.choice("physics", tuple(KINDS))
    model = Model(draw, Body(draw))
    _span(model, label)
    Scalar(model, label).write()
    _solver(model)
    return model


def group(draw: Draw) -> Model:
    """Write two or three scalar fields whose sources and properties read one another."""
    pairs = (
        "heat species",
        "heat electric",
        "species equation",
        "heat equation",
        "electric equation",
    )
    labels = draw.choice("physics", (*pairs, "heat species equation")).split()
    model = Model(draw, Body(draw, most=3))
    _span(model, labels[0])
    fields = [Scalar(model, label) for label in labels]
    reads: set[tuple[str, str]] = set()
    for a, b in product(fields, fields):
        if a is b:
            continue
        name = f"{b.label} reads {a.label}"
        if b.kind.reads and draw.chance(f"{name} in its source", 0.7):
            a.read_by(b, kind="source")
            reads.add((b.label, a.label))
        if a.plain and b.plain and draw.chance(f"{name} in its property", 0.4):
            a.read_by(b, kind="property")
            reads.add((b.label, a.label))
    both = any((b, a) in reads for a, b in reads)
    for each in fields:
        # Fields that read one another and that little holds may have more than one solution.
        each.cyclic = both
        each.write()
    _solver(model, grouped="both ways" if both else "one way" if reads else "no")
    return model


def joule(draw: Draw) -> Model:
    """Write a current that heats, whose conductivity may follow the temperature."""
    model = Model(draw, Body(draw, most=3))
    _span(model, "heat")
    heat = Scalar(model, "heat")
    electric = Scalar(model, "electric", contacts=False)
    duty = draw.choice("duty factor", (1.0, 0.25))
    # A current whose heat suits the temperature.
    largest = max(max(k) for k in electric.principal.values())
    electric.resize(
        math.sqrt(heat.rate * draw.size("heating", 0.01, 3.0) / largest) * model.body.length
    )
    follows = heat.plain and draw.chance("conductivity of the temperature", 0.6)
    if follows:
        heat.read_by(electric, kind="property")
    electric.write()
    n = range(model.body.dim)
    for i in model.body.active:
        slopes = [electric.values[i].diff(a) for a in n]
        heat.power[i] = sum((electric.conducted[i][a] * slopes[a] for a in n), Poly()) * duty
    heat.write()
    entry: dict[str, Any] = {"type": "joule_heating"}
    entry["physics"] = {"electric": "electric", "heat": "heat"}
    if duty != 1:
        entry["duty_factor"] = duty
    model.couplings["joule"] = entry
    _solver(model, grouped="both ways" if follows else "one way")
    return model


def solid(draw: Draw) -> Model:
    """Write a linear elastic solid in equilibrium."""
    mixed = draw.chance("mixed form", 0.25)
    model = Model(draw, Body(draw, spaces=tuple(AXES)[1:], most=1 if mixed else 4))
    Solid(model, mixed=mixed).write()
    _solver(model)
    if mixed or "elastic_interface" in str(model.physics):
        model.settings.pop("solver", None)
    return model


def flight(draw: Draw) -> Model:
    """Write a strained solid that nothing holds, pushed by a uniform force: inertia."""
    mixed = draw.chance("mixed form", 0.2)
    model = Model(draw, Body(draw, spaces=tuple(AXES)[1:], most=1 if mixed else 3, holes=False))
    young = draw.size("Young's modulus", 1e5, 2e11)
    wave = math.sqrt(young / draw.size("density", 1e2, 1e4))
    model.span = float(f"{draw.size('span', 0.3, 30.0) * model.body.length / wave:.3g}")
    moving = Solid(model, mixed=mixed, springs=False)
    moving.write(moving=True)
    _solver(model)
    model.settings.pop("scheme", None)
    if mixed:
        model.settings.pop("solver", None)
    radius = draw.choice("spectral radius", (None, 1.0, 0.5, 0.0))
    if radius is not None and not (mixed and radius == 1.0):
        model.settings["spectral_radius"] = radius
    return model


def thermal_stress(draw: Draw) -> Model:
    """Write a solid strained by the temperature that another physics solves."""
    mixed = draw.chance("mixed form", 0.15)
    model = Model(draw, Body(draw, spaces=tuple(AXES)[1:], most=1 if mixed else 3, rings=False))
    layered = len(model.body.active) > 1
    heat = Scalar(model, "heat", degree=1, along=True, contacts=not layered)
    strained = Solid(model, mixed=mixed, heat=heat, springs=False)
    strained.write()
    heat.write()
    entry: dict[str, Any] = {"type": "thermal_expansion"}
    entry["physics"] = {"heat": "heat", "solid": "solid"}
    entry["reference_temperature"] = model.quantity(strained.free, "K")
    model.couplings["expansion"] = entry
    _solver(model, grouped="one way")
    if mixed:
        model.settings.pop("solver", None)
    return model


def flow(draw: Draw) -> Model:
    """Write a laminar flow, alone or with heat or a species that may push it back."""
    model = Model(draw, Body(draw, spaces=tuple(AXES)[1:], most=1))
    first = draw.size("viscosity", 1e-5, 10.0) / draw.size("fluid density", 1.0, 1e4)
    if draw.chance("transient", 0.35):
        share = draw.size("span", 0.03, 10.0)
        model.span = float(f"{share * model.body.length**2 / first:.3g}")
    stream = Stream(model)
    label = draw.choice("carried", ("nothing", "heat", "species"))
    if label != "nothing":
        scalar = Scalar(model, label, suits=stream)
        scalar.flow = stream.velocity
        if draw.chance("pushes the flow", 0.5):
            stream.extra.append(
                (scalar, 0.3 * stream.viscosity * stream.size / model.body.length**2 / scalar.size)
            )
        scalar.write()
    stream.write()
    grouped = "no" if label == "nothing" else "both ways" if stream.extra else "one way"
    _solver(model, grouped=grouped, schemes=("backward_euler", "bdf2"))
    return model


def finite(draw: Draw) -> Model:
    """Write a hyperelastic solid with a uniform, finite strain."""
    model = Model(draw, Body(draw, spaces=tuple(AXES)[1:], most=1))
    Stretched(model).write()
    _solver(model)
    return model


FAMILIES: dict[str, Callable[[Draw], Model]] = {
    "scalar": scalar,
    "group": group,
    "joule": joule,
    "solid": solid,
    "flight": flight,
    "thermal_stress": thermal_stress,
    "flow": flow,
    "finite": finite,
}


# ------------------------------------------------------------------------------ the check
@dataclass(frozen=True)
class Case:
    """A random model; ``without`` names the choices that take their simplest value."""

    family: str
    seed: int
    without: tuple[str, ...] = ()

    def model(self, *, finer: int = 1, tight: bool = False, started: bool = False) -> Model:
        """Draw the model."""
        model = FAMILIES[self.family](Draw(self.family, self.seed, self.without))
        model.finer, model.tight, model.started = finer, tight, started
        return model

    def text(self) -> str:
        """Return the model file."""
        return model_text(self.model())


def model_text(model: Model) -> str:
    """Return the file of a model."""
    import yaml

    said = json.loads(json.dumps(model.document()))  # no anchors for what is written twice
    return str(yaml.safe_dump(said, sort_keys=False, width=10**6, allow_unicode=True))


@dataclass(frozen=True)
class Verdict:
    """How a case ended: ``ok``, ``stopped`` (with a reason), ``warned`` or one of ``REPORTED``."""

    kind: str
    detail: str = ""
    error: float = 0.0
    """The largest one, as a part of what is accepted."""

    @property
    def mark(self) -> str:
        """The same for two findings that look alike, without the numbers."""
        return f"{self.kind}: {re.sub(r'[-+0-9.]+(e[-+]?[0-9]+)?', '#', self.detail)[:160]}"


def differences(model: Model, folder: Path) -> list[tuple[float, str]]:
    """Compare the results of a run with the solution, the largest difference first."""
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    found: list[tuple[float, str]] = []

    def compare(what: str, value: float, right: float, size: float, part: float) -> None:
        error = abs(value - right) / (part * size + ROUNDING * abs(right))
        said = f"{what}: {value!r}, and it should be {right!r}"
        found.append((error if math.isfinite(error) else math.inf, said))

    body = model.body
    fields = {
        name: (k, i)
        for k in model.known
        for i in body.active
        if (name := f"error_{k.physics}_{k.name}_{i}")
        in model.document()["output"]["region_integrals"]
    }
    with_largest = {}
    for known, i in fields.values():
        corners = [body.to_global(p) for p in product(*map(_ends, body.box(i)))]
        with_largest[known.physics, known.name, i] = max(
            abs(known.values[i](p, t)) for p in corners for t in (0.0, model.span)
        )
    for row in manifest.get("region_quantities", ()):
        if row["name"] in fields and row["region"]:
            known, i = fields.pop(row["name"])
            size = known.size * model.accepted
            size += ROUNDING * with_largest[known.physics, known.name, i]
            said = f"largest error of {known.name} of {known.physics} in {body.names[i]}"
            error = float(row["value"]) / size
            found.append(
                (error if math.isfinite(error) else math.inf, f"{said}: {row['value']:.3g}")
            )
    if fields:
        found.append((math.inf, f"no result for {sorted(fields)[0]}"))
    found += _probe_differences(model, manifest, compare)
    for flow in model.flows:
        rows = [
            r
            for r in manifest.get("boundary_quantities", ())
            if (r["physics"], r["name"]) == (flow.physics, flow.quantity)
            and not r.get("from")
            and (not flow.sides or r["boundary"] in flow.sides)
        ]
        if len({r["boundary"] for r in rows}) < len(flow.sides):
            continue  # a face without a name in this physics
        if rows:
            # Crank-Nicolson gives the mean of the two ends of a step, at its middle.
            time = float(rows[0].get("time", model.span))
            half = model.span - time
            right = (flow.value(time - half) + flow.value(time + half)) / 2
            total = math.fsum(float(r["value"]) for r in rows)
            what = f"{flow.quantity} of {flow.physics} through {', '.join(flow.sides) or 'all'}"
            size = max(flow.size, abs(right), *(abs(float(r["value"])) for r in rows))
            compare(what, total, right, size, model.accepted * FLOW_FACTOR)
    return sorted(found, reverse=True)


def _probe_differences(
    model: Model, manifest: Mapping[str, Any], compare: Callable[..., None]
) -> list[tuple[float, str]]:
    places = {
        f"at{i}_{k}": (i, model.body.to_global(place))
        for i in model.body.active
        for k, place in enumerate(model.body.points(model.draw, i))
    }
    files = {(p["physics"], p["field"]): p["file"] for p in manifest.get("probes", ())}
    missing = []
    for known in (*model.known, *model.derived):
        file = files.get((known.physics, known.field))
        if file is None:
            missing.append((math.inf, f"no probes of {known.field} of {known.physics}"))
            continue
        with Path(file).open(encoding="utf-8", newline="") as rows:
            for row in csv.DictReader(rows):
                columns = [
                    c for c in row if re.match(rf"{re.escape(known.field)}(_[xyzr]|\[\d\])? \[", c)
                ]
                region, point = places[row["probe"]]
                instant = float(row["time [s]"])
                if model.span and instant == 0 and known.field == "pressure":
                    continue  # that of a very short step after it
                compare(
                    f"{known.name} of {known.physics} at {row['probe']}, {instant:g} s",
                    float(row[columns[known.component or 0]]),
                    known.values[region](point, instant),
                    known.size,
                    model.accepted * (1.0 if known in model.known else FLOW_FACTOR),
                )
    return missing


def _solve(model: Model, folder: Path) -> Verdict:
    """Run a model and compare its results."""
    from omphys.interfaces.api import run

    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    file = folder / "model.yaml"
    file.write_text(model_text(model), encoding="utf-8")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        report = run(file, folder / "results")
    if not report.validation.ok:
        return Verdict("refused", str(report.problems[0]).replace(f"{file}:", ""))
    if not report.ok:
        return Verdict("stopped", str(report.problems[0]).replace(f"{file}:", ""))
    found = differences(model, folder / "results")
    error, said = found[0]
    manifest = json.loads((folder / "results" / "manifest.json").read_text(encoding="utf-8"))
    notes = [str(n) for n in (*manifest["engine"].get("notes", ()), *manifest.get("warnings", ()))]
    told = "".join(f"\n    the run said: {n[:300]}" for n in notes)
    return Verdict("ok" if error <= 1 else "wrong", said + told if error > 1 else "", error)


def check(case: Case, folder: Path) -> Verdict:
    """Solve a case; where it is wrong, see whether a finer mesh or tight solvers mend it."""
    try:
        model = case.model()
    except Exception as error:  # noqa: BLE001 (a fault of this script, to be seen)
        lines = traceback.format_exc().splitlines()
        return Verdict(
            "generator", f"{type(error).__name__}: {error}\n    " + "\n    ".join(lines[-5:])
        )
    try:
        verdict = _solve(model, folder / "first")
        if verdict.kind != "wrong":
            return verdict
        if any(said in verdict.detail for said in WARNED):
            return replace(verdict, kind="warned")
        again = {
            "start": ("from the solution itself", 30, {"started": True}),
            "tolerance": ("with tighter solvers", 30, {"tight": True}),
            "mesh": ("with half the cells and steps", 3, {"finer": 2}),
        }
        if not model.starts:
            del again["start"]
        for kind, (how, times, changes) in again.items():
            second = _solve(case.model(**changes), folder / kind)
            if second.kind == "ok" or (
                second.kind == "wrong" and second.error < verdict.error / times
            ):
                text = f"{verdict.detail}\n    {how} the error falls from "
                text += f"{verdict.error:.3g} to {second.error:.3g} times the accepted one"
                return Verdict(kind, text, verdict.error)
        return verdict
    except Exception as error:  # noqa: BLE001 (this is what is looked for)
        frames = traceback.extract_tb(error.__traceback__)[-4:]
        where = " > ".join(f"{Path(f.filename).name}:{f.lineno}" for f in frames)
        return Verdict("exception", f"{type(error).__name__}: {error}\n    {where}")


# ------------------------------------------------------------------------------ the process
def _quick_compiler() -> None:
    """Have cffi call the C compiler itself: setuptools takes longer than the compiler."""
    from cffi import ffiplatform

    compiler = shlex.split(os.environ.get("CC") or sysconfig.get_config_var("CC") or "cc")

    def compiled(folder: str, extension: Any, *_: Any, **__: Any) -> str:
        suffix = sysconfig.get_config_var("EXT_SUFFIX")
        library = Path(folder) / f"{extension.name.rpartition('.')[2]}{suffix}"
        folders = [*extension.include_dirs, sysconfig.get_path("include")]
        options = ["-shared", "-fPIC", "-w", *extension.extra_compile_args]
        command = [*compiler, *options, *(f"-I{f}" for f in folders), *extension.sources]
        subprocess.run([*command, "-o", str(library)], check=True)
        return str(library)

    ffiplatform.compile = compiled


def _work(folder: Path) -> None:
    """Check in a folder the cases that come, one a line."""
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)  # what the libraries print goes elsewhere
    _quick_compiler()
    print("ready", file=out, flush=True)
    for line in sys.stdin:
        asked = json.loads(line)
        case = Case(asked["family"], asked["seed"], tuple(asked["without"]))
        print(json.dumps(asdict(check(case, folder))), file=out, flush=True)


class Worker:
    """The process of the cases: a crash or a run without end stops it and not the others."""

    def __init__(self, log: TextIO | None = None) -> None:
        self._process: subprocess.Popen[str] | None = None
        self._done = 0
        self._log = log
        self._folder = Path(tempfile.mkdtemp(prefix="omphys-random-"))

    def __enter__(self) -> Worker:
        """Give the process, not started yet."""
        return self

    def __exit__(self, *_: object) -> None:
        """Stop the process and remove its folder."""
        self.stop()
        shutil.rmtree(self._folder, ignore_errors=True)

    def stop(self) -> None:
        """Stop the process."""
        if self._process is not None:
            self._process.kill()
            self._process.wait()
        self._process = None

    def _line(self, seconds: float) -> str | None:
        assert self._process is not None and self._process.stdout is not None
        ready, _, _ = select.select([self._process.stdout], [], [], seconds)
        return self._process.stdout.readline() if ready else None

    def _start(self) -> subprocess.Popen[str]:
        # The forms of a case are compiled for it alone: without optimisation this takes a fifth.
        options = self._folder / "config" / "dolfinx" / "dolfinx_jit_options.json"
        options.parent.mkdir(parents=True, exist_ok=True)
        options.write_text('{"cffi_extra_compile_args": ["-O0"]}', encoding="utf-8")
        # A cache of its own: a form half compiled when a process is stopped would hold the next.
        cache = Path(tempfile.mkdtemp(prefix="cache", dir=self._folder))
        folders = {"XDG_CONFIG_HOME": str(self._folder / "config"), "XDG_CACHE_HOME": str(cache)}
        self._process = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--work", str(self._folder / "runs")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._log or subprocess.DEVNULL,
            encoding="utf-8",
            env=os.environ | folders,
        )
        self._done = 0
        if self._line(180.0) != "ready\n":
            raise RuntimeError("the process of the cases did not start")
        return self._process

    def check(self, case: Case) -> Verdict:
        """Check a case within the limit of time."""
        if self._done >= CASES_OF_A_PROCESS:
            self.stop()
        process = self._process or self._start()
        assert process.stdin is not None
        process.stdin.write(json.dumps(asdict(case)) + "\n")
        process.stdin.flush()
        self._done += 1
        answer = self._line(SECONDS)
        if not answer:
            self.stop()
            what = "the process ended by itself" if answer == "" else f"more than {SECONDS:g} s"
            return Verdict("limits", what)
        return Verdict(**json.loads(answer))


# ------------------------------------------------------------------------------ the report
def reduced(case: Case, verdict: Verdict, worker: Worker) -> tuple[Case, Verdict]:
    """Give choices their simplest value, one at a time, while the finding stays."""
    changed = True
    while changed:
        changed = False
        for name in list(case.model().draw.taken):
            fewer = Case(case.family, case.seed, (*case.without, name))
            try:
                if name not in case.model().draw.taken:
                    continue
            except Exception:  # noqa: BLE001
                return case, verdict
            other = worker.check(fewer)
            if other.kind == verdict.kind:
                case, verdict, changed = fewer, other, True
    return case, verdict


def described(case: Case, verdict: Verdict) -> str:
    """Return a finding with the command that repeats it and its model."""
    try:
        left = case.model().draw.taken
        text = case.text()
    except Exception:  # noqa: BLE001
        left, text = {}, ""
    without = "".join(f" --without {name!r}" for name in case.without)
    lines = "\n    ".join(line[:400] for line in text.splitlines())
    return (
        f"{verdict.kind}: {verdict.detail}\n"
        f"  {verdict.error:.3g} times the accepted error\n"
        f"  python scripts/random_solutions.py --repeat {case.family} {case.seed}{without}\n"
        f"  choices: {left}\n    {lines}"
    )


def cases(seed: int, count: int | None = None, families: Sequence[str] = ()) -> Iterator[Case]:
    """Give the cases from a seed, the families in turn."""
    names = list(families or FAMILIES)
    for number in range(count) if count is not None else integers():
        yield Case(names[number % len(names)], seed + number // len(names))


@dataclass
class Outcome:
    """What a run found."""

    ended: Counter[tuple[str, str]] = field(default_factory=Counter)
    """Cases by family and kind of end."""
    findings: list[str] = field(default_factory=list)
    stopped: Counter[str] = field(default_factory=Counter)
    """Reasons of the runs that stopped or warned, without the numbers."""
    worst: tuple[float, str] = (0.0, "")
    """Largest error among the right ones, as a part of the accepted one."""

    @property
    def count(self) -> int:
        """How many models were solved or tried."""
        return sum(self.ended.values())


def run(
    chosen: Iterable[Case],
    *,
    seconds: float | None = None,
    most: int = 20,
    reduce: bool = True,
    tell: Callable[[str], None] | None = None,
    log: TextIO | None = None,
) -> Outcome:
    """Check cases until they end, the time is over or ``most`` findings are made."""
    end = None if seconds is None else time.monotonic() + seconds
    outcome = Outcome()
    with Worker(log) as worker:
        for case in chosen:
            if (end is not None and time.monotonic() > end) or len(outcome.findings) >= most:
                break
            start = time.monotonic()
            verdict = worker.check(case)
            outcome.ended[case.family, verdict.kind] += 1
            if log is not None:
                took = time.monotonic() - start
                said = verdict.detail.partition("\n")[0][:200]
                line = (
                    f"{case.family} {case.seed}: {verdict.kind} {verdict.error:.2g} {took:.0f} s"
                )
                print(f"{line} {said}", file=log, flush=True)
            if verdict.kind in ("stopped", "warned"):
                outcome.stopped[verdict.mark] += 1
            elif verdict.kind == "ok":
                outcome.worst = max(outcome.worst, (verdict.error, f"{case.family} {case.seed}"))
            else:
                if reduce and verdict.kind not in ("limits", "generator"):
                    case, verdict = reduced(case, verdict, worker)
                outcome.findings.append(described(case, verdict))
                if tell is not None:
                    tell(outcome.findings[-1])
    return outcome


def main(arguments: Sequence[str] | None = None) -> int:
    """Run from the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--seed", type=int, help="the first seed (a new one if left out)")
    parser.add_argument("--cases", type=int, help="how many models")
    parser.add_argument("--minutes", type=float, help="for how long (10, without --cases)")
    parser.add_argument("--family", action="append", choices=list(FAMILIES), help="only these")
    parser.add_argument("--part", default="1/1", help="one part of the cases, as 1/2")
    parser.add_argument("--most", type=int, default=20, help="stop after so many findings")
    parser.add_argument("--as-found", action="store_true", help="do not reduce the findings")
    parser.add_argument("--log", type=Path, help="write a line for each case to this file")
    parser.add_argument("--repeat", nargs=2, metavar=("FAMILY", "SEED"), help="one model again")
    parser.add_argument("--without", action="append", default=[], help="simplify a choice")
    parser.add_argument("--keep", type=Path, help="with --repeat: write the model file here")
    parser.add_argument("--work", type=Path, help=argparse.SUPPRESS)
    asked = parser.parse_args(arguments)
    if asked.work is not None:
        _work(asked.work)
        return 0
    if asked.repeat is not None:
        case = Case(asked.repeat[0], int(asked.repeat[1]), tuple(asked.without))
        if asked.keep is not None:
            asked.keep.write_text(case.text(), encoding="utf-8")
        with Worker() as worker:
            verdict = worker.check(case)
        print(described(case, verdict) if verdict.kind in REPORTED else verdict)
        return int(verdict.kind in REPORTED)
    seed = asked.seed if asked.seed is not None else random.SystemRandom().randrange(10**9)
    minutes = asked.minutes if asked.minutes or asked.cases else 10.0
    part, parts = map(int, asked.part.split("/"))
    print(f"first seed: {seed}", flush=True)
    chosen = (
        case
        for number, case in enumerate(cases(seed, asked.cases, asked.family or ()))
        if number % parts == part - 1
    )
    log = asked.log.open("a", encoding="utf-8") if asked.log else None
    outcome = run(
        chosen,
        seconds=minutes and minutes * 60,
        most=asked.most,
        reduce=not asked.as_found,
        tell=lambda text: print(f"\n{text}", flush=True),
        log=log,
    )
    print(f"\n{outcome.count} models, {len(outcome.findings)} findings")
    for (family, kind), number in sorted(outcome.ended.items()):
        print(f"  {family:>14} {kind:<10} {number}")
    for reason, number in outcome.stopped.most_common():
        print(f"  {number} {reason}")
    error, where = outcome.worst
    print(f"largest error of a right one: {error:.2g} of the accepted ({where})")
    return int(bool(outcome.findings))


if __name__ == "__main__":
    sys.exit(main())
