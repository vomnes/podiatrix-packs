"""OSM extracts: merged, made a snapshot (one version per object), clipped to
the extent, with osmium-tool."""
import subprocess


def run(*args: str) -> None:
    subprocess.run(['osmium', *args], check=True)


def merge_snapshot(inputs: list[str], out: str, work: str) -> None:
    """Merges overlapping regional extracts. Two extracts of different days can
    hold two versions of an object: time-filter keeps the latest one."""
    if len(inputs) == 1:
        run('cat', inputs[0], '-o', out, '--overwrite')
        return
    merged = f'{work}/merged.osm.pbf'
    run('merge', *inputs, '-o', merged, '--overwrite')
    run('time-filter', merged, '-o', out, '--overwrite')


def boundaries(src: str, out: str) -> None:
    """Administrative boundaries only, with their member ways and nodes."""
    run('tags-filter', src, 'r/boundary=administrative', '-o', out, '--overwrite')


def clip(src: str, polygon_geojson: str, out: str) -> None:
    """Everything inside the extent; ways crossing its edge kept whole."""
    run('extract', '-p', polygon_geojson, '--strategy', 'complete_ways', '--set-bounds', src, '-o', out,
        '--overwrite')
