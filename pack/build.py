"""Builds the pack of a sector, runs its quality gates, writes its manifest
and report. Exit code 1 when a gate fails (the pack is then not published).

    python -m pack.build --sector sectors/91.json --work /mnt/work --out out --mini-out out-mini \
        --planetiler planetiler.jar

Local inputs (tests, offline runs): --osm FILE… --region-poly FILE… --ban-dir DIR, and
--skip-tiles / --skip-osrm.
"""
import argparse
import datetime as dt
import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import shapely
from shapely.ops import unary_union

from . import ban, checks, osm, osrm, sources, tiles
from .extent import buffered, departments, read_poly, reproject, write_geojson
from .geo import square_around, to_projected
from .graph import build_graph, subgraph, write_graph
from .manifest import write_manifest
from .report import summary


class Steps:
    def __init__(self):
        self.done: list[tuple[str, float]] = []

    def run(self, name, fn, *args, **kwargs):
        print(f'::group::{name}', flush=True)
        t = time.monotonic()
        try:
            return fn(*args, **kwargs)
        finally:
            self.done.append((name, time.monotonic() - t))
            print('::endgroup::', flush=True)


def fetch_sources(sector: dict, work: Path, args) -> tuple[list[str], list[str], list, list]:
    """(pbf paths, poly paths, BAN files (dep, path, lieux-dits), manifest sources)."""
    recorded = []
    if args.osm:
        pbfs, polys = list(args.osm), list(args.region_poly or [])
        recorded.append({'name': 'OpenStreetMap (local files)', 'licence': 'ODbL 1.0',
                         'files': [{'path': Path(p).name} for p in pbfs]})
    else:
        # downloads live in work/sources/ (cached by the CI for the day), derived files elsewhere
        index = sources.fetch_json(sources.GEOFABRIK_INDEX, work / 'sources/geofabrik-index.json')
        pbfs, polys, files = [], [], []
        for region in sector['geofabrik_regions']:
            u = sources.geofabrik_urls(index, region)
            pbf, poly = work / f'sources/osm/{region}.osm.pbf', work / f'sources/osm/{region}.poly'
            files.append(sources.download(u['pbf'], pbf))
            files.append(sources.download(u['poly'], poly))
            pbfs.append(str(pbf))
            polys.append(str(poly))
        recorded.append({'name': 'OpenStreetMap (Geofabrik extracts)', 'licence': 'ODbL 1.0',
                         'attribution': '© OpenStreetMap contributors', 'index': sources.GEOFABRIK_INDEX,
                         'files': files})
    ban_files, ban_records = [], []
    for dep in sector['ban_departments']:
        for template, lieux_dits in ((sources.BAN_ADDRESSES, False), (sources.BAN_LIEUX_DITS, True)):
            url = template.format(dep=dep)
            name = url.rsplit('/', 1)[-1]
            if args.ban_dir:
                path = Path(args.ban_dir) / name
                ban_records.append({'path': name})
            else:
                path = work / 'sources/ban' / name
                ban_records.append(sources.download(url, path))
            ban_files.append((dep, str(path), lieux_dits))
    recorded.append({'name': 'Base Adresse Nationale', 'licence': 'Licence Ouverte / Etalab 2.0',
                     'attribution': 'adresse.data.gouv.fr', 'files': ban_records})
    return pbfs, polys, ban_files, recorded


def extent_checks(sector, extent, all_departments, polys) -> tuple[list[dict], list[str]]:
    crs = sector['projected_crs']
    fwd = to_projected(crs)
    out = []
    if polys:
        regions = unary_union([read_poly(p) for p in polys])
        outside = reproject(extent, fwd).difference(reproject(regions, fwd)).area
        out.append({'name': 'extent: inside the regional extracts', 'ok': outside < 1e4,
                    'details': f'{outside / 1e6:.3f} km² outside {", ".join(sector["geofabrik_regions"])}'})
    touching = sorted(code for code, geom in all_departments.items() if geom.intersects(extent))
    extra = sorted(set(touching) - set(sector['ban_departments']))
    unused = sorted(set(sector['ban_departments']) - set(touching))
    out.append({'name': 'extent: no other département touches it', 'ok': not extra,
                'details': f'touching: {", ".join(touching)}'
                           + (f'; NOT in the BAN list: {", ".join(extra)}' if extra else '')
                           + (f'; listed but not touching: {", ".join(unused)}' if unused else '')})
    return out, touching


