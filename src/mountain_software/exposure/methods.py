"""The two methods, as pure maths: no database, no files, no clock.

B0, the baseline: the fraction of hours a slope faces away from the wind.

M1, the terrain index. For every hour with wind above the threshold:

    transport q  = ((wind / threshold) ^ 4  -  1)  *  snow supply
    snow supply  = 0.2 + 0.8 * min(1, fresh snow of the last 72 h / 20 cm)
    shelter      = sin(Sx for that wind direction)      -1 exposed .. +1 sheltered

    loading += q * shelter    where the point is sheltered
    scour   += q * -shelter   where it is exposed
    net      = loading - scour

There is no gradual time decay. Old weather fades in one way only: snowfall counts as fresh for
``fresh_snow_hours`` and then drops out. A decay curve is deliberately left for later (D76).

Missing is not zero: an hour without wind is not scored, and a point with no scored hour gets None.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import timedelta

import numpy as np

from ..geo import angular_difference_deg
from .weather import WIND_COLUMNS, HourlyWeather

B0_VERSION = "b0-aspect-v1"
# v6: lead-0 snowfall gap filled from the previous published run (D75). v7: 10 m wind when 700 hPa lies below
# the model ground, and every point of a target is scored over the same hours (D87).
M1_VERSION = "m1-sx-transport-v7"


@dataclass(frozen=True)
class ExposureParams:
    """Every setting of both methods. Stored with each run, so a score can be explained later."""

    # B0: leeward if aspect is within this many degrees of the downwind direction.
    b0_half_window_deg: float = 45.0
    # M1: which model wind drives transport. "blend" (default) = 10 m and
    # 700 hPa wind mixed by each point's height between the model surface
    # and the 700 hPa height. "700hPa" = free-atmosphere wind
    # near ridge-top height; "10m" = wind 10 m above the smoothed
    # model surface, which in these valleys rarely exceeds 20 km/h; "hybrid"
    # = 700 hPa speed with 10 m direction.
    wind_level: str = "blend"
    # M1: hourly wind (km/h) below which no snow is assumed to move.
    # The threshold is applied to ridge-top (700 hPa) wind by default. The
    # Avalanche Canada classes below describe ridge-top wind, which is why
    # they fit; Li & Pomeroy is a 10 m surface value, given for comparison.
    # Avalanche Canada: light wind (1-25 km/h) moves little snow; moderate
    # (25-40 km/h) is most conducive to wind slabs. Li & Pomeroy (1997) give
    # 7.7 m/s (28 km/h) mean for dry snow at 10 m over flat ground.
    transport_threshold_kmh: float = 25.0
    # M1: total blowing-snow transport grows with about the 4th power of wind
    # speed (Pomeroy, Gray & Landine 1991, via Pomeroy & Brun 2001).
    transport_exponent: float = 4.0
    # M1: fresh snow (cm) over the previous 72 h that counts as "full supply";
    # older snow still supplies a little (``old_snow_supply``).
    fresh_snow_full_cm: float = 20.0
    fresh_snow_hours: int = 72
    old_snow_supply: float = 0.2
    # M1: Sx search distance (must exist in route_point_sx). Winstral et al.
    # (2002) found 100 m best on a fine DEM; on a 30 m DEM that is only 3
    # cells, so 300 m (the MeteoIO/CHM default) is used, 100 m as a check.
    sx_dmax_m: float = 300.0
    # Window: hours before the as-of time that are summed.
    window_hours: int = 72
    # A run is published 1-3 h after its nominal time (Open-Meteo docs for
    # regional models). A run only counts as known once this lag has passed.
    publication_lag_hours: float = 3.0
    model: str = "gem_hrdps_continental"

    def __post_init__(self) -> None:
        """Refuse settings the formulas cannot work with, by name, before any scoring starts."""
        # Written as "not (x > 0)" so that NaN is refused too.
        positive = ("transport_threshold_kmh", "transport_exponent", "fresh_snow_full_cm", "sx_dmax_m", "window_hours")
        problems = [f"{name} must be more than 0" for name in positive if not getattr(self, name) > 0]
        problems += [f"{name} must not be negative" for name in ("fresh_snow_hours", "publication_lag_hours")
                     if not getattr(self, name) >= 0]
        if not 0 <= self.old_snow_supply <= 1:
            problems.append("old_snow_supply must be between 0 and 1")
        if not 0 < self.b0_half_window_deg <= 180:
            problems.append("b0_half_window_deg must be between 0 and 180")
        if self.wind_level not in WIND_COLUMNS:
            problems.append(f"wind_level must be one of {', '.join(WIND_COLUMNS)}")
        if problems:
            raise ValueError(f"exposure settings: {'; '.join(problems)}")


# --- B0: aspect only ---------------------------------------------------------------------------

def b0_leeward(aspect_deg: float | None, wind_from_deg: float | None, half_window_deg: float) -> bool | None:
    """True if the slope faces downwind (within ``half_window_deg``).

    Wind FROM 270 (west) blows TOWARDS 90 (east); an east-facing slope is
    leeward. Flat ground (no aspect) or calm (no direction) gives None.
    """
    if aspect_deg is None or wind_from_deg is None:
        return None
    downwind = (wind_from_deg + 180.0) % 360.0
    return angular_difference_deg(aspect_deg, downwind) <= half_window_deg


# --- M1: terrain and transport ----------------------------------------------------------------

def transport_potential(wind_kmh: float | None, threshold_kmh: float, exponent: float) -> float:
    """Relative amount of snow the wind could move in one hour (0 if calm).

    (U / Ut)^n - 1 above the threshold Ut: zero at the threshold, then
    growing with the n-th power of wind speed (n = 4 for total transport).
    """
    if wind_kmh is None or wind_kmh <= threshold_kmh:
        return 0.0
    return (wind_kmh / threshold_kmh) ** exponent - 1.0


def snow_supply(recent_snowfall_cm: float, full_cm: float, old_snow: float) -> float:
    """0..1: how much loose snow is available to blow around."""
    return old_snow + (1.0 - old_snow) * min(1.0, max(0.0, recent_snowfall_cm) / full_cm)


def sx_for_direction(sx_by_dir: dict[float, float], wind_from_deg: float) -> float | None:
    """Sx for any direction, interpolated between the stored 10° directions."""
    if not sx_by_dir:
        return None
    dirs = sorted(sx_by_dir)
    step = dirs[1] - dirs[0] if len(dirs) > 1 else 360.0
    lo = (math.floor(wind_from_deg / step) * step) % 360.0
    hi = (lo + step) % 360.0
    if lo not in sx_by_dir or hi not in sx_by_dir:
        nearest = min(dirs, key=lambda d: angular_difference_deg(d, wind_from_deg))
        return sx_by_dir[nearest]
    f = ((wind_from_deg - lo) % 360.0) / step
    a, b = sx_by_dir[lo], sx_by_dir[hi]
    if a is None or b is None:
        return a if b is None else b
    return a + (b - a) * f


@dataclass
class PointResult:
    """Both methods' raw scores for one point over one window."""

    seq: int
    b0_leeward_fraction: float | None
    m1_loading: float
    m1_scour: float
    m1_net: float | None  # None: no hour with usable wind, which is not the same as no transport
    hours_used: int
    hours_stitched: int


