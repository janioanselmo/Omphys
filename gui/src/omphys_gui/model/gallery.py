"""What the gallery says of each example, without Qt: subject, level, one sentence, run time.

The models are those of :mod:`omphys_gui.model.examples`; the pictures, ``gallery/<name>.png``, are
drawn from their results by ``scripts/example_gallery.py``, which also measures the times.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from omphys_gui.model.language import later, tr
from omphys_gui.model.titles import plain_letters

PICTURES = Path(__file__).resolve().parent.parent / "gallery"


class Subject(StrEnum):
    """What an example is about; the value is the word on its card."""

    HEAT = later("Heat")
    SOLIDS = later("Structures")
    ELECTRICITY = later("Electricity")
    FLUIDS = later("Fluids")
    CHEMISTRY = later("Chemistry")
    BIOLOGY = later("Living tissue")


class Level(StrEnum):
    """How much one should know before; the value is the word on the card."""

    FIRST = later("Beginner")
    NEXT = later("Intermediate")
    FURTHER = later("Advanced")


@dataclass(frozen=True, slots=True)
class Example:
    """The card of an example.

    Parameters
    ----------
    title : str
        What it is called, in English.
    sentence : str
        What it shows, in one plain English sentence.
    subjects : tuple of Subject
        What it is about, the main one first.
    level : Level
        How much one should know before.
    seconds : float
        How long its first run took, from the start of the engine to the results, in s.
    """

    title: str
    sentence: str
    subjects: tuple[Subject, ...]
    level: Level
    seconds: float

    def matches(self, subject: Subject | None, text: str) -> bool:
        """Tell whether it is about a subject and has every word of a text.

        The words are looked for in English and in the language in use, without regard to
        capitals and accents.
        """
        if subject is not None and subject not in self.subjects:
            return False
        said = (self.title, self.sentence, self.level, *self.subjects)
        there = plain_letters(" ".join((*said, *map(tr, said))))
        return all(word in there for word in plain_letters(text).split())

    @property
    def details(self) -> str:
        """The subjects, the level and the run time, in one line."""
        subjects = " + ".join(tr(subject) for subject in self.subjects)
        return " \N{MIDDLE DOT} ".join((subjects, tr(self.level), duration(self.seconds)))


def duration(seconds: float) -> str:
    """Return a run time in round numbers, never less than it was.

    Examples
    --------
    >>> duration(3.1), duration(12.0), duration(61.0)
    ('5 s', '15 s', '2 min')
    """
    if seconds <= 60:
        step = 5 if seconds <= 30 else 10
        return tr("{0} s").format(int(-(-seconds // step) * step))
    return tr("{0} min").format(int(-(-seconds // 60)))


def picture(name: str) -> Path:
    """Return the file of the picture of an example's result."""
    return PICTURES / f"{name}.png"


def found(subject: Subject | None = None, text: str = "") -> Iterator[str]:
    """Give the names of the examples about a subject (all if ``None``) with a text."""
    return (name for name, example in GALLERY.items() if example.matches(subject, text))


_HEAT, _SOLIDS, _ELECTRICITY = Subject.HEAT, Subject.SOLIDS, Subject.ELECTRICITY
_FLUIDS, _CHEMISTRY, _BIOLOGY = Subject.FLUIDS, Subject.CHEMISTRY, Subject.BIOLOGY

