import json
import sqlite3

import numpy as np
import pytest

from pack import build
from pack.checks import our_times, search_first
from pack.graph import read_graph
from tests.synthetic import SIDE, node_id, write_ban, write_osm


@pytest.fixture(scope='module')
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp('pack')
    write_osm(root / 'sector.osm.pbf')
    sector = {'code': '91', 'name': 'Fictif', 'buffer_m': 15000, 'projected_crs': 'EPSG:2154',
              'ban_departments': ['91', '45'], 'geofabrik_regions': [],
              'mini': {'name': 'Centre', 'center': {'lat': 48.41, 'lon': 2.11}, 'side_m': 2000}}
    (root / 'sector.json').write_text(json.dumps(sector))
    expected_91 = write_ban(root / 'ban', sector['ban_departments'])
    code = build.main(['--sector', str(root / 'sector.json'), '--work', str(root / 'work'), '--out', str(root / 'out'),
                       '--mini-out', str(root / 'mini'), '--osm', str(root / 'sector.osm.pbf'),
                       '--ban-dir', str(root / 'ban'), '--skip-tiles', '--skip-osrm',
                       '--report', str(root / 'report.md')])
    return root, code, expected_91


def test_the_build_passes_its_gates(built):
    root, code, _ = built
    assert code == 0, (root / 'report.md').read_text()


def test_graph_keeps_the_largest_scc_only_cars_and_one_ways(built):
    root, _, _ = built
    g = read_graph(root / 'out/graph.bin')
    lat = g.lat
    # the island (2 nodes), the track / private / footway ends are gone; the grid and motorway stay
    assert g.nodes == SIDE * SIDE + SIDE
    assert not np.any(lat == round(48.45 * 1e6))
    assert g.tenths.min() >= 1
    # one-way street (y = 1): no edge from x+1 to x
    src = g.sources()
    pts = list(zip(g.lat.tolist(), g.lon.tolist()))
    index = {p: i for i, p in enumerate(pts)}

    def at(x, y):
        return index[(round((48.40 + y * 0.002) * 1e6), round((2.10 + x * 0.003) * 1e6))]

    edges = set(zip(src.tolist(), g.targets.tolist()))
    assert (at(2, 1), at(3, 1)) in edges and (at(3, 1), at(2, 1)) not in edges
    assert (at(2, 2), at(3, 2)) in edges and (at(3, 2), at(2, 2)) in edges
    # snappable: residential / tertiary yes, motorway no
    assert g.flags[at(4, 4)] == 1
    motorway = [i for i, (la, _) in enumerate(pts) if la == round(48.396 * 1e6)]
    assert motorway and all(g.flags[i] == 0 for i in motorway)


def test_speeds_maxspeed_times_085_else_defaults(built):
    root, _, _ = built
    g = read_graph(root / 'out/graph.bin')
    src = g.sources()
    from pack.geo import haversine_m
    d = haversine_m(g.lat[src] / 1e6, g.lon[src] / 1e6, g.lat[g.targets] / 1e6, g.lon[g.targets] / 1e6)
    kmh = d / (g.tenths / 10) * 3.6
    speeds = set(np.round(kmh[d > 100]).astype(int).tolist())
    # residential 30, tertiary 50 × 0.85 = 42.5, motorway 130 × 0.85 = 110.5, link 50
    assert {30, 42, 110, 50} <= speeds or {30, 43, 111, 50} <= speeds


def test_ban_sqlite_schema_clip_and_fts(built):
    root, _, expected = built
    db = sqlite3.connect(root / 'out/ban.sqlite')
    cols = [r[1] for r in db.execute('PRAGMA table_info(address)')]
    assert cols == ['id', 'numero', 'suffixe', 'voie', 'code_postal', 'commune', 'lat', 'lon']
    assert db.execute('SELECT count(*) FROM address').fetchone()[0] == expected   # the lieu-dit included
    assert db.execute("SELECT count(*) FROM address WHERE commune = 'Loinville'").fetchone()[0] == 0  # outside
    ld = db.execute("SELECT numero, voie FROM address WHERE id = '91999_ld01'").fetchone()
    assert ld == ('', 'La Montagne')
    text = db.execute("SELECT text FROM address_fts WHERE rowid = (SELECT rowid FROM address WHERE id = ?)",
                      ('91999_0000_00000bis',)).fetchone()[0]
    assert text == '1 bis rue 0 91150 villefictive'
    first = search_first(db, '1 Rue 3 91150 Autreville')
    assert db.execute('SELECT id FROM address WHERE rowid = ?', (first,)).fetchone()[0] == '91998_0001_00001'


