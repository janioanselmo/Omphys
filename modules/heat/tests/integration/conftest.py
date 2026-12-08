"""Fixtures for the heat integration tests; they also run under ``mpirun -n 2``."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("dolfinx")


@pytest.fixture
def shared_dir(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


@pytest.fixture
def write_model(shared_dir: Path) -> Callable[[str, str], Path]:
    """Write a model file once (rank 0) and return its path on every process."""
    from mpi4py import MPI

    def write(name: str, text: str) -> Path:
        path = shared_dir / f"{name}.yaml"
        if MPI.COMM_WORLD.rank == 0:
            path.write_text(text, encoding="utf-8")
        MPI.COMM_WORLD.barrier()
        return path

    return write


Box = tuple[str, tuple[float, ...], tuple[float, ...]]
"""A named box: CAD name, origin and size, in mm.

A size of two values makes a rectangle (a planar face) parallel to xy, at the
origin's z (0 if the origin has two values).
"""


def write_step(path: Path, boxes: list[Box]) -> Path:
    """Write boxes or rectangles to a STEP file (in mm) whose products carry their names.

    Gmsh does not write entity names to STEP, so the product names it writes
    (``Open CASCADE STEP translator <version> <k>`` for one solid or the
    assembly, ``... <k>.<n>`` for its n-th part; ``k`` grows with each file
    written in the process) are replaced in the file text, as a CAD
    program would have written them. An empty name keeps Gmsh's default.
    """
    import re

    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        # OpenCASCADE keeps the unit of the last import in the process (m, after the CAD
        # mesher ran); without this the boxes would be written as metres.
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        for _, origin, size in boxes:
            if len(size) == 2:
                x, y, *z = origin
                gmsh.model.occ.addRectangle(x, y, z[0] if z else 0.0, *size)
            else:
                gmsh.model.occ.addBox(*origin, *size)
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    # Part n of an assembly is "<k>.<n>"; a lone solid is "<k>" (as is an assembly, kept).
    names = {str(n): name for n, (name, _, _) in enumerate(boxes, start=1)}
    lone = boxes[0][0] if len(boxes) == 1 else ""

    def rename(match: re.Match[str]) -> str:
        part = match.group(1)
        name = lone if part is None else names[part]
        return f"'{name}'" if name else match.group(0)

    text = path.read_text(encoding="utf-8")
    pattern = r"'Open CASCADE STEP translator [0-9.]+ \d+(?:\.(\d+))?'"
    path.write_text(re.sub(pattern, rename, text), encoding="utf-8")
    return path


@pytest.fixture
def step_file(shared_dir: Path) -> Callable[[str, list[Box]], Path]:
    """Write a STEP file once (rank 0) and return its path on every process."""
    from mpi4py import MPI

    def write(name: str, boxes: list[Box]) -> Path:
        path = shared_dir / f"{name}.step"
        if MPI.COMM_WORLD.rank == 0:
            write_step(path, boxes)
        MPI.COMM_WORLD.barrier()
        return path

    return write


VtxStep = dict[str, Any]
"""One step of a VTX file: ``"time"`` (s), ``"geometry"`` (n x 3) and the field's values."""