GALLERY: Mapping[str, Example] = {
    "heat_sink": Example(
        later("Heat sink"),
        later("How hot does a chip of 20 W get under an aluminium heat sink?"),
        (_HEAT,),
        Level.FIRST,
        18.3,
    ),
    "bracket_with_hole": Example(
        later("Metal bracket with a hole"),
        later("Pull a steel bracket and see how much the stress grows beside its hole."),
        (_SOLIDS,),
        Level.FIRST,
        10.8,
    ),
    "heated_plate": Example(
        later("Heated plate"),
        later("How hot does a plate get when it is heated from below, more on one side?"),
        (_HEAT,),
        Level.FIRST,
        15.4,
    ),
    "steel_wall": Example(
        later("Steel wall cooled by air"),
        later("One face is hot and the other is cooled by air: the temperature in between."),
        (_HEAT,),
        Level.FIRST,
        10.9,
    ),
    "insulated_wall": Example(
        later("Wall with and without insulation"),
        later("The heat that a brick wall loses, bare and with 10 cm of mineral wool."),
        (_HEAT,),
        Level.FIRST,
        11.3,
    ),
    "cantilever": Example(
        later("Cantilever beam"),
        later("How far does a steel beam bend with a load at its free end?"),
        (_SOLIDS,),
        Level.FIRST,
        8.2,
    ),
    "busbar": Example(
        later("Copper busbar"),
        later("The current that a small voltage drives through a copper bar."),
        (_ELECTRICITY,),
        Level.FIRST,
        10.7,
    ),
    "lid_driven_cavity": Example(
        later("Lid-driven cavity"),
        later("A sliding lid drags the water of a box into a vortex."),
        (_FLUIDS,),
        Level.FIRST,
        22.3,
    ),
    "hot_water_pipe": Example(
        later("Hot-water pipe"),
        later("How much heat does a copper pipe lose, bare and with insulation around it?"),
        (_HEAT,),
        Level.FIRST,
        9.2,
    ),
    "muscle_slab": Example(
        later("Muscle cooled by air"),
        later("Blood keeps a layer of muscle warm while the air cools its surface."),
        (_BIOLOGY, _HEAT),
        Level.FIRST,
        6.7,
    ),
    "reactive_channel": Example(
        later("Reaction along a channel"),
        later("A substance is used up while the flow carries it along a channel."),
        (_CHEMISTRY,),
        Level.FIRST,
        5.7,
    ),
    "hollow_sphere": Example(
        later("Hollow sphere"),
        later("A part made by cutting one sphere out of another, hot inside and cold outside."),
        (_HEAT,),
        Level.FIRST,
        13.2,
    ),
    "joule_wire": Example(
        later("Wire heated by its current"),
        later("The current heats a copper wire, and the hotter wire lets less current through."),
        (_ELECTRICITY, _HEAT),
        Level.NEXT,
        11.4,
    ),
    "copper_trace": Example(
        later("Copper trace on a board"),
        later("A current of 4 A heats a trace, and the board spreads the heat."),
        (_HEAT, _ELECTRICITY),
        Level.NEXT,
        7.1,
    ),
    "circuit_board": Example(
        later("Component on a circuit board"),
        later("How hot does a 2 W component get on a board cooled by air?"),
        (_HEAT,),
        Level.NEXT,
        27.8,
    ),
    "fin_sweep": Example(
        later("Cooling fin compared"),
        later("One run compares the same fin with weaker and stronger cooling."),
        (_HEAT,),
        Level.NEXT,
        13.3,
    ),
    "cantilever_modes": Example(
        later("Vibration of a beam"),
        later("The frequencies at which a steel beam vibrates by itself, and its shapes."),
        (_SOLIDS,),
        Level.NEXT,
        24.2,
    ),
    "thermal_stress_pipe": Example(
        later("Stress in a hot pipe"),
        later("A thick pipe is hotter inside than outside, and that alone puts it under stress."),
        (_SOLIDS, _HEAT),
        Level.NEXT,
        12.0,
    ),
    "capacitor_fringing": Example(
        later("Capacitor"),
        later("The electric field between two charged discs, and what spreads around the edges."),
        (_ELECTRICITY,),
        Level.NEXT,
        41.0,
    ),
    "heated_pipe": Example(
        later("Water heated in a pipe"),
        later("Water flows through a pipe and gets warmer along the hot wall."),
        (_FLUIDS, _HEAT),
        Level.NEXT,
        27.7,
    ),
    "heated_cavity": Example(
        later("Air that rises by heat"),
        later("Air turns round in a box because one side is warm and the other is cold."),
        (_FLUIDS, _HEAT),
        Level.NEXT,
        50.8,
    ),
    "consecutive_reactions": Example(
        later("Two reactions in a row"),
        later("A becomes B and B is used up, inside a grain of catalyst."),
        (_CHEMISTRY,),
        Level.NEXT,
        5.4,
    ),
    "rubber_pad": Example(
        later("Squeezed rubber pad"),
        later("A rubber disc is pressed between two plates and bulges at the side."),
        (_SOLIDS,),
        Level.FURTHER,
        26.6,
    ),
    "electroporation_tumor": Example(
        later("Electroporation of a tumor"),
        later("What voltage between two plates opens the cells of a tumor under the skin?"),
        (_BIOLOGY, _ELECTRICITY),
        Level.FURTHER,
        289.6,
    ),
    "electroporation_needles": Example(
        later("Electroporation with needles"),
        later("Voltage between two needles opens the cells of a tissue, most of all beside them."),
        (_BIOLOGY, _ELECTRICITY),
        Level.FURTHER,
        38.9,
    ),
    "reentrant_corner": Example(
        later("Fine mesh at a corner"),
        later("The heat crowds at an inner corner, so the mesh is made finer there."),
        (_HEAT,),
        Level.FURTHER,
        6.4,
    ),
    "oscillating_wall": Example(
        later("Mesh that adapts itself"),
        later(
            "A wall warms and cools every 10 minutes, and the mesh is refined where it matters."
        ),
        (_HEAT,),
        Level.FURTHER,
        18.6,
    ),
}
"""The examples in the order of the page: the simplest first."""
