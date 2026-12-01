"""Quality gates: a pack that fails one is not published (ARCHITECTURE.md §6).

Each check returns {"name", "ok", "details"}; thresholds are first values, to
recalibrate after the first builds.
"""
import json
import random
import sqlite3
import urllib.request

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

from .geo import haversine_m, to_projected
from .graph import Graph
from .normalize import normalize

MIN_SCC_SHARE = 0.95
MAX_EDGE_SECONDS = 3600          # one segment of road taking more than an hour: absurd
MAX_EDGE_KMH = 200               # faster than that between two nodes: absurd
ONEWAY_SHARE = (0.02, 0.40)      # plausible share of one-way edges
OSRM_MEDIAN = (0.8, 1.25)        # our time / OSRM's, median
APPROACH_KMH, APPROACH_CAP_S = 20, 120   # as in the app (ARCHITECTURE.md §7)


def check_graph(g: Graph, scc_share: float) -> list[dict]:
    src = g.sources()
    dst = g.targets.astype(np.int64)
    seconds = g.tenths.astype(np.float64) / 10
    meters = haversine_m(g.lat[src] / 1e6, g.lon[src] / 1e6, g.lat[dst] / 1e6, g.lon[dst] / 1e6)
    kmh = meters / np.maximum(seconds, 1e-9) * 3.6
    zero = int((g.tenths == 0).sum())
    too_long = int((seconds > MAX_EDGE_SECONDS).sum())
    too_fast = int((kmh > MAX_EDGE_KMH).sum())
    key = src * g.nodes + dst
    reverse = dst * g.nodes + src
    oneway = float(1 - np.isin(key, reverse).mean()) if len(key) else 0.0
    return [
        {'name': 'graph: largest strongly connected component', 'ok': scc_share >= MIN_SCC_SHARE,
         'details': f'{scc_share:.1%} of the nodes (≥ {MIN_SCC_SHARE:.0%} required)'},
        {'name': 'graph: no zero or absurd time', 'ok': zero == 0 and too_long == 0 and too_fast == 0,
         'details': f'{zero} zero, {too_long} over {MAX_EDGE_SECONDS} s, {too_fast} over {MAX_EDGE_KMH} km/h; '
                    f'edge speed p50 {np.median(kmh):.0f} km/h, max {kmh.max():.0f} km/h'},
        {'name': 'graph: share of one-way edges', 'ok': ONEWAY_SHARE[0] <= oneway <= ONEWAY_SHARE[1],
         'details': f'{oneway:.1%} (plausible: {ONEWAY_SHARE[0]:.0%}–{ONEWAY_SHARE[1]:.0%})'},
    ]


def search_first(db: sqlite3.Connection, text: str):
    """The address the index puts first for text: its normalized words as one
    phrase (in this order: "1 rue 3" is not "3 rue 1"), best bm25 first."""
    words = normalize(text).split()
    if not words:
        return None
    query = '"' + ' '.join(words) + '"'
    row = db.execute('SELECT rowid FROM address_fts WHERE address_fts MATCH ? ORDER BY rank, rowid LIMIT 1',
                     (query,)).fetchone()
    return row[0] if row else None


def check_addresses(db_path: str, department_ids: set, department: str, samples: int = 200,
                    seed: int = 91) -> list[dict]:
    db = sqlite3.connect(db_path)
    present = {r[0] for r in db.execute('SELECT id FROM address')}
    missing = len(department_ids - present)
    out = [{'name': f'addresses: every BAN line of the {department} is in ban.sqlite', 'ok': missing == 0 and bool(department_ids),
            'details': f'{len(department_ids) - missing} / {len(department_ids)} present'}]
    total = db.execute('SELECT max(rowid) FROM address').fetchone()[0] or 0
    rng = random.Random(seed)
    failed, tried = [], 0
    for rowid in rng.sample(range(1, total + 1), min(samples, total)):
        r = db.execute('SELECT numero, suffixe, voie, code_postal, commune FROM address WHERE rowid = ?',
                       (rowid,)).fetchone()
        if r is None:
            continue
        tried += 1
        text = ' '.join(x for x in r if x)
        first = search_first(db, text)
        # an identical text under another id (the BAN has a few) is the same answer
        same = first == rowid or (first is not None and db.execute(
            'SELECT text FROM address_fts WHERE rowid = ?', (first,)).fetchone()[0] == normalize(text))
        if not same:
            failed.append(rowid)
    db.close()
    out.append({'name': f'addresses: {samples} random addresses come first when searched by their own text',
                'ok': not failed and tried > 0,
                'details': f'{tried - len(failed)} / {tried} first' + (f'; failed rowids {failed[:10]}' if failed else '')})
    return out