def _adios2_c() -> Any | None:
    """The ADIOS2 C library dolfinx uses, or ``None``; its Python bindings are not installed."""
    import ctypes
    import ctypes.util
    import os

    candidates = []
    prefix = os.environ.get("CONDA_PREFIX")
    if prefix and (Path(prefix) / "lib" / "libadios2_c.so").is_file():
        candidates.append(str(Path(prefix) / "lib" / "libadios2_c.so"))
    found = ctypes.util.find_library("adios2_c")
    if found:
        candidates.append(found)
    for candidate in candidates:
        try:
            lib = ctypes.CDLL(candidate)
        except OSError:  # pragma: no cover - depends on the environment
            continue
        vp, size, cint = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int
        signatures: list[tuple[str, Any, list[Any]]] = [
            ("adios2_init_serial", vp, []),
            ("adios2_declare_io", vp, [vp, ctypes.c_char_p]),
            ("adios2_open", vp, [vp, ctypes.c_char_p, cint]),
            ("adios2_begin_step", cint, [vp, cint, ctypes.c_float, ctypes.POINTER(cint)]),
            ("adios2_end_step", cint, [vp]),
            ("adios2_inquire_variable", vp, [vp, ctypes.c_char_p]),
            ("adios2_inquire_blockinfo", vp, [vp, vp, size]),
            ("adios2_free_blockinfo", None, [vp]),
            ("adios2_set_block_selection", cint, [vp, size]),
            ("adios2_selection_size", cint, [ctypes.POINTER(size), vp]),
            ("adios2_get", cint, [vp, vp, vp, cint]),
            ("adios2_close", cint, [vp]),
            ("adios2_finalize", cint, [vp]),
        ]
        for name, result, arguments in signatures:
            function = getattr(lib, name)
            function.restype = result
            function.argtypes = arguments
        return lib
    return None


def read_vtx(path: Path, field: str) -> list[VtxStep]:
    """Read every step of a VTX file (``.bp`` folder) written by dolfinx, with the ADIOS2 C API.

    The ``adios2`` Python bindings are not in the environment, so the C
    library dolfinx links to is called through ctypes. Each MPI process that
    wrote the file wrote one block (the nodes of its cells, ghosts included);
    the blocks are concatenated.
    """
    import ctypes

    import numpy as np

    lib = _adios2_c()
    assert lib is not None
    read_mode, sync, step_read = 2, 5, 2  # adios2_mode_read, adios2_mode_sync, step_mode_read

    def blocks(engine: Any, io: Any, name: str) -> Any:
        variable = lib.adios2_inquire_variable(io, name.encode())
        assert variable, f"no variable {name!r} in {path}"
        info = lib.adios2_inquire_blockinfo(engine, variable, 0)
        # adios2_varinfo: int Dims; size_t* Shape; int IsValue; int IsReverseDims; size_t nblocks
        count = ctypes.cast(info, ctypes.POINTER(ctypes.c_size_t))[3]
        lib.adios2_free_blockinfo(info)
        values = []
        for block in range(count):
            assert lib.adios2_set_block_selection(variable, block) == 0
            size = ctypes.c_size_t()
            assert lib.adios2_selection_size(ctypes.byref(size), variable) == 0
            data = np.empty(size.value, dtype=np.float64)
            assert lib.adios2_get(engine, variable, data.ctypes.data, sync) == 0
            values.append(data)
        return np.concatenate(values)

    adios = lib.adios2_init_serial()
    io = lib.adios2_declare_io(adios, b"omphys_test_reader")
    engine = lib.adios2_open(io, str(path).encode(), read_mode)
    assert engine, f"ADIOS2 could not open {path}"
    steps: list[VtxStep] = []
    status = ctypes.c_int()
    try:
        while True:
            assert lib.adios2_begin_step(engine, step_read, -1.0, ctypes.byref(status)) == 0
            if status.value != 0:  # end of stream
                break
            steps.append(
                {
                    "time": float(blocks(engine, io, "step")[0]),
                    "geometry": blocks(engine, io, "geometry").reshape(-1, 3),
                    field: blocks(engine, io, field),
                }
            )
            lib.adios2_end_step(engine)
    finally:
        lib.adios2_close(engine)
        lib.adios2_finalize(adios)
    return steps


@pytest.fixture
def vtx_steps() -> Callable[[Path, str], list[VtxStep]]:
    """Read a VTX file on rank 0 and give its steps to every MPI process.

    Skips the test (on every process) if the ADIOS2 C library is not found.
    """
    from mpi4py import MPI

    if _adios2_c() is None:  # pragma: no cover - depends on the environment
        pytest.skip("the ADIOS2 C library is not available to read VTX files back")

    def read(path: Path, field: str) -> list[VtxStep]:
        comm = MPI.COMM_WORLD
        steps = read_vtx(path, field) if comm.rank == 0 else None
        result: list[VtxStep] = comm.bcast(steps, root=0)
        return result

    return read