def score_point(
    weather: list[HourlyWeather],
    aspect_deg: float | None,
    sx_by_dir: dict[float, float],
    p: ExposureParams,
    snow_history: list[HourlyWeather] | None = None,
) -> PointResult:
    """B0 and M1 for one route point over one window of hourly weather.

    ``snow_history`` holds the hours before the window, so the fresh-snow
    memory is complete from the first scored hour.
    """
    loading = scour = 0.0
    lee_weight = total_weight = 0.0
    snowfall = [(w.valid_time, w.snowfall_cm or 0.0) for w in (snow_history or []) + weather]
    used = stitched = 0
    for w in weather:
        if w.wind_speed_kmh is None or w.wind_from_deg is None:
            continue
        used += 1
        stitched += w.product == "historical_stitched"
        recent = sum(s for t, s in snowfall if w.valid_time - timedelta(hours=p.fresh_snow_hours) < t <= w.valid_time)
        q = transport_potential(w.wind_speed_kmh, p.transport_threshold_kmh, p.transport_exponent)
        q *= snow_supply(recent, p.fresh_snow_full_cm, p.old_snow_supply)
        lee = b0_leeward(aspect_deg, w.wind_from_deg, p.b0_half_window_deg)
        if lee is not None:
            total_weight += 1.0
            lee_weight += 1.0 if lee else 0.0
        sxv = sx_for_direction(sx_by_dir, w.wind_from_deg)
        if sxv is None or q == 0.0:
            continue
        shelter = math.sin(math.radians(sxv))  # -1..1, 0 = level upwind
        if shelter > 0:
            loading += q * shelter
        else:
            scour += q * -shelter
    return PointResult(
        seq=-1,
        b0_leeward_fraction=(lee_weight / total_weight) if total_weight else None,
        m1_loading=loading,
        m1_scour=scour,
        m1_net=(loading - scour) if used else None,
        hours_used=used,
        hours_stitched=stitched,
    )


def relative_rank(values: list[float | None]) -> list[float | None]:
    """Turn raw scores into 0..1 ranks within the set (ties share a rank).

    If every value is the same there is nothing to rank, so all ranks are
    None ("not informative") rather than a misleading 0.5.
    """
    finite = [v for v in values if v is not None and math.isfinite(v)]
    if not finite or (len(finite) > 1 and max(finite) == min(finite)):
        return [None] * len(values)
    arr = np.array(finite)
    out = []
    for v in values:
        if v is None or not math.isfinite(v):
            out.append(None)
        elif len(arr) == 1:
            out.append(0.5)
        else:
            below = float(np.sum(arr < v))
            equal = float(np.sum(arr == v))
            out.append((below + (equal - 1) / 2) / (len(arr) - 1))
    return out
