"""Read what ``omphys run`` writes, for FreeCAD: VTK collections and the manifest.

Omphys writes, per field, a ParaView collection ``<stem>.pvd`` listing one
``<stem>NNNNNN.pvtu`` per instant, each with one ``.vtu`` piece per MPI process
(ADR 0021), all in SI units, and ``manifest.json`` with the run summary
(field ranges, boundary quantities such as the heat flow, probes, files).

FreeCAD draws in millimetres, so :func:`scale_collection` copies a collection
with the point coordinates multiplied by 1000 (m to mm) before FreeCAD loads
it; field values are not touched. :func:`manifest_summary` turns the manifest
into the text shown next to the results.

Pure Python (standard library); nothing here needs FreeCAD.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MANIFEST_FILE = "manifest.json"
"""The run manifest, in the results folder."""

M_TO_MM = 1000.0
"""Millimetres per metre: Omphys writes metres, FreeCAD draws millimetres."""

_POINTS = re.compile(r"(<Points>\s*<DataArray\b[^>]*>)(?P<values>[^<]*)(</DataArray>)", re.DOTALL)


HEAT_FLOW_SIGN = (
    "  Note: heat_flow is positive when heat LEAVES the body (outward normal), the opposite "
    "of FreeCAD's heat flux constraint, where a positive DistributedHeatFlux enters the body."
)
"""Line added under the boundary quantities when the manifest reports ``heat_flow``."""

REACTION_SIGN = (
    "  Note: reaction_force_* is the force the surroundings exert on the body through the "
    "boundary (on a support, the support's reaction; on a loaded face, the load's resultant)."
)
"""Line added under the boundary quantities when the manifest reports reaction forces."""

CURRENT_SIGN = "  Note: current is positive when it LEAVES the body through the boundary."
"""Line added under the boundary quantities when the manifest reports ``current``."""


class ResultsError(ValueError):
    """Results the add-on cannot read."""


@dataclass(frozen=True, slots=True)
class Frame:
    """One instant of a collection: its time (s) and file, relative to the ``.pvd``."""

    time: float
    file: str


def read_manifest(path: Path) -> dict[str, Any]:
    """Read ``manifest.json``.

    Raises
    ------
    ResultsError
        If the file is missing or is not a JSON object.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        msg = f"no run manifest at {path}"
        raise ResultsError(msg) from error
    except json.JSONDecodeError as error:
        msg = f"{path} is not valid JSON: {error}"
        raise ResultsError(msg) from error
    if not isinstance(data, dict):
        msg = f"{path} does not hold a JSON object"
        raise ResultsError(msg)
    return data


def is_transient(manifest: Mapping[str, Any]) -> bool:
    """Whether the frames of a run are instants of a transient analysis, not modes."""
    return bool((manifest.get("engine") or {}).get("time_steps")) and not manifest.get("modes")


def collections(working_dir: Path, results_dir: Path, manifest: Mapping[str, Any]) -> list[Path]:
    """Return the ``.pvd`` collections of a run, in the manifest's order.

    Parameters
    ----------
    working_dir : Path
        The folder ``omphys run`` ran in; the manifest's ``files`` are relative to it.
    results_dir : Path
        The results folder, searched when the manifest lists no ``.pvd``.
    manifest : mapping
        The run manifest.
    """
    listed = [
        working_dir / str(name)
        for name in manifest.get("files", ())
        if str(name).lower().endswith(".pvd")
    ]
    found = [path for path in listed if path.is_file()]
    return found or sorted(results_dir.glob("*.pvd"))


def read_collection(path: Path) -> list[Frame]:
    """Read the frames of a ``.pvd`` collection, sorted by time.

    Raises
    ------
    ResultsError
        If the file is not a VTK collection.
    """
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as error:
        msg = f"cannot read the collection {path}: {error}"
        raise ResultsError(msg) from error
    if root.get("type") != "Collection":
        msg = f"{path} is not a VTK collection (.pvd)"
        raise ResultsError(msg)
    frames = [
        Frame(float(item.get("timestep", "0")), str(item.get("file")))
        for item in root.iter("DataSet")
        if item.get("file")
    ]
    return sorted(frames, key=lambda frame: frame.time)


