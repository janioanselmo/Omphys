"""What a run needs to know of a preCICE configuration file before it starts.

preCICE reads its own configuration and reports what is wrong in it, but it stops the
process when a name does not exist. The names, the end time and the initial data are
looked at here first, so that the message is Omphys's and says where to look. The file is
the user's own.
"""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from omphys.application.ports.simulation import SimulationError
from omphys.domain.cosimulation import IMPLICIT_EVENTS
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Finding, Severity
from omphys.domain.study import Transient
from omphys_cosim.domain import PreciceSettings

_PREFIX = re.compile(r"(</?[\w-]+):")
"""preCICE's tags (``<data:scalar ...>``) use a prefix that no namespace declares."""


SAME = 1e-9
"""Relative difference under which two lengths of time are the same."""


@dataclass(frozen=True, slots=True)
class PreciceConfiguration:
    """The part of a configuration that concerns one participant.

    Parameters
    ----------
    path : Path
        The file.
    sha256 : str
        Its SHA-256.
    max_time : float or None
        Shortest ``max-time`` of the coupling schemes with the participant, in s.
    max_iterations : int or None
        Fewest ``max-iterations`` of those schemes: preCICE accepts the window after them,
        converged or not.
    unset : tuple of str
        Data that the participant reads in the first window before anything was written,
        with an explicit scheme: they are zero there.
    problems : tuple of str
        Names of the model that the configuration does not have.
    implicit : bool
        Whether a scheme with the participant may repeat a time window.
    """

    path: Path
    sha256: str
    max_time: float | None = None
    max_iterations: int | None = None
    unset: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()
    implicit: bool = False


def _listing(names: Iterable[str]) -> str:
    return ", ".join(sorted(names)) or "none"


def read_configuration(path: Path, settings: PreciceSettings) -> PreciceConfiguration:
    """Read a preCICE configuration for a participant.

    Raises
    ------
    SimulationError
        If the file cannot be read or is not XML.
    """
    try:
        raw = path.read_bytes()
    except OSError as error:
        msg = f"cannot read the preCICE configuration {path}: {error.strerror}"
        raise SimulationError(msg) from error
    try:
        root = ET.fromstring(_PREFIX.sub(r"\1.", raw.decode("utf-8-sig")))
    except (ET.ParseError, UnicodeDecodeError) as error:
        msg = f"the preCICE configuration {path} is not valid XML: {error}"
        raise SimulationError(msg) from error
    me = settings.participant
    participants = {p.get("name", ""): p for p in root.iter("participant")}
    digest = hashlib.sha256(raw).hexdigest()
    if me not in participants:
        problem = f"no participant {me!r}; participants: {_listing(participants)}"
        return PreciceConfiguration(path, digest, problems=(problem,))
    schemes = [s for s in root.iter() if s.tag.startswith("coupling-scheme.") and _takes(s, me)]
    try:
        ends = [float(t.get("value", "nan")) for s in schemes for t in s.iter("max-time")]
        limits = [int(t.get("value", "0")) for s in schemes for t in s.iter("max-iterations")]
    except ValueError as error:
        msg = f"the preCICE configuration {path} has a max-time or max-iterations that is not "
        raise SimulationError(f"{msg}a number: {error}") from error
    return PreciceConfiguration(
        path,
        digest,
        min(ends, default=None),
        min(limits, default=None),
        tuple(_unset(schemes, settings)),
        tuple(_missing(participants[me], settings)),
        any(s.tag.endswith("implicit") for s in schemes),
    )


def located(configuration: str, folder: Path | None) -> Path:
    """Return the path of a configuration that the model gives relative to its folder."""
    path = Path(configuration)
    return (path if path.is_absolute() or folder is None else folder / path).resolve()


def refusals(found: PreciceConfiguration, length: float) -> Iterable[str]:
    """Say what of a configuration does not fit the model, whose step lasts ``length`` s."""
    if found.problems:
        msg = f"the preCICE configuration {found.path} does not fit the model: "
        yield msg + "; ".join(found.problems)
    elif found.max_time is not None and abs(found.max_time - length) > SAME * length:
        yield (
            f"the co-simulated step lasts {length:g} s, but max-time in {found.path} is "
            f"{found.max_time:g} s; give both the same length"
        )


def configuration_findings(model: SimulationModel, folder: Path) -> Iterator[Finding]:
    """Check the configuration file of a model without preCICE, before the run does.

    A file that is not there is a warning: a script may write it before the run.
    """
    setup = model.co_simulation
    assert setup is not None
    assert isinstance(setup.settings, PreciceSettings)
    where = ("configuration",)
    path = located(setup.settings.configuration, folder)
    if not path.is_file():
        text = f"the preCICE configuration {path} is not there, and the run needs it"
        yield Finding(text, where, Severity.WARNING)
        return
    try:
        found = read_configuration(path, setup.settings)
    except SimulationError as error:
        yield Finding(str(error), where)
        return
    step = next(s for s in model.studies if s.name == setup.study).steps[setup.step - 1]
    assert isinstance(step, Transient)  # the core refuses any other
    length = step.span.end.si_value - step.span.start.si_value
    yield from (Finding(message, where) for message in refusals(found, length))
    if found.implicit and any(model.events_of(p) for p in setup.physics):
        yield Finding(IMPLICIT_EVENTS, where)


def _missing(participant: ET.Element, settings: PreciceSettings) -> Iterable[str]:
    """Meshes and data of the model that the participant does not have."""
    meshes = {m.get("name", "") for m in participant.iter("provide-mesh")}
    for interface in settings.interfaces:
        if interface.mesh not in meshes:
            yield (
                f"participant {settings.participant} provides no mesh {interface.mesh!r} "
                f"(interface {interface.name}); meshes: {_listing(meshes)}"
            )
            continue
        for tag, names in (
            ("read-data", [r.data for r in interface.reads]),
            ("write-data", [w.data for w in interface.writes]),
        ):
            found = {
                d.get("name", "") for d in participant.iter(tag) if d.get("mesh") == interface.mesh
            }
            what = tag.removesuffix("-data")
            for name in names:
                if name not in found:
                    yield (
                        f"participant {settings.participant} does not {what} {name!r} on mesh "
                        f"{interface.mesh}; it {what}s: {_listing(found)}"
                    )
            if what == "write":  # the other participant would read zeros
                for name in sorted(found - set(names)):
                    yield (
                        f"participant {settings.participant} must write {name!r} on mesh "
                        f"{interface.mesh}, but interface {interface.name} does not"
                    )


def _takes(scheme: ET.Element, participant: str) -> bool:
    """Whether a coupling scheme is one of the participant's."""
    names = {name for p in scheme.iter("participants") for name in p.attrib.values()}
    names.update(p.get("name", "") for p in scheme.iter("participant"))  # multi-coupling
    return participant in names


def _unset(schemes: Iterable[ET.Element], settings: PreciceSettings) -> Iterable[str]:
    """List the data read as zero in the first window (see :class:`PreciceConfiguration`)."""
    reads = {r.data for i in settings.interfaces for r in i.reads}
    for scheme in schemes:
        if not scheme.tag.endswith("explicit"):
            continue
        second = any(p.get("second") == settings.participant for p in scheme.iter("participants"))
        if scheme.tag.endswith("serial-explicit") and second:
            continue  # it waits for the first participant's data
        for exchange in scheme.iter("exchange"):
            given = exchange.get("initialize", "false").lower() in ("true", "yes", "on", "1")
            name = exchange.get("data", "")
            if exchange.get("to") == settings.participant and name in reads and not given:
                yield name
