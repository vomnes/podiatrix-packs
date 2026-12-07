"""ban.sqlite: the BAN addresses and lieux-dits of the extent, with an FTS5
index on their normalized text.

Schema (the app reads exactly this: podiatrix lib/geo/ban_schema.dart):
  address(id, numero, suffixe, voie, code_postal, commune, lat, lon)
    lieux-dits included, with an empty numero;
  address_fts(text) FTS5, rowid = address.rowid,
    text = normalize("numero suffixe voie code_postal commune").
"""
import csv
import gzip
import io
import sqlite3
from dataclasses import dataclass, field

import numpy as np
import shapely

from .normalize import address_text

CREATE = [
    '''CREATE TABLE address (
  id TEXT PRIMARY KEY,
  numero TEXT NOT NULL,
  suffixe TEXT NOT NULL,
  voie TEXT NOT NULL,
  code_postal TEXT NOT NULL,
  commune TEXT NOT NULL,
  lat REAL NOT NULL,
  lon REAL NOT NULL
)''',
    "CREATE VIRTUAL TABLE address_fts USING fts5(text, tokenize = 'unicode61')",
]

# Column names in the BAN CSV files (lieux-dits: first name found wins).
ADDRESS_COLUMNS = {'id': ['id'], 'numero': ['numero'], 'suffixe': ['rep'], 'voie': ['nom_voie'],
                   'code_postal': ['code_postal'], 'commune': ['nom_commune'], 'lat': ['lat'], 'lon': ['lon']}
LIEU_DIT_COLUMNS = {'id': ['id', 'cle_interop', 'id_ld'], 'voie': ['nom_lieu_dit', 'nom_ld', 'nom'],
                    'code_postal': ['code_postal'], 'commune': ['nom_commune', 'commune_nom'],
                    'lat': ['lat'], 'lon': ['lon']}


@dataclass
class FileStats:
    name: str
    read: int = 0
    kept: int = 0
    outside: int = 0
    no_point: int = 0
    duplicate: int = 0


@dataclass
class BanStats:
    files: list = field(default_factory=list)
    addresses: int = 0
    lieux_dits: int = 0
    # every id of the département itself, as read, to check none is missing
    department_ids: set = field(default_factory=set)

    @property
    def rows(self) -> int:
        return self.addresses + self.lieux_dits


def _columns(header: list[str], wanted: dict, file: str) -> dict:
    out = {}
    for key, names in wanted.items():
        for n in names:
            if n in header:
                out[key] = header.index(n)
                break
        else:
            if key in ('code_postal',):
                out[key] = None
            else:
                raise ValueError(f'{file}: no column for {key} (header: {";".join(header)})')
    return out


def read_rows(path: str, lieux_dits: bool):
    """(id, numero, suffixe, voie, code_postal, commune, lat, lon) of a BAN CSV(.gz),
    lat/lon None when missing."""
    opener = gzip.open if str(path).endswith('.gz') else open
    with opener(path, 'rt', encoding='utf-8', newline='') as f:
        reader = csv.reader(f, delimiter=';')
        header = next(reader, None)
        if header is None:
            return                       # an empty file (some lieux-dits files are): no row, counted as such
        c = _columns(header, LIEU_DIT_COLUMNS if lieux_dits else ADDRESS_COLUMNS, str(path))
        for r in reader:
            if not r:
                continue

            def get(key):
                i = c.get(key)
                return r[i].strip() if i is not None and i < len(r) else ''

            try:
                lat, lon = float(get('lat')), float(get('lon'))
            except ValueError:
                lat = lon = None
            yield (get('id'), '' if lieux_dits else get('numero'), '' if lieux_dits else get('suffixe'),
                   get('voie'), get('code_postal'), get('commune'), lat, lon)


def build_ban(db_path: str, files: list[tuple[str, str, bool]], extent, department: str) -> BanStats:
    """files: (department code, path, is lieux-dits), clipped to extent."""
    stats = BanStats()
    db = sqlite3.connect(db_path)
    db.execute('PRAGMA journal_mode = OFF')
    db.execute('PRAGMA synchronous = OFF')
    for sql in CREATE:
        db.execute(sql)
    shapely.prepare(extent)
    for dep, path, lieux_dits in files:
        fs = FileStats(name=str(path).rsplit('/', 1)[-1])
        rows = list(read_rows(path, lieux_dits))
        fs.read = len(rows)
        if dep == department:
            stats.department_ids.update(r[0] for r in rows)
        with_point = [r for r in rows if r[6] is not None]
        fs.no_point = len(rows) - len(with_point)
        if with_point:
            lat = np.fromiter((r[6] for r in with_point), dtype=np.float64, count=len(with_point))
            lon = np.fromiter((r[7] for r in with_point), dtype=np.float64, count=len(with_point))
            inside = shapely.contains_xy(extent, lon, lat)
        else:
            inside = np.zeros(0, dtype=bool)
        fs.outside = int((~inside).sum())
        for r, ok in zip(with_point, inside):
            if not ok:
                continue
            cur = db.execute('INSERT OR IGNORE INTO address VALUES (?, ?, ?, ?, ?, ?, ?, ?)', r)
            if cur.rowcount == 0:
                fs.duplicate += 1
                continue
            db.execute('INSERT INTO address_fts (rowid, text) VALUES (?, ?)',
                       (cur.lastrowid, address_text(r[1], r[2], r[3], r[4], r[5])))
            fs.kept += 1
        if lieux_dits:
            stats.lieux_dits += fs.kept
        else:
            stats.addresses += fs.kept
        stats.files.append(fs)
        db.commit()
    db.execute("INSERT INTO address_fts(address_fts) VALUES ('optimize')")
    db.commit()
    db.execute('VACUUM')
    db.close()
    return stats


def subset(src_db: str, dst_db: str, bbox) -> int:
    """The addresses of src_db inside bbox (west, south, east, north): the mini pack."""
    w, s, e, n = bbox
    db = sqlite3.connect(dst_db)
    for sql in CREATE:
        db.execute(sql)
    db.execute('ATTACH DATABASE ? AS src', (src_db,))
    rows = db.execute('SELECT id, numero, suffixe, voie, code_postal, commune, lat, lon FROM src.address '
                      'WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? ORDER BY rowid', (s, n, w, e)).fetchall()
    for r in rows:
        cur = db.execute('INSERT INTO address VALUES (?, ?, ?, ?, ?, ?, ?, ?)', r)
        db.execute('INSERT INTO address_fts (rowid, text) VALUES (?, ?)',
                   (cur.lastrowid, address_text(r[1], r[2], r[3], r[4], r[5])))
    db.commit()
    db.execute('DETACH DATABASE src')
    db.execute('VACUUM')
    db.close()
    return len(rows)
