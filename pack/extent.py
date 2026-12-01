"""The extent of a pack: the département (OSM boundary, admin_level=6 and its
ref:INSEE) plus a band of buffer_m metres, the buffer computed in a projected
CRS (Lambert-93 for France). Never centred on a practice: its location would
be published (ADR-7).
"""
import json

import osmium
import shapely
from shapely import wkb
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

from .geo import to_projected, to_wgs84


def departments(osm_path: str) -> dict[str, shapely.Geometry]:
    """Every département boundary (admin_level=6 with a ref:INSEE) of the file,
    as WGS 84 (multi)polygons, by INSEE code."""
    factory = osmium.geom.WKBFactory()
    found: dict[str, list] = {}
    fp = osmium.FileProcessor(osm_path).with_areas().with_filter(osmium.filter.KeyFilter('boundary'))
    for obj in fp:
        if not isinstance(obj, osmium.osm.Area) or obj.from_way():
            continue
        tags = obj.tags
        if tags.get('boundary') != 'administrative' or tags.get('admin_level') != '6':
            continue
        code = tags.get('ref:INSEE')
        if not code:
            continue
        try:
            geom = wkb.loads(factory.create_multipolygon(obj), hex=True)
        except RuntimeError:
            continue                      # broken ring: an incomplete boundary at the edge of an extract
        found.setdefault(code, []).append(geom)
    return {code: unary_union(geoms) for code, geoms in found.items()}


def reproject(geom, transformer):
    """geom in another CRS (a pyproj Transformer, always_xy)."""
    return shapely.transform(geom, lambda x, y: transformer.transform(x, y), interleaved=False)


def buffered(boundary, buffer_m: float, crs: str, simplify_m: float = 25):
    """boundary + buffer_m metres, computed in crs, back to WGS 84."""
    fwd, back = to_projected(crs), to_wgs84(crs)
    projected = reproject(boundary, fwd)
    grown = projected.buffer(buffer_m, quad_segs=16).simplify(simplify_m)
    return reproject(grown, back)


def write_geojson(geom, path) -> None:
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'type': 'FeatureCollection', 'features': [
            {'type': 'Feature', 'properties': {}, 'geometry': mapping(geom)}]}, f)


def read_geojson(path):
    data = json.load(open(path, encoding='utf-8'))
    return unary_union([shape(f['geometry']) for f in data['features']])


def read_poly(path):
    """An Osmosis .poly file (Geofabrik region outlines) as a WGS 84 geometry."""
    lines = [l.strip() for l in open(path, encoding='utf-8') if l.strip()]
    rings, current, holes = [], None, []
    for line in lines[1:]:
        if line == 'END':
            if current is None:
                break                         # end of file
            (holes if current[0] else rings).append(current[1])
            current = None
        elif current is None:
            current = (line.startswith('!'), [])
        else:
            x, y = line.split()[:2]
            current[1].append((float(x), float(y)))
    outer = unary_union([shapely.Polygon(r).buffer(0) for r in rings])
    return outer.difference(unary_union([shapely.Polygon(h).buffer(0) for h in holes])) if holes else outer