def test_manifest_and_report(built):
    root, _, _ = built
    m = json.loads((root / 'out/manifest.json').read_text())
    assert m['format_version'] == 1
    assert m['sector'] == {'code': '91', 'name': 'Fictif'}
    assert m['extent']['buffer_m'] == 15000 and m['extent']['crs'] == 'EPSG:2154'
    names = {f['name'] for f in m['files']}
    assert {'graph.bin', 'ban.sqlite', 'extent.geojson'} <= names
    for f in m['files']:
        assert len(f['sha256']) == 64 and f['size'] == (root / 'out' / f['name']).stat().st_size
    assert all(c['ok'] for c in m['checks'])
    assert m['stats']['departments_touching'] == ['45', '91']
    assert 'ODbL' in json.dumps(m['licences']) and 'Etalab' in json.dumps(m['licences'])
    report = (root / 'report.md').read_text()
    assert 'all checks passed' in report and 'graph.bin' in report


def test_mini_pack(built):
    root, _, _ = built
    m = json.loads((root / 'mini/manifest.json').read_text())
    assert {f['name'] for f in m['files']} == {'graph.bin', 'ban.sqlite'}
    g = read_graph(root / 'mini/graph.bin')
    w, s, e, n = m['extent']['bbox']
    assert 0 < g.nodes < SIDE * SIDE
    assert (g.lat / 1e6 >= s).all() and (g.lat / 1e6 <= n).all()
    assert m['stats']['addresses'] > 0


def test_our_times_as_the_app(built):
    root, _, _ = built
    g = read_graph(root / 'out/graph.bin')
    pts = [(48.4001, 2.1000), (48.4001, 2.1000)]
        # same node: no driving, two approaches of ≈ 11 m at 20 km/h
    assert our_times(g, pts, [(0, 1)], 'EPSG:2154') == [pytest.approx(2 * 11.1 / (20 / 3.6), abs=0.2)]
    # along one two-way street (y = 0), as the app: rounded tenths + approaches
    a, b = (48.4, 2.1), (48.4, 2.1 + 3 * 0.003)
    t = our_times(g, [a, b], [(0, 1)], 'EPSG:2154')[0]
    assert t == pytest.approx(3 * 222.6 / (30 / 3.6), rel=0.02)


def test_downloads_are_gzipped_when_worth_it(built):
    import gzip
    import hashlib
    root, _, _ = built
    m = json.loads((root / 'out/manifest.json').read_text())
    dl = root / 'out/download'
    assert json.loads((dl / 'manifest.json').read_text()) == m      # the same manifest is published
    published = {p.name for p in dl.iterdir()}
    assert published == {'manifest.json'} | {f['download']['name'] for f in m['files']}
    for f in m['files']:
        d = f['download']
        data = (dl / d['name']).read_bytes()
        assert hashlib.sha256(data).hexdigest() == d['sha256'] and len(data) == d['size']
        raw = gzip.decompress(data) if d['compression'] == 'gzip' else data
        assert hashlib.sha256(raw).hexdigest() == f['sha256'] and len(raw) == f['size']
    ban = next(f for f in m['files'] if f['name'] == 'ban.sqlite')
    assert ban['download']['compression'] == 'gzip'
    assert ban['download']['size'] < 0.9 * ban['size']
    report = (root / 'report.md').read_text()
    assert '**total**' in report and 'gzip' in report


def test_gzip_is_reproducible(tmp_path):
    from pack.manifest import prepare_download
    src = tmp_path / 'a.bin'
    src.write_bytes(b'route ' * 10000)
    first = prepare_download(src, tmp_path / 'd1')
    second = prepare_download(src, tmp_path / 'd2')
    assert first == second and first['compression'] == 'gzip'
    noise = tmp_path / 'n.bin'
    noise.write_bytes(__import__('os').urandom(8192))   # like already compressed tiles
    assert prepare_download(noise, tmp_path / 'd3')['compression'] is None   # not worth it: published as is


def test_a_narrower_band(built, tmp_path):
    root, _, _ = built
    code = build.main(['--sector', str(root / 'sector.json'), '--work', str(tmp_path / 'work'),
                       '--out', str(tmp_path / 'out'), '--mini-out', str(tmp_path / 'mini'),
                       '--osm', str(root / 'sector.osm.pbf'), '--ban-dir', str(root / 'ban'),
                       '--skip-tiles', '--skip-osrm', '--report', str(tmp_path / 'report.md'),
                       '--buffer-km', '5'])
    assert code == 0
    narrow = json.loads((tmp_path / 'out/manifest.json').read_text())['extent']
    wide = json.loads((root / 'out/manifest.json').read_text())['extent']
    assert narrow['buffer_m'] == 5000 and wide['buffer_m'] == 15000
    assert narrow['bbox'][0] > wide['bbox'][0] and narrow['bbox'][2] < wide['bbox'][2]
    assert '+ 5 km' in narrow['description']
    with pytest.raises(SystemExit):
        build.main(['--sector', str(root / 'sector.json'), '--work', 'w', '--out', 'o', '--mini-out', 'm',
                    '--buffer-km', '40'])


def test_an_empty_ban_file_has_no_row(tmp_path):
    import gzip
    from pack.ban import read_rows
    empty = tmp_path / 'lieux-dits-99-beta.csv.gz'
    with gzip.open(empty, 'wt') as f:
        f.write('')
    assert list(read_rows(str(empty), lieux_dits=True)) == []
