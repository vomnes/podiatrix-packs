"""A tiny fictional sector to test the whole build offline: two département
boundaries, a grid of streets with one-way streets, a motorway, a track, a
private road and an island of roads that cannot be reached; BAN files in the
real CSV layout. Invented data only."""
import csv
import gzip
from pathlib import Path

import osmium

LAT0, LON0 = 48.40, 2.10          # south-west corner of the grid
STEP = 0.002                      # ≈ 220 m north-south
SIDE = 12


def node_id(x, y):
    return 1000 + y * SIDE + x


def write_osm(path: Path) -> None:
    path.unlink(missing_ok=True)
    w = osmium.SimpleWriter(str(path))
    nodes, ways, relations = [], [], []

    def node(i, lat, lon):
        nodes.append(osmium.osm.mutable.Node(id=i, location=(lon, lat), version=1))

    def way(i, refs, **tags):
        ways.append(osmium.osm.mutable.Way(id=i, nodes=refs, tags=tags, version=1))

    for y in range(SIDE):
        for x in range(SIDE):
            node(node_id(x, y), LAT0 + y * STEP, LON0 + x * STEP * 1.5)
    wid = 1
    for y in range(SIDE):           # east-west streets; every third one is one-way
        tags = {'highway': 'residential', 'name': f'Rue {y}'}
        if y % 3 == 1:
            tags['oneway'] = 'yes'
        way(wid, [node_id(x, y) for x in range(SIDE)], **tags); wid += 1
    for x in range(SIDE):           # north-south streets
        tags = {'highway': 'tertiary' if x == 5 else 'residential', 'maxspeed': '50' if x == 5 else None}
        way(wid, [node_id(x, y) for y in range(SIDE)], **{k: v for k, v in tags.items() if v}); wid += 1
    # a motorway along the south edge, one-way by default, with its link
    for k in range(SIDE):
        node(5000 + k, LAT0 - 0.004, LON0 + k * STEP * 1.5)
    way(wid, [5000 + k for k in range(SIDE)], highway='motorway', maxspeed='130'); wid += 1
    way(wid, [5000 + SIDE - 1, node_id(SIDE - 1, 0)], highway='motorway_link'); wid += 1
    way(wid, [node_id(0, 0), 5000], highway='motorway_link'); wid += 1
    # excluded: a track, a private road, a footway
    node(6000, LAT0 + 0.03, LON0); node(6001, LAT0 + 0.03, LON0 + 0.01)
    way(wid, [node_id(0, SIDE - 1), 6000], highway='track'); wid += 1
    way(wid, [node_id(1, SIDE - 1), 6001], highway='residential', access='private'); wid += 1
    way(wid, [6000, 6001], highway='footway'); wid += 1
    # an island: two-way street nobody can reach
    node(7000, LAT0 + 0.05, LON0 + 0.05); node(7001, LAT0 + 0.051, LON0 + 0.05)
    way(wid, [7000, 7001], highway='residential'); wid += 1

    # two départements: 91 around the grid, 45 to the south
    def square(first_id, way_id, s, w_, n, e):
        ids = [first_id + k for k in range(4)]
        for i, (lat, lon) in zip(ids, [(s, w_), (s, e), (n, e), (n, w_)]):
            node(i, lat, lon)
        way(way_id, ids + [ids[0]])
        return way_id

    w91 = square(9000, 900, 48.35, 2.05, 48.50, 2.20)
    w45 = square(9010, 901, 48.00, 2.05, 48.35, 2.20)
    for rid, wref, ref in ((1, w91, '91'), (2, w45, '45')):
        relations.append(osmium.osm.mutable.Relation(
            id=rid, version=1, members=[('w', wref, 'outer')],
            tags={'type': 'boundary', 'boundary': 'administrative', 'admin_level': '6', 'ref:INSEE': ref,
                  'name': f'Dép {ref}'}))
    for n in sorted(nodes, key=lambda n: n.id):
        w.add_node(n)
    for x in sorted(ways, key=lambda x: x.id):
        w.add_way(x)
    for r in relations:
        w.add_relation(r)
    w.close()


ADDRESS_HEADER = ('id;id_fantoir;numero;rep;nom_voie;code_postal;code_insee;nom_commune;code_insee_ancienne_commune;'
                  'nom_ancienne_commune;x;y;lon;lat;type_position;alias;nom_ld;libelle_acheminement;nom_afnor;'
                  'source_position;source_nom_voie;certification_commune;cad_parcelles').split(';')
LIEU_DIT_HEADER = ('id;nom_lieu_dit;code_postal;code_insee;nom_commune;code_insee_ancienne_commune;'
                   'nom_ancienne_commune;x;y;lon;lat;source_position;source_nom_voie').split(';')


def _write(path: Path, header, rows):
    with gzip.open(path, 'wt', encoding='utf-8', newline='') as f:
        w = csv.writer(f, delimiter=';')
        w.writerow(header)
        for r in rows:
            w.writerow([r.get(h, '') for h in header])


def write_ban(folder: Path, departments) -> int:
    """Addresses along the grid streets (91), one far away (45, outside the extent)."""
    folder.mkdir(parents=True, exist_ok=True)
    rows91 = []
    for y in range(SIDE):
        for x in range(0, SIDE, 2):
            for rep in ([''] if x % 4 else ['', 'bis']):
                rows91.append({'id': f'91999_{y:04d}_{x:05d}{rep}', 'numero': str(x + 1), 'rep': rep,
                               'nom_voie': f'Rue {y}', 'code_postal': '91150', 'nom_commune': 'Villefictive',
                               'lat': f'{LAT0 + y * STEP + 0.0001:.6f}', 'lon': f'{LON0 + x * STEP * 1.5:.6f}'})
    rows91.append({'id': '91998_0001_00001', 'numero': '1', 'nom_voie': 'Rue 3', 'code_postal': '91150',
                   'nom_commune': 'Autreville', 'lat': '48.4061', 'lon': '2.1003'})   # same street, other commune
    far = [{'id': '45999_0001_00001', 'numero': '1', 'nom_voie': 'Rue Lointaine', 'code_postal': '45000',
            'nom_commune': 'Loinville', 'lat': '48.01', 'lon': '2.10'}]
    for dep in departments:
        _write(folder / f'adresses-{dep}.csv.gz', ADDRESS_HEADER,
               rows91 if dep == '91' else far if dep == '45' else [])
        _write(folder / f'lieux-dits-{dep}-beta.csv.gz', LIEU_DIT_HEADER,
               [{'id': '91999_ld01', 'nom_lieu_dit': 'La Montagne', 'code_postal': '91150',
                 'nom_commune': 'Villefictive', 'lat': '48.43', 'lon': '2.13'}] if dep == '91' else [])
    return len(rows91) + 1