def pieces(path: Path) -> list[str]:
    """Return the ``.vtu`` pieces a ``.pvtu`` file lists, relative to it."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as error:
        msg = f"cannot read {path}: {error}"
        raise ResultsError(msg) from error
    return [str(piece.get("Source")) for piece in root.iter("Piece") if piece.get("Source")]


def scale_points(text: str, factor: float) -> str:
    """Multiply the point coordinates of an ASCII ``.vtu`` file by ``factor``.

    Raises
    ------
    ResultsError
        If the file has no ``<Points>`` array, or it is not written as ASCII.
    """
    match = _POINTS.search(text)
    if match is None:
        msg = "no <Points> array in the VTK file"
        raise ResultsError(msg)
    header = match.group(1)
    if 'format="ascii"' not in header:
        msg = "only ASCII VTK files can be scaled (dolfinx writes ASCII)"
        raise ResultsError(msg)
    scaled = " ".join(f"{float(word) * factor:.17g}" for word in match["values"].split())
    return text[: match.start("values")] + scaled + text[match.end("values") :]


def scale_collection(pvd: Path, target_dir: Path, factor: float = M_TO_MM) -> Path:
    """Copy a collection, its ``.pvtu`` files and ``.vtu`` pieces, scaling the points.

    Parameters
    ----------
    pvd : Path
        The ``.pvd`` file Omphys wrote.
    target_dir : Path
        Where the copies go (created); file names are kept.
    factor : float, optional
        Multiplies the coordinates; :data:`M_TO_MM` by default.

    Returns
    -------
    Path
        The copied ``.pvd`` file.
    """
    target_dir.mkdir(parents=True, exist_ok=True)
    source_dir = pvd.parent
    for frame in read_collection(pvd):
        frame_file = source_dir / frame.file
        if frame_file.suffix.lower() == ".pvtu":
            for piece in pieces(frame_file):
                _scale_file(source_dir / Path(frame.file).parent / piece, target_dir, factor)
            _copy(frame_file, target_dir / frame.file)
        else:
            _scale_file(frame_file, target_dir, factor, frame.file)
    copy = target_dir / pvd.name
    _copy(pvd, copy)
    return copy


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())


def _scale_file(source: Path, target_dir: Path, factor: float, name: str | None = None) -> None:
    try:
        text = source.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        msg = f"the collection lists {source.name}, which is missing"
        raise ResultsError(msg) from error
    target = target_dir / (name or source.name)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(scale_points(text, factor), encoding="utf-8")


def field_name(pvd: Path) -> str | None:
    """Return the name of the field in a collection's first frame (``temperature``), if any."""
    frames = read_collection(pvd)
    if not frames:
        return None
    first = pvd.parent / frames[0].file
    root = ET.parse(first).getroot()
    tag = "PDataArray" if first.suffix.lower() == ".pvtu" else "DataArray"
    for parent in root.iter("PPointData" if tag == "PDataArray" else "PointData"):
        for array in parent.iter(tag):
            name = array.get("Name", "")
            if name and not name.startswith("vtk"):
                return name
    return None


def _point_array(vtu: Path, name: str) -> tuple[list[tuple[float, ...]], list[float]]:
    root = ET.parse(vtu).getroot()
    piece = root.find("./UnstructuredGrid/Piece")
    if piece is None:
        msg = f"{vtu} is not an unstructured grid"
        raise ResultsError(msg)
    coordinates = _ascii_numbers(piece.find("./Points/DataArray"), vtu, "Points")
    array = next(
        (item for item in piece.iterfind("./PointData/DataArray") if item.get("Name") == name),
        None,
    )
    values = _ascii_numbers(array, vtu, name)
    points = [tuple(coordinates[i : i + 3]) for i in range(0, len(coordinates), 3)]
    return points, values


