"""Find the benchmark declarations of the installed modules (ADR 0047, RF-11).

A module names its declaration file in its manifest,
``ModuleManifest(benchmarks="omphys_heat:benchmarks/benchmarks.yaml")``: a file
of one of its packages, shipped in the wheel with the model files it lists. The
file is located with :mod:`importlib.resources`; the package must be installed
as files (a regular or editable install, not a zip), because the models are
solved from there.
"""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from omphys.application.ports.benchmarks import BenchmarkDeclaration
from omphys.application.ports.module_source import ModuleSource
from omphys.infrastructure.io.yaml_reader import YamlMappingReader


def file_declaration(path: Path) -> BenchmarkDeclaration:
    """Read a declaration file given by hand (``omphys bench --file``).

    The suite is named by the folder of a ``benchmarks.yaml`` (``validation``
    for ``benchmarks/validation/benchmarks.yaml``), else by the file's stem.
    """
    data = YamlMappingReader().read(path)
    problems = () if data is not None else (f"cannot read {path} as a YAML mapping",)
    name = path.resolve().parent.name if path.name == "benchmarks.yaml" else path.stem
    return BenchmarkDeclaration(name, path, data, problems)


class ModuleBenchmarkSource:
    """Implements :class:`~omphys.application.ports.benchmarks.BenchmarkSource`.

    Parameters
    ----------
    modules : ModuleSource
        Finds the installed modules (their manifests).
    """

    def __init__(self, modules: ModuleSource) -> None:
        """Store the module source."""
        self._modules = modules

    def declarations(self) -> list[BenchmarkDeclaration]:
        """One declaration per module that loaded, sorted by name."""
        found = []
        for discovered in self._modules.discover():
            manifest = discovered.manifest
            if manifest is None:
                continue
            if not manifest.benchmarks:
                found.append(BenchmarkDeclaration(manifest.name, None, None))
                continue
            package, _, relative = manifest.benchmarks.partition(":")
            try:
                resource = files(package).joinpath(relative)
            except (ModuleNotFoundError, TypeError) as error:
                problem = f"cannot find package {package!r} of {manifest.benchmarks!r}: {error}"
                found.append(BenchmarkDeclaration(manifest.name, None, None, (problem,)))
                continue
            path = Path(str(resource))
            if not path.is_file():
                problem = f"declared benchmarks {manifest.benchmarks!r} not found at {path}"
                found.append(BenchmarkDeclaration(manifest.name, path, None, (problem,)))
                continue
            declaration = file_declaration(path)
            found.append(
                BenchmarkDeclaration(manifest.name, path, declaration.data, declaration.problems)
            )
        return sorted(found, key=lambda d: d.suite)