def mini_pack(sector, graph, ban_db: Path, out: Path):
    m = sector['mini']
    bbox = square_around(m['center']['lat'], m['center']['lon'], m['side_m'], sector['projected_crs'])
    w, s, e, n = bbox
    lat, lon = graph.lat / 1e6, graph.lon / 1e6
    inside = (lat >= s) & (lat <= n) & (lon >= w) & (lon <= e)
    g, stats = subgraph(graph, inside)
    write_graph(g, out / 'graph.bin')
    addresses = ban.subset(str(ban_db), str(out / 'ban.sqlite'), bbox)
    return bbox, g, stats, addresses


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--sector', required=True)
    ap.add_argument('--work', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--mini-out', required=True)
    ap.add_argument('--osm', nargs='*')
    ap.add_argument('--region-poly', nargs='*')
    ap.add_argument('--ban-dir')
    ap.add_argument('--planetiler')
    ap.add_argument('--planetiler-version', default='')
    ap.add_argument('--tiles-data')
    ap.add_argument('--max-zoom', type=int, default=tiles.DEFAULT_MAX_ZOOM, choices=list(tiles.ZOOM_RANGE),
                    help='max zoom of the tiles (14 by default)')
    ap.add_argument('--buffer-km', type=float, help='width of the band around the département, in km '
                    '(0 to 30; default: the sector file, 15 km for the 91)')
    ap.add_argument('--skip-tiles', action='store_true')
    ap.add_argument('--skip-osrm', action='store_true')
    ap.add_argument('--report', default='report.md')
    args = ap.parse_args(argv)

    sector = json.loads(Path(args.sector).read_text(encoding='utf-8'))
    if args.buffer_km is not None:
        if not 0 <= args.buffer_km <= 30:
            ap.error('--buffer-km must be between 0 and 30')
        sector['buffer_m'] = round(args.buffer_km * 1000)
    code, crs = sector['code'], sector['projected_crs']
    work, out, mini_out = Path(args.work), Path(args.out), Path(args.mini_out)
    for d in (work, work / 'osm', out, mini_out):
        d.mkdir(parents=True, exist_ok=True)
    built_at = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    steps, gates, stats = Steps(), [], {}

    pbfs, polys, ban_files, recorded = steps.run('download', fetch_sources, sector, work, args)

    all_osm = str(work / 'osm/all.osm.pbf')
    steps.run('merge OSM extracts', osm.merge_snapshot, pbfs, all_osm, str(work / 'osm'))
    adm = str(work / 'osm/boundaries.osm.pbf')
    steps.run('boundaries', osm.boundaries, all_osm, adm)
    all_deps = steps.run('départements', departments, adm)
    if code not in all_deps:
        raise SystemExit(f'no boundary admin_level=6 ref:INSEE={code} in the extracts')
    extent = buffered(all_deps[code], sector['buffer_m'], crs)
    extent_geojson = work / 'extent.geojson'
    write_geojson(extent, extent_geojson)
    shutil.copy(extent_geojson, out / 'extent.geojson')
    found, touching = extent_checks(sector, extent, all_deps, polys)
    gates += found
    stats['departments_touching'] = touching

    sector_pbf = work / 'osm/sector.osm.pbf'
    steps.run('clip OSM to the extent', osm.clip, all_osm, str(extent_geojson), str(sector_pbf))

    graph, gstats = steps.run('graph.bin', build_graph, str(sector_pbf))
    write_graph(graph, out / 'graph.bin')
    stats.update(ways=gstats.ways, nodes=gstats.nodes, edges=gstats.edges,
                 nodes_before_scc=gstats.nodes_before, edges_before_scc=gstats.edges_before)
    gates += checks.check_graph(graph, gstats.largest_scc_share)

    bstats = steps.run('ban.sqlite', ban.build_ban, str(out / 'ban.sqlite'), ban_files, extent, code)
    stats.update(addresses=bstats.addresses, lieux_dits=bstats.lieux_dits,
                 ban_files=[vars(f) for f in bstats.files])
    gates += steps.run('address checks', checks.check_addresses, str(out / 'ban.sqlite'), bstats.department_ids, code)

    if not args.skip_osrm:
        def run_osrm():
            osrm_dir = work / 'osrm'
            osrm_dir.mkdir(exist_ok=True)
            shutil.copy(sector_pbf, osrm_dir / 'sector.osm.pbf')
            digest = osrm.prepare(str(osrm_dir), 'sector.osm.pbf')
            url = osrm.start(str(osrm_dir), 'sector.osm.pbf')
            try:
                found, dist = checks.check_osrm(graph, str(out / 'ban.sqlite'), code, url, crs)
            finally:
                osrm.stop()
            stats['osrm'] = {'image': digest, **{k: (round(v, 4) if isinstance(v, float) else v)
                                                for k, v in dist.items()}}
            return found
        gates += steps.run('OSRM comparison', run_osrm)

    bounds = extent.bounds
    if not args.skip_tiles:
        data = args.tiles_data or str(work / 'planetiler-data')
        for name in ('map.mbtiles', 'map.pmtiles'):
            steps.run(name, tiles.planetiler, args.planetiler, str(sector_pbf), str(out / name), bounds,
                      data, str(work / 'planetiler-tmp'), args.max_zoom)
        stats['tiles_max_zoom'] = args.max_zoom
        recorded.append({'name': 'Planetiler, OpenMapTiles profile', 'licence': 'schema CC-BY 4.0',
                         'attribution': '© OpenMapTiles', 'version': args.planetiler_version,
                         'layers': tiles.LAYERS, 'max_zoom': args.max_zoom})

    sector_info = {'code': code, 'name': sector['name']}
    extent_info = {'description': f'département {code} (OSM boundary admin_level=6, ref:INSEE={code}) '
                                  f'+ {sector["buffer_m"] / 1000:g} km, buffer computed in {crs}',
                   'buffer_m': sector['buffer_m'], 'crs': crs, 'bbox': [round(x, 6) for x in bounds],
                   'geometry': 'extent.geojson'}
    manifest = write_manifest(out, sector_info, extent_info, built_at, recorded, stats, gates)

    bbox, mini_graph, mini_stats, mini_addresses = steps.run('mini pack', mini_pack, sector, graph,
                                                             out / 'ban.sqlite', mini_out)
    m = sector['mini']
    mini_manifest = write_manifest(
        mini_out, {'code': f'{code}-mini', 'name': f'{m["name"]} (tests)'},
        {'description': f'square of {m["side_m"] / 1000:g} km around {m["name"]}, cut from the {code} pack',
         'bbox': [round(x, 6) for x in bbox]},
        built_at, recorded,
        {'addresses': mini_addresses, 'nodes': mini_stats.nodes, 'edges': mini_stats.edges}, [])

    report = summary(f'Pack {code}', manifest, steps.done, mini_manifest)
    Path(args.report).write_text(report, encoding='utf-8')
    print(report)
    failed = [g['name'] for g in gates if not g['ok']]
    if failed:
        print('FAILED: ' + '; '.join(failed), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