def read_point_values(vtu: Path, name: str) -> tuple[list[tuple[float, ...]], list[float]]:
    """Read the points and one scalar point field of an ASCII ``.vtu`` piece.

    Returns
    -------
    points : list of tuple of float
        The coordinates as written (m for Omphys).
    values : list of float
        The field at each point.
    """
    points, values = _point_array(vtu, name)
    if len(points) != len(values):
        msg = f"{vtu}: {len(points)} points but {len(values)} values of {name}"
        raise ResultsError(msg)
    return points, values


def read_point_vectors(
    vtu: Path, name: str
) -> tuple[list[tuple[float, ...]], list[tuple[float, ...]]]:
    """Read the points and one point field with several components (a displacement).

    Returns
    -------
    points : list of tuple of float
        The coordinates as written (m for Omphys).
    values : list of tuple of float
        The field at each point, one tuple of components per point.
    """
    points, flat = _point_array(vtu, name)
    if not points or len(flat) % len(points):
        msg = f"{vtu}: {len(points)} points but {len(flat)} values of {name}"
        raise ResultsError(msg)
    count = len(flat) // len(points)
    return points, [tuple(flat[i : i + count]) for i in range(0, len(flat), count)]


def _ascii_numbers(array: ET.Element | None, path: Path, what: str) -> list[float]:
    if array is None:
        msg = f"{path} has no {what} array"
        raise ResultsError(msg)
    if array.get("format", "ascii") != "ascii":
        msg = f"{path}: the {what} array is not ASCII"
        raise ResultsError(msg)
    return [float(word) for word in (array.text or "").split()]


# ---------------------------------------------------------------------------- manifest


def _number(value: Any) -> str:
    if value is None:  # what the manifest writes for a number that is not finite
        return "n/a"
    return f"{value:.6g}" if isinstance(value, int | float) else str(value)


def _where(item: Mapping[str, Any]) -> str:
    step = item.get("step")
    study = item.get("study")
    text = f"{study}, step {step}" if study is not None and step is not None else ""
    if "time" in item:
        text += f", t = {_number(item['time'])} s"
    return f" ({text})" if text else ""


def _lines(title: str, rows: Iterable[str]) -> list[str]:
    body = list(rows)
    return [title, *(f"  {row}" for row in body), ""] if body else []


def manifest_summary(manifest: Mapping[str, Any], extra: Sequence[str] = ()) -> str:
    """Write the run manifest as plain text for a FreeCAD text document.

    Parameters
    ----------
    manifest : mapping
        The run manifest (``manifest.json``).
    extra : sequence of str, optional
        Lines added at the end (where the files are, for instance).

    Returns
    -------
    str
        Model, mesh, engine, field ranges, boundary quantities (with a note on
        the sign of heat flows, reactions and currents), region quantities (the
        lesion volume of a bioheat run with damage), natural modes and probes.
    """
    model = manifest.get("model", {})
    mesh = manifest.get("mesh", {})
    engine = manifest.get("engine", {})
    lines = [
        f"Omphys {manifest.get('omphys_version', '?')}: model {model.get('name', '?')} "
        f"({model.get('file', '?')})",
        f"Finished {manifest.get('finished', '?')} in {_number(manifest.get('elapsed_s', '?'))} s",
        f"Mesh: {mesh.get('cells', '?')} cells, {mesh.get('vertices', '?')} vertices",
        f"Engine: {engine.get('engine', '?')} (dolfinx {engine.get('dolfinx', '?')}), "
        f"{engine.get('processes', '?')} process(es), {engine.get('unknowns', '?')} unknowns",
        "",
    ]
    lines += _lines(
        "Fields:",
        (
            f"{item.get('physics')}.{item.get('name')}: {_number(item.get('min'))} to "
            f"{_number(item.get('max'))} {item.get('unit', '')}"
            for item in manifest.get("fields", ())
        ),
    )
    quantities = list(manifest.get("boundary_quantities", ()))
    lines += _lines(
        "Boundary and interface quantities (sign as the physics defines it):",
        (_boundary(item) for item in quantities),
    )
    names = {str(item.get("name", "")) for item in quantities}
    notes = [
        HEAT_FLOW_SIGN if "heat_flow" in names else "",
        REACTION_SIGN if any(n.startswith("reaction_force") for n in names) else "",
        CURRENT_SIGN if "current" in names else "",
    ]
    for note in filter(None, notes):
        lines.insert(len(lines) - 1, note)
    lines += _lines(
        "Region quantities (at the last instant; lesion_volume: where the damage is >= 1):",
        (_region(item) for item in _latest(manifest.get("region_quantities", ()))),
    )
    lines += _lines("Natural modes:", (_mode(item) for item in manifest.get("modes", ())))
    lines += _lines("Probes:", (_probe(item) for item in manifest.get("probes", ())))
    lines += _lines(
        "Warnings:",
        (
            f"{item.get('material', item.get('coupling'))}.{item.get('property')}: "
            f"{item.get('kind')} "
            f"(field {_number(item.get('range_of_field', ['?'])[0])} to "
            f"{_number(item.get('range_of_field', ['?', '?'])[-1])} {item.get('unit', '')})"
            f"{_where(item)}"
            for item in manifest.get("warnings", ())
        ),
    )
    lines += list(extra)
    return "\n".join(lines).rstrip() + "\n"


