"""Surface-to-surface radiation in the heat transfer domain (ADR 0022, §1 and §2).

A ``surface_to_surface`` boundary condition makes its boundaries grey, diffuse,
opaque surfaces of an **enclosure**: they exchange radiation with every other
surface of the same enclosure they see (view factors) and, when the condition
gives ``ambient_temperature``, with a black ambient through the part of the
hemisphere they do not see (open surfaces). A surface without
``ambient_temperature`` is **closed**: its view factors are rescaled to sum to
one, and the run stops if they sum to less than ``1 - closure_tolerance``.

This module holds what can be decided without the mesh:

- :class:`SurfaceToSurfaceSettings`, the block ``discretization.surface_to_surface``
  of the model file, read by :func:`read_settings`;
- :func:`enclosures`, which groups the radiating surfaces of a setup;
- :func:`surface_to_surface_rules`, the rules ``omphys validate`` checks;
- :func:`check_patch_count` and :func:`check_closure`, the messages of the checks
  that need the mesh and the view factors (run at the start of ``omphys run``).

Pure Python: the view factors themselves are in
``omphys_heat.infrastructure.radiation``.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import Enum

from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Finding, PhysicsSetup, SettingsError, Severity
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError
from omphys.domain.study import EigenStep, Step, Transient

CONDITION = Identifier("surface_to_surface")
"""Name of the boundary condition type (and of its ``discretization`` block)."""

RADIATION = Identifier("radiation")
"""Radiation to the ambient only; never on the same boundary as :data:`CONDITION`."""

DEFAULT_ENCLOSURE = Identifier("default")
"""Enclosure of the conditions that give no ``enclosure`` (one per physics)."""

VIEW_FACTOR_METHODS = ("auto", "unobstructed", "hybrid")
"""Accepted ``view_factors`` (the methods of the radiation infrastructure)."""

PLANNED_METHODS = ("hemicube",)
"""``view_factors`` named by ADR 0022 for later; refused with a clear message."""

IRRADIATION_STRATEGIES = ("exact", "lagged")
"""``irradiation``: ``exact`` updates the irradiation before every residual evaluation of
Newton's method, with the exact Jacobian (ADR 0022 option C, the default); ``lagged``
holds it during each Newton solve and iterates (option A, a fallback)."""

DEFAULT_RAYS = 16
DEFAULT_MAX_PATCHES = 20_000
DEFAULT_CLOSURE_TOLERANCE = 0.02

SOLVED_PATCHES = ("facets", "boundaries", "size")
"""Patch kinds ``omphys run`` solves: all of them since ADR 0022 PR 5."""


class PatchKind(Enum):
    """What a radiating patch is (ADR 0022 §1, answer 1).

    Attributes
    ----------
    FACETS
        One patch per boundary facet of the mesh (the default).
    BOUNDARIES
        One patch per named boundary: the lumped enclosure of textbooks.
    SIZE
        Facets agglomerated into patches of about ``patch_size``.
    """

    FACETS = "facets"
    BOUNDARIES = "boundaries"
    SIZE = "size"


@dataclass(frozen=True, slots=True)
class SurfaceToSurfaceSettings:
    """Numerical settings of surface-to-surface radiation (``discretization.surface_to_surface``).

    They set the resolution of the radiation, not the physics (ADR 0022 §1).

    Parameters
    ----------
    view_factors : str, optional
        One of :data:`VIEW_FACTOR_METHODS`; ``auto`` by default.
    rays : int, optional
        Rays per patch pair for the visibility (at least 1); 16 by default.
    patches : PatchKind, optional
        Facets (default), named boundaries or agglomerated patches.
    patch_size : Quantity or None, optional
        Target size of agglomerated patches (a positive length); given exactly
        when ``patches`` is :attr:`PatchKind.SIZE`.
    max_patches : int, optional
        Most patches per enclosure (at least 1); 20 000 by default. The run
        stops above it, with the memory the view factors would take.
    closure_tolerance : float, optional
        Largest fraction of the hemisphere a closed surface may leave
        uncovered (between 0 and 1, exclusive); 0.02 (the 98 % check).
    cache : bool, optional
        Whether view factors are cached and reused; ``True`` by default.
    cache_directory : str or None, optional
        Where the cache goes: ``None`` (default) for ``cache/`` in the results
        folder; otherwise a directory shared between runs and models
        (relative paths are taken from the model file's folder).
    irradiation : str, optional
        One of :data:`IRRADIATION_STRATEGIES`; ``exact`` by default.

    Raises
    ------
    SettingsError
        If a setting is out of range, with the key it is at.
    """

    view_factors: str = "auto"
    rays: int = DEFAULT_RAYS
    patches: PatchKind = PatchKind.FACETS
    patch_size: Quantity | None = None
    max_patches: int = DEFAULT_MAX_PATCHES
    closure_tolerance: float = DEFAULT_CLOSURE_TOLERANCE
    cache: bool = True
    cache_directory: str | None = None
    irradiation: str = "exact"

    def __post_init__(self) -> None:
        """Check the settings."""
        if self.irradiation not in IRRADIATION_STRATEGIES:
            msg = (
                f"irradiation must be {_choices(IRRADIATION_STRATEGIES)}, got {self.irradiation!r}"
            )
            raise SettingsError(msg, ("irradiation",))
        if self.view_factors in PLANNED_METHODS:
            msg = (
                f"view_factors: {self.view_factors} is not available yet (ADR 0022); use "
                f"{_choices(VIEW_FACTOR_METHODS)}"
            )
            raise SettingsError(msg, ("view_factors",))
        if self.view_factors not in VIEW_FACTOR_METHODS:
            msg = (
                f"view_factors must be {_choices(VIEW_FACTOR_METHODS)}, got {self.view_factors!r}"
            )
            raise SettingsError(msg, ("view_factors",))
        _whole(self.rays, "rays")
        _whole(self.max_patches, "max_patches")
        if (self.patches is PatchKind.SIZE) != (self.patch_size is not None):
            msg = "patches: a patch size is given exactly with {size: ...}"
            raise SettingsError(msg, ("patches",))
        if self.patch_size is not None:
            if not self.patch_size.has_dimension_of("m"):
                msg = f"patch size must be a length, such as '5 mm', got {self.patch_size}"
                raise SettingsError(msg, ("patches", "size"))
            if self.patch_size.si_value <= 0:
                msg = f"patch size must be positive, got {self.patch_size}"
                raise SettingsError(msg, ("patches", "size"))
        tolerance = self.closure_tolerance
        if isinstance(tolerance, bool) or not isinstance(tolerance, int | float):
            msg = f"closure_tolerance must be a number, such as 0.02, got {tolerance!r}"
            raise SettingsError(msg, ("closure_tolerance",))
        if not 0 < tolerance < 1:
            msg = f"closure_tolerance must be between 0 and 1 (e.g. 0.02), got {tolerance:g}"
            raise SettingsError(msg, ("closure_tolerance",))
        if self.cache_directory is not None and not self.cache:
            msg = "a cache directory is given with the cache turned off"
            raise SettingsError(msg, ("cache",))

    def describe(self) -> str:
        """One line for the validation summary."""
        if self.patches is PatchKind.SIZE:
            patches = f"patches of about {self.patch_size}"
        elif self.patches is PatchKind.BOUNDARIES:
            patches = "one patch per boundary"
        else:
            patches = "one patch per facet"
        rays = "" if self.view_factors == "unobstructed" else f" with {self.rays} rays"
        if not self.cache:
            cache = "no cache"
        elif self.cache_directory is None:
            cache = "cache next to the results"
        else:
            cache = f"cache in {self.cache_directory}"
        lagged = ", irradiation lagged" if self.irradiation == "lagged" else ""
        return (
            f"surface_to_surface: {patches} (at most {self.max_patches} per enclosure), "
            f"view factors {self.view_factors}{rays}, closed surfaces checked to "
            f"{1 - self.closure_tolerance:.0%}, {cache}{lagged}"
        )


SETTING_NAMES = (
    "view_factors",
    "rays",
    "patches",
    "max_patches",
    "closure_tolerance",
    "cache",
    "irradiation",
)
"""Keys of ``discretization.surface_to_surface``."""


def read_settings(raw: object) -> SurfaceToSurfaceSettings:
    """Read ``discretization.surface_to_surface`` as written in the model file.

    ``patches`` is ``facets``, ``boundaries`` or ``{size: 5 mm}``; ``cache`` is
    ``true``, ``false`` or ``{directory: path}``. An empty block keeps every default.

    Raises
    ------
    SettingsError
        With the key of the problem (e.g. ``("patches", "size")``).
    """
    if raw is None:
        return SurfaceToSurfaceSettings()
    if not isinstance(raw, Mapping):
        msg = f"expected a mapping of settings, such as {{patches: facets}}, got {raw!r}"
        raise SettingsError(msg)
    unknown = [str(key) for key in raw if key not in SETTING_NAMES]
    if unknown:
        msg = f"unknown setting {unknown[0]!r}; accepted: {', '.join(SETTING_NAMES)}"
        raise SettingsError(msg, (unknown[0],))
    given: dict[str, object] = {}
    for name in ("view_factors", "irradiation"):
        if name in raw:
            given[name] = _text(raw[name], name)
    for name in ("rays", "max_patches", "closure_tolerance"):
        if name in raw:
            given[name] = raw[name]
    if "patches" in raw:
        given["patches"], given["patch_size"] = _patches(raw["patches"])
    if "cache" in raw:
        given["cache"], given["cache_directory"] = _cache(raw["cache"])
    return SurfaceToSurfaceSettings(**given)  # type: ignore[arg-type]


def _choices(names: tuple[str, ...]) -> str:
    return ", ".join(names[:-1]) + f" or {names[-1]}"


def _whole(value: object, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{name} must be a whole number, got {value!r}"
        raise SettingsError(msg, (name,))
    if value < 1:
        msg = f"{name} must be at least 1, got {value}"
        raise SettingsError(msg, (name,))


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        msg = f"{name} must be a name, got {value!r}"
        raise SettingsError(msg, (name,))
    return value


def _patches(value: object) -> tuple[PatchKind, Quantity | None]:
    kinds = f"{PatchKind.FACETS.value}, {PatchKind.BOUNDARIES.value} or {{size: 5 mm}}"
    if isinstance(value, str):
        if value in (PatchKind.FACETS.value, PatchKind.BOUNDARIES.value):
            return PatchKind(value), None
        msg = f"patches must be {kinds}, got {value!r}"
        raise SettingsError(msg, ("patches",))
    if not isinstance(value, Mapping):
        msg = f"patches must be {kinds}, got {value!r}"
        raise SettingsError(msg, ("patches",))
    extra = [str(key) for key in value if key != "size"]
    if extra:
        msg = f"unknown key {extra[0]!r} in patches; the only key is size, e.g. {{size: 5 mm}}"
        raise SettingsError(msg, ("patches", extra[0]))
    if "size" not in value:
        msg = "patches needs a size, e.g. {size: 5 mm}"
        raise SettingsError(msg, ("patches",))
    size = value["size"]
    if not isinstance(size, str):
        msg = f"patch size must be a length with its unit, such as '5 mm', got {size!r}"
        raise SettingsError(msg, ("patches", "size"))
    try:
        return PatchKind.SIZE, Quantity.parse(size)
    except (UnitError, InvariantViolationError) as error:
        raise SettingsError(f"patch size: {error}", ("patches", "size")) from error


def _cache(value: object) -> tuple[bool, str | None]:
    if isinstance(value, bool):
        return value, None
    if not isinstance(value, Mapping):
        msg = f"cache must be true, false or {{directory: path}}, got {value!r}"
        raise SettingsError(msg, ("cache",))
    extra = [str(key) for key in value if key != "directory"]
    if extra:
        msg = f"unknown key {extra[0]!r} in cache; the only key is directory"
        raise SettingsError(msg, ("cache", extra[0]))
    directory = value.get("directory")
    if not isinstance(directory, str) or not directory.strip():
        msg = f"cache directory must be a path, got {directory!r}"
        raise SettingsError(msg, ("cache", "directory"))
    return True, directory


# --------------------------------------------------------------------------- enclosures


@dataclass(frozen=True, slots=True)
class RadiatingSurface:
    """A named boundary in an enclosure, with the data of its condition.

    Parameters
    ----------
    boundary : Identifier
        The boundary.
    emissivity : Quantity
        Dimensionless, in [0, 1].
    ambient_temperature : Quantity or None
        For an open surface, the black ambient it sees through the part of its
        hemisphere not covered by the enclosure (K); ``None`` for a closed one.
    condition : int
        Index of its condition in the setup's ``boundary_conditions``.
    """

    boundary: Identifier
    emissivity: Quantity
    ambient_temperature: Quantity | None
    condition: int

    @property
    def is_open(self) -> bool:
        """Whether the surface also sees the ambient."""
        return self.ambient_temperature is not None


@dataclass(frozen=True, slots=True)
class Enclosure:
    """Surfaces that can see each other (ADR 0022 §1); pairs across enclosures are never computed.

    Parameters
    ----------
    name : Identifier
        From ``enclosure``; :data:`DEFAULT_ENCLOSURE` when the conditions give none.
    surfaces : tuple of RadiatingSurface
        In the order of the model file; each boundary once.
    """

    name: Identifier
    surfaces: tuple[RadiatingSurface, ...]

    @property
    def closed(self) -> tuple[Identifier, ...]:
        """Boundaries whose view factors are rescaled to sum to one."""
        return tuple(s.boundary for s in self.surfaces if not s.is_open)

    @property
    def open(self) -> tuple[Identifier, ...]:
        """Boundaries that also see the ambient."""
        return tuple(s.boundary for s in self.surfaces if s.is_open)

    def describe(self) -> str:
        """One line for the validation summary, e.g. ``enclosure oven, 2 surfaces: ...``."""
        parts = []
        if self.closed:
            parts.append(f"closed: {', '.join(str(b) for b in self.closed)}")
        if self.open:
            parts.append(f"open to the ambient: {', '.join(str(b) for b in self.open)}")
        count = len(self.surfaces)
        return f"enclosure {self.name}, {count} surface{'s' if count > 1 else ''}: " + "; ".join(
            parts
        )


def enclosures(setup: PhysicsSetup) -> tuple[Enclosure, ...]:
    """Group the ``surface_to_surface`` boundaries of a setup by enclosure.

    Enclosures come in the order they first appear in ``boundary_conditions``.
    """
    groups: dict[Identifier, list[RadiatingSurface]] = {}
    for index, condition in enumerate(setup.boundary_conditions):
        if condition.type != CONDITION:
            continue
        p = condition.parameters
        name = p.identifier("enclosure") if "enclosure" in p else DEFAULT_ENCLOSURE
        ambient = p.get("ambient_temperature") if "ambient_temperature" in p else None
        groups.setdefault(name, []).extend(
            RadiatingSurface(boundary, p.get("emissivity"), ambient, index)
            for boundary in condition.boundaries
        )
    return tuple(Enclosure(name, tuple(surfaces)) for name, surfaces in groups.items())


# --------------------------------------------------------------------------- rules


def surface_to_surface_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Check the rules of ADR 0022 §2 that need more than one condition, or the space.

    - refused in 1D models (the two end points face away from each other);
    - never ``radiation`` and ``surface_to_surface`` on the same boundary
      (the exchange with the ambient would be counted twice);
    - an enclosure with a single surface is allowed (a concave surface sees
      itself), with a warning;
    - ``discretization.surface_to_surface`` without any such condition is
      ignored, with a warning;
    - notes: each enclosure with its surfaces, closed or open, and the settings.

    A boundary in two ``surface_to_surface`` conditions is refused by the setup
    (a condition type at most once per boundary); the parameters (emissivity in
    [0, 1], a temperature, a name) by their specifications.
    """
    settings = setup.discretization.section(CONDITION)
    indices = [i for i, bc in enumerate(setup.boundary_conditions) if bc.type == CONDITION]
    if not indices:
        if settings is not None:
            yield Finding(
                "discretization.surface_to_surface is given, but no boundary condition is "
                "surface_to_surface; the settings are ignored",
                ("discretization", str(CONDITION)),
                Severity.WARNING,
            )
        return
    if space is Space.LINE:
        for index in indices:
            yield Finding(
                "surface_to_surface is not available in 1D models: the two end points face "
                "away from each other (use radiation to the ambient instead)",
                ("boundary_conditions", index, "type"),
            )
        return
    yield from _double_counting(setup, indices)
    for enclosure in enclosures(setup):
        first = enclosure.surfaces[0].condition
        if len(enclosure.surfaces) == 1:
            condition = setup.boundary_conditions[first]
            key = "enclosure" if "enclosure" in condition.parameters else "boundaries"
            yield Finding(
                f"enclosure {enclosure.name} has a single surface, "
                f"{enclosure.surfaces[0].boundary}: it can only see itself (a concave "
                "surface); add the surfaces it faces to the same enclosure",
                ("boundary_conditions", first, key),
                Severity.WARNING,
            )
        yield Finding(enclosure.describe(), ("boundary_conditions", first), Severity.NOTE)
    described = settings if isinstance(settings, SurfaceToSurfaceSettings) else None
    yield Finding(
        (described or SurfaceToSurfaceSettings()).describe(),
        ("discretization", str(CONDITION)) if described else ("boundary_conditions", indices[0]),
        Severity.NOTE,
    )


def radiation_across_contacts(
    model: SimulationModel, setup: PhysicsSetup, step: Step
) -> Iterator[Finding]:
    """Refuse surface-to-surface radiation of a temperature that jumps (ADR 0020, ADR 0022).

    Its irradiation is a term of the whole boundary, which the system of the continuity groups
    does not take, in any step. The model calls it (``model_rules``), and the solver too.
    """
    del model, step
    if not (contacts := setup.breaking_conditions):
        return
    for index, condition in enumerate(setup.boundary_conditions):
        if condition.type == CONDITION:
            yield Finding(
                "surface_to_surface is not solved with a condition that breaks the temperature "
                f"on an interface ({', '.join(map(str, contacts))}) yet; leave that condition "
                "out, or mesh the layer it stands for (ADR 0020, ADR 0022)",
                ("physics", str(setup.label), "boundary_conditions", index, "type"),
            )
            return  # once, at the first


def radiation_in_a_group(
    model: SimulationModel, setup: PhysicsSetup, step: Step
) -> Iterator[Finding]:
    """Refuse surface-to-surface radiation of a temperature solved in a coupled group (ADR 0018).

    A group is several physics, or one that a coupling writes into or that reads a field solved
    on other regions (:meth:`~omphys.domain.model.SimulationModel.solved_coupled`). The model
    calls it (``model_rules``), and the solver too.
    """
    index = next((i for i, c in enumerate(setup.boundary_conditions) if c.type == CONDITION), None)
    if index is None or isinstance(step, EigenStep):
        return
    others = model.solved_with(setup.label, step)
    if others is None:
        return
    why = (
        f"the step solves it together with {', '.join(map(str, others))}"
        if others
        else "a coupling writes into it, or it reads a field solved on other regions"
    )
    yield Finding(
        f"surface_to_surface is not solved in a coupled group yet, and {why}; solve it in a "
        "step of its own, without a coupling: it may read the fields of earlier steps solved "
        "on the same regions (ADR 0018, ADR 0022)",
        ("physics", str(setup.label), "boundary_conditions", index, "type"),
    )


def radiation_limits(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse surface-to-surface radiation with what its view factors and update do not take.

    Second-order cells, ``mesh.adaptive``, a periodic constraint on the temperature, and a
    lagged irradiation in a transient step. The model calls it (``model_rules``), and the
    solver too.
    """
    index = next((i for i, c in enumerate(setup.boundary_conditions) if c.type == CONDITION), None)
    if index is None:
        return
    if model.mesh.geometric_order != 1:
        yield Finding(
            "surface_to_surface: the view factors are those of flat facets, so it needs straight "
            "cells (mesh.geometric_order: 1)",
            ("mesh", "geometric_order"),
        )
    if model.mesh.adaptive is not None:
        yield Finding(
            "mesh.adaptive does not support surface_to_surface yet; refine with mesh.refinements "
            "instead (ADR 0022, ADR 0062)",
            ("mesh", "adaptive"),
        )
    here = ("physics", str(setup.label))
    if constraints := model.constraints_of(setup.label):
        yield Finding(
            "surface_to_surface is not supported yet with the periodic constraint "
            f"{', '.join(str(c.name) for c in constraints)} (ADR 0022, ADR 0052)",
            (*here, "boundary_conditions", index, "type"),
        )
    settings = setup.discretization.section(CONDITION)
    if (
        isinstance(step, Transient)
        and isinstance(settings, SurfaceToSurfaceSettings)
        and settings.irradiation == "lagged"
    ):
        yield Finding(
            "surface_to_surface: the lagged irradiation is not available in transient steps (a "
            "lag over a time step loses stability and order); use the exact one (the default)",
            (*here, "discretization", str(CONDITION), "irradiation"),
        )


def _double_counting(setup: PhysicsSetup, indices: list[int]) -> Iterator[Finding]:
    radiating = {
        boundary
        for bc in setup.boundary_conditions
        if bc.type == RADIATION
        for boundary in bc.boundaries
    }
    for index in indices:
        for boundary in setup.boundary_conditions[index].boundaries:
            if boundary in radiating:
                yield Finding(
                    f"boundary {boundary} has both radiation and surface_to_surface, which "
                    "would count its radiation twice; remove radiation (give the "
                    "surface_to_surface condition ambient_temperature if it also sees the "
                    "outside)",
                    ("boundary_conditions", index, "boundaries"),
                )


# --------------------------------------------------------------------------- run-time checks


def check_patch_count(
    enclosure: Identifier, patches: int, settings: SurfaceToSurfaceSettings
) -> None:
    """Refuse an enclosure with more patches than ``max_patches`` (run time, ADR 0022 §2).

    Raises
    ------
    InvariantViolationError
        With the memory the dense view factors would take and how to reduce it.
    """
    if patches <= settings.max_patches:
        return
    gigabytes = 8 * patches**2 / 1e9
    msg = (
        f"enclosure {enclosure} has {patches} patches, more than the limit of "
        f"{settings.max_patches}: its view factors would take {gigabytes:.1f} GB "
        f"(8 bytes x {patches}^2) and time to match; group the facets into larger "
        "patches with discretization.surface_to_surface.patches: {size: ...} "
        "(e.g. {size: 5 mm}), use a coarser mesh on the radiating boundaries, or raise "
        "max_patches"
    )
    raise InvariantViolationError(msg)


def check_closure(
    surface: Identifier, enclosure: Identifier, row_sum: float, settings: SurfaceToSurfaceSettings
) -> None:
    """Refuse a closed surface whose view factors sum to less than ``1 - closure_tolerance``.

    Run time (ADR 0022 §2, answer 2): silently closing an open enclosure gives
    plausible wrong answers, so the message says how much is missing.

    Raises
    ------
    InvariantViolationError
        If ``row_sum < 1 - closure_tolerance``.
    """
    if row_sum >= 1 - settings.closure_tolerance:
        return
    msg = (
        f"surface {surface} of enclosure {enclosure} sees {1 - row_sum:.0%} of the outside, "
        f"more than the {settings.closure_tolerance:.0%} allowed for a closed surface; give "
        "its surface_to_surface condition ambient_temperature, or add the missing surfaces "
        "to the enclosure"
    )
    raise InvariantViolationError(msg)
