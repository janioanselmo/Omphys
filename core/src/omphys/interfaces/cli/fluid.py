"""``omphys fluid``: a material file from real-fluid properties (ADR 0059)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from omphys.application.ports.documents import DocumentError
from omphys.application.use_cases.tabulate_fluid import DEFAULT_TOLERANCE
from omphys.domain.shared import DomainError
from omphys.interfaces.fluids import DEFAULT_LIBRARY, fluid_material


def fluid_command(
    fluid: Annotated[
        str, typer.Argument(help="Pure or pseudo-pure fluid of CoolProp, e.g. Water, Air, R744.")
    ],
    pressure: Annotated[
        str, typer.Option("--pressure", "-p", help="Absolute pressure, e.g. '1 atm'.")
    ],
    temperature: Annotated[
        tuple[str, str],
        typer.Option(
            "--temperature", "-t", help="Lowest and highest temperature, e.g. '280 K' '370 K'."
        ),
    ],
    tolerance: Annotated[
        float,
        typer.Option(help="Largest relative error of the interpolation between table points."),
    ] = DEFAULT_TOLERANCE,
    properties: Annotated[
        list[str] | None,
        typer.Option(
            "--property",
            help="Property to write: thermal_conductivity, density, heat_capacity or "
            "dynamic_viscosity; repeat for more (default: all that CoolProp has).",
        ),
    ] = None,
    material_id: Annotated[
        str | None, typer.Option("--id", help="Library id (default: fluids/<fluid>).")
    ] = None,
    library: Annotated[
        Path, typer.Option("--library", "-l", help="Library folder; the file is <id>.yaml in it.")
    ] = DEFAULT_LIBRARY,
    force: Annotated[
        bool, typer.Option("--force", help="Replace a file that has other content.")
    ] = False,
) -> None:
    r"""Write a material file with a real fluid's properties, tabulated in temperature (ADR 0059).

    Density, heat capacity, thermal conductivity and viscosity at one pressure
    come from CoolProp; the table points follow from the tolerance, and the
    file records the source, the equations' references and the error measured.
    A range that boils or crosses the critical region is refused. Needs
    CoolProp: pip install "omphys\[fluids]"; running a model does not.
    """
    try:
        written = fluid_material(
            fluid,
            pressure,
            temperature,
            tolerance=tolerance,
            properties=properties or (),
            material_id=material_id,
            library=library,
            overwrite=force,
        )
    except (DomainError, DocumentError, OSError) as error:
        typer.echo(f"ERR {error}", err=True)
        raise typer.Exit(code=1) from error
    for note in written.fluid.notes:
        typer.echo(f"    warning: {note}", err=True)
    typer.echo(f"ok  {written.path}")
    for name, count, error_found in written.fluid.errors:
        typer.echo(f"    {name}: {count} points, interpolation error {error_found:.1e}")
    typer.echo(f"    use it in a model with library: {written.fluid.material.id}")