def _boundary(item: Mapping[str, Any]) -> str:
    where = f"through {item.get('boundary')}"
    if "from" in item and "to" in item:
        where = f"across {item.get('boundary')}, from {item['from']} to {item['to']}"
    return (
        f"{item.get('physics')}.{item.get('name')} {where}: "
        f"{_number(item.get('value'))} {item.get('unit', '')}{_where(item)}"
    )


def _latest(items: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Keep the last entry of each (physics, name, region): the end of a transient."""
    last: dict[tuple[str, str, str], Mapping[str, Any]] = {}
    for item in items:
        key = (str(item.get("physics")), str(item.get("name")), str(item.get("region")))
        last[key] = item
    return list(last.values())


def _region(item: Mapping[str, Any]) -> str:
    region = item.get("region")
    where = f"in {region}" if region is not None else "in all regions"
    return (
        f"{item.get('physics')}.{item.get('name')} {where}: "
        f"{_number(item.get('value'))} {item.get('unit', '')}{_where(item)}"
    )


def _mode(item: Mapping[str, Any]) -> str:
    """Write a mode of an eigenvalue step: its number and frequency (or decay rate)."""
    name = f"{item.get('physics')} mode {item.get('mode')}"
    if "frequency" in item:
        rigid = " (rigid-body motion)" if item.get("rigid") else ""
        return f"{name}: {_number(item['frequency'])} {item.get('frequency_unit', 'Hz')}{rigid}"
    flag = f" ({item['flag']})" if item.get("flag") else ""
    if item.get("eigenvalue_imaginary"):
        flag = f", oscillation {_number(item.get('oscillation_frequency'))} Hz{flag}"
    return f"{name}: decay rate {_number(item.get('decay_rate'))} 1/s{flag}"


def _probe(item: Mapping[str, Any]) -> str:
    name = f"{item.get('physics')}.{item.get('field')} at {item.get('probe')}"
    unit = item.get("unit", "")
    components = item.get("components")
    if isinstance(components, list):  # a vector field: value, min and max per component
        if "value" in item:
            values = ", ".join(
                f"{c} {_number(v)}" for c, v in zip(components, item["value"], strict=False)
            )
            return f"{name}: {values} {unit}{_where(item)}"
        ranges = ", ".join(
            f"{c} {_number(low)} to {_number(high)}"
            for c, low, high in zip(
                components, item.get("min", ()), item.get("max", ()), strict=False
            )
        )
        return f"{name}: {ranges} {unit} ({item.get('points', '?')} points){_where(item)}"
    if "value" in item:
        return f"{name}: {_number(item['value'])} {unit}{_where(item)}"
    return (
        f"{name}: {_number(item.get('min'))} to {_number(item.get('max'))} {unit} "
        f"({item.get('points', '?')} points){_where(item)}"
    )
