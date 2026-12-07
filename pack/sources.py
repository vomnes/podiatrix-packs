"""Where the open data comes from, and its download.

- OSM: Geofabrik regional extracts, found by id in index-v1-nogeom.json (their
  paths changed once already: never hard-coded).
- BAN: adresse.data.gouv.fr, addresses and lieux-dits (beta) per département.
"""
import hashlib
import json
import socket
import time
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path

GEOFABRIK_INDEX = 'https://download.geofabrik.de/index-v1-nogeom.json'
BAN_ADDRESSES = 'https://adresse.data.gouv.fr/data/ban/adresses/latest/csv/adresses-{dep}.csv.gz'
BAN_LIEUX_DITS = 'https://adresse.data.gouv.fr/data/ban/adresses/latest/csv/lieux-dits-{dep}-beta.csv.gz'
USER_AGENT = 'podiatrix-packs (open data pack builder)'

# IPv4 first: some CI runners resolve IPv6 addresses they cannot reach
# ("Network is unreachable"). IPv6 is still tried when IPv4 fails.
_getaddrinfo = socket.getaddrinfo


def _ipv4_first(*args, **kwargs):
    return sorted(_getaddrinfo(*args, **kwargs), key=lambda r: r[0] != socket.AF_INET)


socket.getaddrinfo = _ipv4_first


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


def fetch_json(url: str, cache: Path | None = None, tries: int = 4) -> dict:
    """A small JSON file (the Geofabrik index), retried like the downloads;
    kept in cache (a file) when given, so a rebuild the same day asks nothing."""
    if cache is not None and cache.exists():
        return json.loads(cache.read_text(encoding='utf-8'))
    for attempt in range(tries):
        try:
            with _open(url) as r:
                data = json.load(r)
            if cache is not None:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps(data), encoding='utf-8')
            return data
        except OSError:
            if attempt == tries - 1:
                raise
            time.sleep(10 * 2 ** attempt)


def _open(url: str):
    return urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': USER_AGENT}), timeout=120)


def download(url: str, dest: Path, tries: int = 4) -> dict:
    """Downloads url to dest (retried), returns what the manifest records.

    A file already downloaded (dest and its .source.json, e.g. restored from the
    CI cache of the day) is reused: nothing is asked to the server again."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    record = dest.with_name(dest.name + '.source.json')
    if dest.exists() and record.exists():
        known = json.loads(record.read_text(encoding='utf-8'))
        if known.get('url') == url and known.get('size') == dest.stat().st_size:
            return {**known, 'reused': True}
    for attempt in range(tries):
        try:
            h = hashlib.sha256()
            with _open(url) as r, open(dest, 'wb') as f:
                modified = r.headers.get('Last-Modified')
                while chunk := r.read(1 << 20):
                    f.write(chunk)
                    h.update(chunk)
            date = parsedate_to_datetime(modified).strftime('%Y-%m-%dT%H:%M:%SZ') if modified else None
            info = {'url': url, 'last_modified': date, 'size': dest.stat().st_size, 'sha256': h.hexdigest()}
            record.write_text(json.dumps(info), encoding='utf-8')
            return info
        except OSError:
            if attempt == tries - 1:
                raise
            time.sleep(10 * 2 ** attempt)
