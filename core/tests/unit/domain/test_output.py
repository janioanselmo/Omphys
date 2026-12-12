"""Field output settings: the file formats the solved fields are written in."""

import pytest

from omphys.domain.geometry import Geometry, Region, Space
from omphys.domain.model import SimulationModel
from omphys.domain.physics import FieldVariable, PhysicsInterface, PhysicsSetup
from omphys.domain.results import OutputFormat, OutputSettings
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.domain.study import Stationary, Study

TOY = PhysicsInterface(
    name=Identifier("toy"), variables=(FieldVariable(Identifier("temperature"), "K"),)
)


def model(**overrides: object) -> SimulationModel:
    fields: dict[str, object] = {
        "name": Identifier("m"),
        "geometry": Geometry(Space.SOLID, regions=(Region(Identifier("body")),)),
        "materials": (),
        "physics": (PhysicsSetup(Identifier("heat"), TOY),),
        "studies": (Study(Identifier("main"), (Stationary(),)),),
    }
    fields.update(overrides)
    return SimulationModel(**fields)  # type: ignore[arg-type]


def test_xdmf_alone_by_default() -> None:
    settings = OutputSettings()
    assert settings.formats == (OutputFormat.XDMF,)
    assert settings.writes(OutputFormat.XDMF)
    assert not settings.writes(OutputFormat.VTK)


def test_formats_keep_their_order() -> None:
    settings = OutputSettings([OutputFormat.VTK, OutputFormat.XDMF])  # type: ignore[arg-type]
    assert settings.formats == (OutputFormat.VTK, OutputFormat.XDMF)
    assert settings.writes(OutputFormat.VTK)


def test_format_names_are_the_model_file_names() -> None:
    assert [f.value for f in OutputFormat] == ["xdmf", "vtk"]


def test_no_format_writes_no_field_files() -> None:
    settings = OutputSettings(())
    assert settings.formats == ()
    assert not settings.writes(OutputFormat.XDMF)
    assert not settings.writes(OutputFormat.VTK)


def test_formats_do_not_repeat() -> None:
    with pytest.raises(InvariantViolationError, match="repeats the format vtk"):
        OutputSettings((OutputFormat.VTK, OutputFormat.XDMF, OutputFormat.VTK))


def test_model_writes_xdmf_unless_told_otherwise() -> None:
    assert model().output == OutputSettings()
    vtk = OutputSettings((OutputFormat.VTK,))
    assert model(output=vtk).output is vtk
