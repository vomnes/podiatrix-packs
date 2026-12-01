"""Which OSM ways a car may drive, in which direction, and how fast.

Speeds (km/h): OSM maxspeed × 0.85 when tagged, else the defaults below
(initial values, to calibrate against real rounds). Tracks are excluded.
"""
import re

DEFAULT_KMH = {
    'motorway': 110, 'trunk': 90, 'primary': 70, 'secondary': 65, 'tertiary': 55,
    'unclassified': 45, 'residential': 30, 'living_street': 15, 'service': 15,
    'motorway_link': 50, 'trunk_link': 50, 'primary_link': 50, 'secondary_link': 50, 'tertiary_link': 50,
}
MAXSPEED_FACTOR = 0.85

# A point may snap to these roads (residential to primary), never to a
# motorway, a trunk or their links.
SNAPPABLE = {'residential', 'unclassified', 'tertiary', 'secondary', 'primary'}

# Access values that close a road to cars (as in OSRM's car profile, so the
# comparison with OSRM checks our graph building, not a different policy).
_CLOSED = {'no', 'private', 'agricultural', 'forestry', 'emergency', 'psv', 'bus', 'military', 'delivery'}
_ACCESS_KEYS = ('motorcar', 'motor_vehicle', 'vehicle', 'access')

_FR_ZONES = {'fr:urban': 50, 'fr:rural': 80, 'fr:motorway': 130, 'fr:zone30': 30, 'fr:zone20': 20,
             'fr:walk': 6, 'walk': 6, 'fr:living_street': 20}


def is_car_road(tags) -> bool:
    highway = tags.get('highway')
    if highway not in DEFAULT_KMH:
        return False                     # track, path, cycleway, construction…
    if tags.get('area') == 'yes' or tags.get('impassable') == 'yes':
        return False
    if tags.get('service') == 'emergency_access':
        return False
    for key in _ACCESS_KEYS:            # the most specific key decides
        value = tags.get(key)
        if value is not None:
            return value.split(';')[0].strip() not in _CLOSED
    return True


def oneway(tags):
    """1: along the way, -1: against it, 0: both ways, None: not usable (reversible)."""
    value = tags.get('oneway:motorcar') or tags.get('oneway:motor_vehicle') or tags.get('oneway')
    if value in ('yes', '1', 'true'):
        return 1
    if value in ('-1', 'reverse'):
        return -1
    if value in ('reversible', 'alternating'):
        return None
    if value in ('no', '0', 'false'):
        return 0
    if tags.get('highway') in ('motorway', 'motorway_link') or tags.get('junction') in ('roundabout', 'circular'):
        return 1
    return 0


def parse_maxspeed(value):
    """km/h, or None when the value says nothing usable ("signals", "none")."""
    if not value:
        return None
    v = value.strip().lower().split(';')[0].strip()
    if v in _FR_ZONES:
        return _FR_ZONES[v]
    m = re.fullmatch(r'(\d+(?:\.\d+)?)\s*(km/h|kmh|kph|mph)?', v)
    if not m:
        return None
    speed = float(m.group(1)) * (1.609344 if m.group(2) == 'mph' else 1)
    return speed if 1 <= speed <= 200 else None


def speed_kmh(tags) -> float:
    tagged = parse_maxspeed(tags.get('maxspeed'))
    if tagged is not None:
        return tagged * MAXSPEED_FACTOR
    return float(DEFAULT_KMH[tags['highway']])


def tenths_of_second(meters: float, kmh: float) -> int:
    """Driving time of one segment, at least one tenth (never a zero time)."""
    return max(1, round(meters / (kmh / 3.6) * 10))
