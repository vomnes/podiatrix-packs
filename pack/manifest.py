"""manifest.json: what the app downloads first, and checks every file against."""
import hashlib
import json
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


def write_manifest(out_dir: Path, sector: dict, extent: dict, built_at: str, sources: list, stats: dict,
                   checks: list) -> dict:
    files = []
    for name in sorted(FILE_LICENCES):
        p = out_dir / name
        if p.exists():
            files.append({'name': name, 'size': p.stat().st_size, 'sha256': sha256(p),
                          'licences': FILE_LICENCES[name]})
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
    (out_dir / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n',
                                           encoding='utf-8')
    return manifest
