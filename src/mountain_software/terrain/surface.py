"""Sx for every cell of a DEM window at once (P6-08).

``features.sx`` walks the rays of one point. Here the whole grid takes each
step together: "the height 90 m upwind of every cell" is the same grid
shifted by 90 m, so one shift replaces tens of thousands of walks. The
numbers are the same as the scalar function's (a test compares them).
"""

from __future__ import annotations

import math

import numpy as np

METHOD_VERSION = "terrain-surface-v1"


def _shifted(padded: np.ndarray, pad: int, shape: tuple[int, int], d_row: float, d_col: float) -> np.ndarray:
    """Bilinear height at (row + d_row, col + d_col) for every cell; NaN outside the window."""
    r0, c0 = math.floor(d_row), math.floor(d_col)
    fr, fc = d_row - r0, d_col - c0
    out = np.zeros(shape)
    for dr, wr in ((0, 1 - fr), (1, fr)):
        for dc, wc in ((0, 1 - fc), (1, fc)):
            if wr * wc < 1e-9:  # a neighbour with no weight must not bring in its NaN
                continue
            r, c = pad + r0 + dr, pad + c0 + dc
            out += wr * wc * padded[r : r + shape[0], c : c + shape[1]]
    return out


def sx_grid(z: np.ndarray, res_m: float, wind_from_grid_deg: list[float], dmax_m: float,
            window_deg: float = 30.0, increment_deg: float = 5.0) -> np.ndarray:
    """Sx in degrees, shape (directions, rows, cols), as :func:`features.sx` gives per point.

    Cells closer to the window's edge than ``dmax_m`` are NaN: part of their upwind ground lies
    outside the window, so their value would be biased.
    """
    steps = int(math.floor(dmax_m / res_m + 1e-9))
    pad = steps + 2
    padded = np.pad(z.astype("float64"), pad, constant_values=np.nan)
    offsets = [-window_deg / 2 + k * increment_deg for k in range(int(round(window_deg / increment_deg)) + 1)]
    rays: dict[float, np.ndarray] = {}

    def ray(deg: float) -> np.ndarray:
        key = round(deg % 360.0, 6)
        if key not in rays:
            theta = math.radians(key)
            best = np.full(z.shape, -np.inf)
            alive = np.isfinite(z)
            for k in range(1, steps + 1):
                zj = _shifted(padded, pad, z.shape, -math.cos(theta) * k, math.sin(theta) * k)
                alive &= np.isfinite(zj)  # the scalar walk stops at the first missing height
                best = np.where(alive, np.fmax(best, (zj - z) / (k * res_m)), best)
            rays[key] = np.where(np.isfinite(best), np.degrees(np.arctan(best)), np.nan)
        return rays[key]

    out = np.empty((len(wind_from_grid_deg), *z.shape), dtype="float32")
    for i, d in enumerate(wind_from_grid_deg):
        stack = np.stack([ray(d + o) for o in offsets])
        n = np.isfinite(stack).sum(axis=0)
        total = np.nansum(stack, axis=0)
        out[i] = np.where(n > 0, total / np.maximum(n, 1), np.nan)
    edge = int(math.ceil(dmax_m / res_m))
    keep = np.zeros(z.shape, dtype=bool)
    keep[edge : z.shape[0] - edge, edge : z.shape[1] - edge] = True
    out[:, ~keep] = np.nan
    return out
