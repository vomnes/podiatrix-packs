"""Vector tiles with Planetiler (OpenMapTiles profile): a light map, zoom ≤ 14.

Both MBTiles and PMTiles are written: the app tries both (M0, ADR-16), only
one will be kept.
"""
import subprocess

LAYERS = 'transportation,transportation_name,water,waterway,place,landcover'
MAX_ZOOM = 14


def planetiler(jar: str, osm: str, out: str, bounds, data_dir: str, tmp_dir: str, memory: str = '6g') -> None:
    w, s, e, n = bounds
    subprocess.run([
        'java', f'-Xmx{memory}', '-jar', jar,
        f'--osm-path={osm}', f'--output={out}', '--force',
        f'--only-layers={LAYERS}', f'--maxzoom={MAX_ZOOM}', '--render-maxzoom=14',
        f'--bounds={w},{s},{e},{n}',
        '--download', f'--download-dir={data_dir}', f'--tmpdir={tmp_dir}',
        '--nodemap-type=sparsearray', '--storage=mmap',
    ], check=True)
