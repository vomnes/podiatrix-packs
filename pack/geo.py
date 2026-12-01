"""Small geometry helpers."""
import math

import numpy as np
from pyproj import Transformer

_R = 6371008.8


def haversine_m(lat1, lon1, lat2, lon2):
    """Great-circle distance in metres (scalars or numpy arrays)."""
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(np.asarray(lon2) - np.asarray(lon1))
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * _R * np.arcsin(np.minimum(1, np.sqrt(a)))


def to_projected(crs: str):
    return Transformer.from_crs('EPSG:4326', crs, always_xy=True)


def to_wgs84(crs: str):
    return Transformer.from_crs(crs, 'EPSG:4326', always_xy=True)


def micro(deg) -> int:
    return int(round(deg * 1e6))


def square_around(lat: float, lon: float, side_m: float, crs: str):
    """(west, south, east, north) in degrees of a square of side_m metres, drawn in [crs]."""
    x, y = to_projected(crs).transform(lon, lat)
    back = to_wgs84(crs)
    h = side_m / 2
    lons, lats = back.transform([x - h, x + h, x + h, x - h], [y - h, y - h, y + h, y + h])
    return min(lons), min(lats), max(lons), max(lats)


assert math.isclose(haversine_m(48.0, 2.0, 48.01, 2.0), 1111.95, abs_tol=1)
