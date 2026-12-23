"""``SensitivityEngine`` adapter for SALib (MIT), the optional extra ``omphys[uq]`` (ADR 0058)."""

from __future__ import annotations

from collections.abc import Sequence
from importlib import import_module, metadata
from typing import Any

from omphys.application.ports.sensitivity import SensitivityIndex, SensitivityUnavailableError
from omphys.domain.sweep import Method, SensitivityStudy

INSTALL_HINT = 'sensitivity studies need SALib: pip install "omphys[uq]"'


def _salib(module: str) -> Any:
    """Import a SALib module late: the package installs and starts without it."""
    try:
        return import_module(f"SALib.{module}")
    except ImportError as error:
        raise SensitivityUnavailableError(f"{INSTALL_HINT} ({error})") from error


def _problem(study: SensitivityStudy) -> dict[str, Any]:
    """Describe the unit cube to SALib; the distributions are applied by the domain."""
    names = list(study.names)
    return {"num_vars": len(names), "names": names, "bounds": [[0.0, 1.0]] * len(names)}


def _generator(study: SensitivityStudy) -> Any:
    """Return a new generator: SALib's Sobol analysis takes an integer seed 0 as "no seed"."""
    import numpy as np

    return np.random.default_rng(study.seed)


class SalibSensitivityEngine:
    """Sobol indices (Saltelli's design) and Morris screening with SALib."""

    def version(self) -> str:
        """Return ``SALib <version>``; raise when SALib is not installed."""
        _salib("util")
        return f"SALib {metadata.version('SALib')}"

    def design(self, study: SensitivityStudy) -> list[tuple[float, ...]]:
        """Draw the design: a scrambled Sobol sequence crossed by Saltelli, or trajectories."""
        if study.method is Method.SOBOL:
            rows = _salib("sample.sobol").sample(
                _problem(study),
                study.samples,
                calc_second_order=study.second_order,
                seed=_generator(study),
            )
        else:
            rows = _salib("sample.morris").sample(
                _problem(study), study.samples, num_levels=study.levels, seed=_generator(study)
            )
        return [tuple(float(p) for p in row) for row in rows]

    def analyse(
        self,
        study: SensitivityStudy,
        design: Sequence[Sequence[float]],
        values: Sequence[float],
    ) -> tuple[SensitivityIndex, ...]:
        """Estimate the indices, with bootstrap confidence intervals."""
        import numpy as np

        y = np.array(values, dtype=float)
        common = {
            "num_resamples": study.resamples,
            "conf_level": study.confidence,
            "print_to_console": False,
            "seed": _generator(study),
        }
        if study.method is Method.MORRIS:
            found = _salib("analyze.morris").analyze(
                _problem(study),
                np.array(design, dtype=float),
                y,
                num_levels=study.levels,
                **common,
            )
            return tuple(
                SensitivityIndex(
                    index,
                    name,
                    float(found[index][i]),
                    float(found["mu_star_conf"][i]) if index == "mu_star" else None,
                )
                for index in ("mu_star", "mu", "sigma")
                for i, name in enumerate(study.names)
            )
        found = _salib("analyze.sobol").analyze(
            _problem(study), y, calc_second_order=study.second_order, **common
        )
        indices = [
            SensitivityIndex(index, name, float(found[index][i]), float(found[f"{index}_conf"][i]))
            for index in ("S1", "ST")
            for i, name in enumerate(study.names)
        ]
        if study.second_order:
            indices += [
                SensitivityIndex(
                    "S2", a, float(found["S2"][i][j]), float(found["S2_conf"][i][j]), b
                )
                for i, a in enumerate(study.names)
                for j, b in enumerate(study.names)
                if i < j
            ]
        return tuple(indices)
