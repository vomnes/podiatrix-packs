"""Where the open data comes from, and its download.

- OSM: Geofabrik regional extracts, found by id in index-v1-nogeom.json (their
  paths changed once already: never hard-coded).
- BAN: adresse.data.gouv.fr, addresses and lieux-dits (beta) per département.
"""
import hashlib
import json
import time
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path

GEOFABRIK_INDEX = 'https://download.geofabrik.de/index-v1-nogeom.json'
BAN_ADDRESSES = 'https://adresse.data.gouv.fr/data/ban/adresses/latest/csv/adresses-{dep}.csv.gz'
BAN_LIEUX_DITS = 'https://adresse.data.gouv.fr/data/ban/adresses/latest/csv/lieux-dits-{dep}-beta.csv.gz'
USER_AGENT = 'podiatrix-packs (open data pack builder)'


def geofabrik_urls(index: dict, region_id: str) -> dict:
    """The pbf and poly URLs of a region of the Geofabrik index."""
    for feature in index.get('features', []):
        p = feature.get('properties', {})
        if p.get('id') == region_id:
            urls = p['urls']
            pbf = urls['pbf']
            poly = urls.get('poly') or pbf.replace('-latest.osm.pbf', '.poly')
            return {'id': region_id, 'name': p.get('name', region_id), 'pbf': pbf, 'poly': poly}
    close = sorted(f['properties']['id'] for f in index.get('features', [])
                   if region_id.split('-')[0] in f['properties']['id'])
    raise LookupError(f'Geofabrik region "{region_id}" not in the index (close: {", ".join(close[:10])})')


def fetch_json(url: str, tries: int = 4) -> dict:
    """A small JSON file (the Geofabrik index), retried like the downloads."""
    for attempt in range(tries):
        try:
            with _open(url) as r:
                return json.load(r)
        except OSError:
            if attempt == tries - 1:
                raise
            time.sleep(10 * 2 ** attempt)


def _open(url: str):
    return urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': USER_AGENT}), timeout=120)


def download(url: str, dest: Path, tries: int = 4) -> dict:
    """Downloads url to dest (retried), returns what the manifest records."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(tries):
        try:
            h = hashlib.sha256()
            with _open(url) as r, open(dest, 'wb') as f:
                modified = r.headers.get('Last-Modified')
                while chunk := r.read(1 << 20):
                    f.write(chunk)
                    h.update(chunk)
            date = parsedate_to_datetime(modified).strftime('%Y-%m-%dT%H:%M:%SZ') if modified else None
            return {'url': url, 'last_modified': date, 'size': dest.stat().st_size, 'sha256': h.hexdigest()}
        except OSError:
            if attempt == tries - 1:
                raise
            time.sleep(10 * 2 ** attempt)
