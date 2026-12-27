"""The steady rolls of ``run_study.py`` by another method, with NumPy only.

Stream function and deviation of the temperature from conduction, by collocation: Fourier along
the cell and Chebyshev across it, with Newton's method. No code of Omphys is used.

    python spectral.py
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

PRANDTL, WAVENUMBER = 0.71, 3.117


def chebyshev(n: int) -> tuple[Any, Any]:
    """Return ``n + 1`` points from 1 to 0 and the matrix of the derivative on them."""
    x = np.cos(np.pi * np.arange(n + 1) / n)
    c = np.r_[2, np.ones(n - 1), 2] * (-1.0) ** np.arange(n + 1)
    gap = x[:, None] - x[None, :]
    d = np.outer(c, 1 / c) / (gap + np.eye(n + 1))
    d -= np.diag(d.sum(axis=1))
    return (x + 1) / 2, 2 * d


def fourier(m: int) -> tuple[Any, Any, Any]:
    """Return ``m`` (even) points of a period and the matrices of two derivatives."""
    x = 2 * np.pi / WAVENUMBER * np.arange(m) / m
    k = np.fft.fftfreq(m, 1 / m)
    odd = np.where(np.abs(k) == m / 2, 0, k)  # the last mode has no first derivative
    identity = np.fft.fft(np.eye(m), axis=0)
    first = np.fft.ifft(1j * WAVENUMBER * odd[:, None] * identity, axis=0).real
    second = np.fft.ifft(-((WAVENUMBER * k[:, None]) ** 2) * identity, axis=0).real
    return x, first, second


def nusselt(steps: Sequence[float], m: int, n: int) -> dict[float, float]:
    """Return the Nusselt numbers with ``m`` points along the cell and ``n + 1`` across it.

    Each Rayleigh number of ``steps`` starts from the rolls of the one before.
    """
    x, dx, dxx = fourier(m)
    z, dz = chebyshev(n)
    along, across, one_x, one_z = dx, dz, np.eye(m), np.eye(n + 1)
    to_x, to_z = np.kron(along, one_z), np.kron(one_x, across)
    laplacian = np.kron(dxx, one_z) + np.kron(one_x, dz @ dz)
    size = m * (n + 1)
    rows = np.arange(size).reshape(m, n + 1)
    # u = psi_z, w = -psi_x; no slip at the two plates: psi = psi_z = 0, theta = 0
    held, slope = rows[:, [0, -1]].ravel(), rows[:, [1, -2]].ravel()
    grid_x, grid_z = np.meshgrid(x, z, indexing="ij")
    warm = np.sin(np.pi * grid_z) * np.cos(WAVENUMBER * grid_x)
    psi = (-3 * np.sin(np.pi * grid_z) ** 2 * np.sin(WAVENUMBER * grid_x)).ravel()
    theta = (0.2 * warm).ravel()
    found = {}
    for rayleigh in steps:
        for _ in range(40):
            u, w, vorticity = to_z @ psi, -(to_x @ psi), laplacian @ psi
            carried = u[:, None] * to_x + w[:, None] * to_z
            momentum = carried @ vorticity - PRANDTL * (laplacian @ vorticity)
            momentum += rayleigh * PRANDTL * (to_x @ theta)
            heat = carried @ theta - w - laplacian @ theta
            by_psi = carried @ laplacian - PRANDTL * laplacian @ laplacian
            by_psi += (to_x @ vorticity)[:, None] * to_z - (to_z @ vorticity)[:, None] * to_x
            heat_by_psi = (to_x @ theta)[:, None] * to_z - (to_z @ theta)[:, None] * to_x + to_x
            matrix = np.block(
                [[by_psi, rayleigh * PRANDTL * to_x], [heat_by_psi, carried - laplacian]]
            )
            residual = np.r_[momentum, heat]
            matrix[held], residual[held] = 0, psi[held]
            matrix[held, held] = 1
            matrix[slope] = 0
            matrix[slope, :size] = to_z[held]
            residual[slope] = (to_z @ psi)[held]
            matrix[size + held], residual[size + held] = 0, theta[held]
            matrix[size + held, size + held] = 1
            scale = np.abs(matrix).max(axis=1)
            # the rolls may stand anywhere along the cell: the step has no part that moves them
            moved = np.r_[to_x @ psi, to_x @ theta]
            moved /= np.linalg.norm(moved)
            step = np.linalg.solve(
                matrix / scale[:, None] + np.outer(moved, moved), -residual / scale
            )
            psi, theta = psi + step[:size], theta + step[size:]
            if np.abs(step[size:]).max() < 1e-10:
                break
        else:
            raise SystemExit(f"no convergence at Ra {rayleigh}")
        found[rayleigh] = float(1 - (dz[-1] @ theta.reshape(m, n + 1).mean(axis=0)))
    return found


def main() -> None:
    """Print the Nusselt numbers on two grids."""
    steps = (2500, 3500, 5000, 7000, 10000)
    coarse, fine = nusselt(steps, 16, 20), nusselt(steps, 24, 26)
    for rayleigh in steps:
        print(f"Ra {rayleigh}: Nu {coarse[rayleigh]:.6f}, {fine[rayleigh]:.6f}")


if __name__ == "__main__":
    main()
