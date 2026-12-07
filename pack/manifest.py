"""manifest.json: what the app downloads first, and checks every file against.

Each file is listed with its name, size and sha256 as installed on the phone,
and with what to download: the same file gzipped when that saves at least 10 %
(ban.sqlite, graph.bin), else the file itself (the tiles are compressed
already). The app downloads `download.name`, checks `download.sha256`,
decompresses if `download.compression` is "gzip", then checks `sha256`.

Everything to publish (flat) lands in <out>/download/: manifest.json and one
download per file.
"""
import gzip
import hashlib
import json
import os
import shutil
from pathlib import Path

FORMAT_VERSION = 1

LICENCES = {
    'osm': {'name': 'Open Database License (ODbL) 1.0', 'url': 'https://opendatacommons.org/licenses/odbl/1-0/',
            'attribution': '© OpenStreetMap contributors'},
    'openmaptiles': {'name': 'OpenMapTiles schema (CC-BY 4.0)', 'url': 'https://github.com/openmaptiles/openmaptiles',
                     'attribution': '© OpenMapTiles'},
    'ban': {'name': 'Licence Ouverte / Etalab 2.0', 'url': 'https://www.etalab.gouv.fr/licence-ouverte-open-licence/',
            'attribution': 'Base Adresse Nationale (adresse.data.gouv.fr)'},
}

FILE_LICENCES = {
    'extent.geojson': ['osm'],
    'graph.bin': ['osm'],
    'ban.sqlite': ['ban'],
    'map.mbtiles': ['osm', 'openmaptiles'],
    'map.pmtiles': ['osm', 'openmaptiles'],
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


MIN_GAIN = 0.10     # gzip a file for the download only if it saves at least 10 %


def prepare_download(src: Path, dest_dir: Path) -> dict:
    """The file to publish for src: src.gz (reproducible: no name, no date in
    the header) when it is worth it, else src itself."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    gz = dest_dir / (src.name + '.gz')
    with open(src, 'rb') as f, open(gz, 'wb') as raw, \
            gzip.GzipFile(filename='', mode='wb', fileobj=raw, compresslevel=9, mtime=0) as z:
        shutil.copyfileobj(f, z, 1 << 20)
    if gz.stat().st_size <= (1 - MIN_GAIN) * src.stat().st_size:
        target, compression = gz, 'gzip'
    else:
        gz.unlink()
        target, compression = dest_dir / src.name, None
        target.unlink(missing_ok=True)
        try:
            os.link(src, target)
        except OSError:
            shutil.copyfile(src, target)
    return {'name': target.name, 'compression': compression, 'size': target.stat().st_size,
            'sha256': sha256(target)}


def write_manifest(out_dir: Path, sector: dict, extent: dict, built_at: str, sources: list, stats: dict,
                   checks: list) -> dict:
    download_dir = out_dir / 'download'
    if download_dir.exists():
        shutil.rmtree(download_dir)
    files = []
    for name in sorted(FILE_LICENCES):
        p = out_dir / name
        if p.exists():
            files.append({'name': name, 'size': p.stat().st_size, 'sha256': sha256(p),
                          'licences': FILE_LICENCES[name], 'download': prepare_download(p, download_dir)})
    manifest = {
        'format_version': FORMAT_VERSION,
        'sector': sector,
        'extent': extent,
        'built_at': built_at,
        'sources': sources,
        'licences': LICENCES,
        'files': files,
        'stats': stats,
        'checks': [{'name': c['name'], 'ok': c['ok'], 'details': c['details']} for c in checks],
    }
    text = json.dumps(manifest, ensure_ascii=False, indent=2) + '\n'
    download_dir.mkdir(parents=True, exist_ok=True)
    for d in (out_dir, download_dir):
        (d / 'manifest.json').write_text(text, encoding='utf-8')
    return manifest
