"""Material files of real fluids from Python (ADR 0059); the command is ``omphys fluid``."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from omphys.application.ports.fluids import FLUID_PROPERTIES, FluidPropertyError
from omphys.application.use_cases.tabulate_fluid import (
    DEFAULT_TOLERANCE,
    FluidMaterial,
    tabulate_fluid,
)
from omphys.domain.shared import Quantity
from omphys.infrastructure.fluids.coolprop_source import CoolPropSource
from omphys.infrastructure.material_db.yaml_library import YamlMaterialLibrary
from omphys.infrastructure.material_db.yaml_writer import material_yaml

DEFAULT_LIBRARY = Path("materials")
"""Folder the file goes to: one that ``omphys run`` searches next to the model."""


@dataclass(frozen=True, slots=True)
class WrittenFluid:
    """A fluid material and the library file that holds it."""

    path: Path
    fluid: FluidMaterial


def fluid_material(
    fluid: str,
    pressure: str,
    temperatures: tuple[str, str],
    *,
    tolerance: float = DEFAULT_TOLERANCE,
    properties: Iterable[str] = (),
    material_id: str | None = None,
    library: str | Path = DEFAULT_LIBRARY,
    overwrite: bool = False,
) -> WrittenFluid:
    """Write a material library file with the properties of a real fluid.

    Needs CoolProp (``pip install "omphys[fluids]"``); running a model with the
    file does not.

    Parameters
    ----------
    fluid : str
        CoolProp's name of a pure or pseudo-pure fluid, or an alias (``Water``, ``R744``).
    pressure : str
        Absolute pressure, e.g. ``"1 atm"``.
    temperatures : tuple of str
        Lowest and highest temperature, e.g. ``("280 K", "370 K")``.
    tolerance : float, optional
        Largest relative error of the linear interpolation.
    properties : iterable of str, optional
        Properties to write; by default all those CoolProp has.
    material_id : str, optional
        Library id; by default ``fluids/<fluid>``.
    library : str or Path, optional
        Library folder; the file is ``<library>/<id>.yaml``.
    overwrite : bool, optional
        Replace a file that has other content.

    Returns
    -------
    WrittenFluid
        The file and the material.

    Raises
    ------
    DomainError
        If the material cannot be made; the message says why. No file is written.
    """
    made = tabulate_fluid(
        fluid,
        Quantity.parse(pressure),
        (Quantity.parse(temperatures[0]), Quantity.parse(temperatures[1])),
        source=CoolPropSource(),
        tolerance=tolerance,
        properties=properties,
        material_id=material_id,
    )
    text = material_yaml(made.material, FLUID_PROPERTIES, made.comments)
    path = Path(library).joinpath(*str(made.material.id).split("/")).with_suffix(".yaml")
    if path.is_file() and path.read_text(encoding="utf-8") != text and not overwrite:
        msg = f"{path} exists with other content; choose another id or overwrite it (--force)"
        raise FluidPropertyError(msg)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    YamlMaterialLibrary([Path(library)]).get(made.material.id)  # it reads back, or it raises
    return WrittenFluid(path, made)
