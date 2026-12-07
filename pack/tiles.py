"""Vector tiles with Planetiler (OpenMapTiles profile): a light map.

Max zoom 14 by default (the last zoom that holds data in OpenMapTiles); 13
drops mostly service roads and paths and makes a much smaller file. The map
still zooms past it on the phone, by stretching the last tiles. The choice is
made on the phone in M0 b.

Both MBTiles and PMTiles are written: the app tries both (M0, ADR-16), only
one will be kept.
"""
import subprocess

LAYERS = 'transportation,transportation_name,water,waterway,place,landcover'
DEFAULT_MAX_ZOOM = 14
ZOOM_RANGE = range(10, 15)     # below 10 a street map makes no sense; OpenMapTiles stops at 14


def planetiler(jar: str, osm: str, out: str, bounds, data_dir: str, tmp_dir: str, max_zoom: int = DEFAULT_MAX_ZOOM,
               memory: str = '6g') -> None:
    if max_zoom not in ZOOM_RANGE:
        raise ValueError(f'max zoom {max_zoom} outside {ZOOM_RANGE.start}–{ZOOM_RANGE.stop - 1}')
    w, s, e, n = bounds
    subprocess.run([
        'java', f'-Xmx{memory}', '-jar', jar,
        f'--osm-path={osm}', f'--output={out}', '--force',
        f'--only-layers={LAYERS}', f'--maxzoom={max_zoom}', f'--render-maxzoom={max_zoom}',
        f'--bounds={w},{s},{e},{n}',
        '--download', f'--download-dir={data_dir}', f'--tmpdir={tmp_dir}',
        '--nodemap-type=sparsearray', '--storage=mmap',
    ], check=True)