def _http_json(url: str):
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)


def our_times(g: Graph, points: list[tuple[float, float]], pairs: list[tuple[int, int]], crs: str) -> list[float]:
    """Seconds from points[a] to points[b] as the app computes them: nearest
    snappable node, approach at 20 km/h capped at 2 min, Dijkstra."""
    fwd = to_projected(crs)
    snappable = np.flatnonzero(g.flags & 1)
    x, y = fwd.transform(g.lon[snappable] / 1e6, g.lat[snappable] / 1e6)
    tree = cKDTree(np.column_stack([x, y]))
    px, py = fwd.transform([p[1] for p in points], [p[0] for p in points])
    dist, nearest = tree.query(np.column_stack([px, py]))
    node = snappable[nearest]
    approach = np.minimum(dist / (APPROACH_KMH / 3.6), APPROACH_CAP_S)
    matrix = csr_matrix((g.tenths.astype(np.float64), g.targets.astype(np.int64), g.offsets.astype(np.int64)),
                        shape=(g.nodes, g.nodes))
    sources = sorted({a for a, _ in pairs})
    out = {}
    for k in range(0, len(sources), 8):
        batch = sources[k:k + 8]
        d = dijkstra(matrix, directed=True, indices=[node[a] for a in batch])
        for row, a in enumerate(batch):
            for (a2, b) in pairs:
                if a2 == a:
                    out[(a, b)] = d[row, node[b]]
    return [round(out[(a, b)]) / 10 + approach[a] + approach[b] for a, b in pairs]


def random_pairs(db_path: str, department: str, count: int, seed: int = 300) -> tuple[list, list]:
    """count pairs of addresses of the département, 0.5 to 40 km apart (the size of a round)."""
    db = sqlite3.connect(db_path)
    rows = db.execute("SELECT lat, lon FROM address WHERE code_postal LIKE ? AND numero != ''",
                      (department + '%',)).fetchall()
    db.close()
    rng = random.Random(seed)
    points, pairs = [], []
    while len(pairs) < count and rows:
        a, b = rng.choice(rows), rng.choice(rows)
        if 500 <= float(haversine_m(a[0], a[1], b[0], b[1])) <= 40000:
            points += [a, b]
            pairs.append((len(points) - 2, len(points) - 1))
    return points, pairs


def check_osrm(g: Graph, db_path: str, department: str, osrm: str, crs: str, count: int = 300) -> tuple[list[dict], dict]:
    points, pairs = random_pairs(db_path, department, count)
    ours = our_times(g, points, pairs, crs)
    ratios, no_route = [], 0
    for (a, b), t in zip(pairs, ours):
        (la, lo), (lb, lob) = points[a], points[b]
        r = _http_json(f'{osrm}/route/v1/driving/{lo},{la};{lob},{lb}?overview=false')
        if r.get('code') != 'Ok' or not r.get('routes') or not np.isfinite(t):
            no_route += 1
            continue
        ratios.append(t / max(r['routes'][0]['duration'], 1))
    q = np.percentile(ratios, [0, 5, 25, 50, 75, 95, 100]) if ratios else [float('nan')] * 7
    dist = {'pairs': len(pairs), 'compared': len(ratios), 'no_route': no_route,
            'min': q[0], 'p5': q[1], 'p25': q[2], 'median': q[3], 'p75': q[4], 'p95': q[5], 'max': q[6]}
    ok = bool(ratios) and OSRM_MEDIAN[0] <= q[3] <= OSRM_MEDIAN[1] and no_route <= len(pairs) // 20
    details = (f'{len(ratios)} pairs; ratio ours / OSRM: min {q[0]:.2f}, p5 {q[1]:.2f}, p25 {q[2]:.2f}, '
               f'median {q[3]:.2f}, p75 {q[4]:.2f}, p95 {q[5]:.2f}, max {q[6]:.2f} '
               f'(median required in {OSRM_MEDIAN[0]}–{OSRM_MEDIAN[1]}); {no_route} without route')
    return [{'name': 'travel times: OSRM (car, MLD) on the same extract', 'ok': ok, 'details': details}], dist
