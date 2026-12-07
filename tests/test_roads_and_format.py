from pathlib import Path

import numpy as np
import pytest
import shapely

from pack.extent import buffered, read_poly
from pack.graph import read_graph, write_graph
from pack.roads import is_car_road, oneway, parse_maxspeed, speed_kmh, tenths_of_second


def test_car_roads():
    assert is_car_road({'highway': 'residential'})
    assert is_car_road({'highway': 'service', 'access': 'destination'})
    assert is_car_road({'highway': 'residential', 'access': 'no', 'motor_vehicle': 'yes'})  # most specific wins
    assert not is_car_road({'highway': 'track'})
    assert not is_car_road({'highway': 'footway'})
    assert not is_car_road({'highway': 'residential', 'access': 'private'})
    assert not is_car_road({'highway': 'residential', 'motor_vehicle': 'no'})
    assert not is_car_road({'highway': 'pedestrian'})
    assert not is_car_road({'highway': 'service', 'area': 'yes'})
    assert not is_car_road({'highway': 'construction'})


def test_oneway():
    assert oneway({'highway': 'residential'}) == 0
    assert oneway({'highway': 'residential', 'oneway': 'yes'}) == 1
    assert oneway({'highway': 'residential', 'oneway': '-1'}) == -1
    assert oneway({'highway': 'motorway'}) == 1
    assert oneway({'highway': 'motorway', 'oneway': 'no'}) == 0
    assert oneway({'highway': 'primary', 'junction': 'roundabout'}) == 1
    assert oneway({'highway': 'residential', 'oneway': 'reversible'}) is None
    assert oneway({'highway': 'residential', 'oneway': 'yes', 'oneway:motor_vehicle': 'no'}) == 0


def test_speeds():
    assert parse_maxspeed('50') == 50
    assert parse_maxspeed('30 mph') == pytest.approx(48.28, abs=0.01)
    assert parse_maxspeed('FR:urban') == 50 and parse_maxspeed('FR:rural') == 80
    assert parse_maxspeed('signals') is None and parse_maxspeed('none') is None and parse_maxspeed(None) is None
    assert speed_kmh({'highway': 'primary', 'maxspeed': '80'}) == pytest.approx(68)
    assert speed_kmh({'highway': 'primary'}) == 70
    assert speed_kmh({'highway': 'motorway_link'}) == 50
    assert speed_kmh({'highway': 'residential', 'maxspeed': 'variable'}) == 30


def test_times_never_zero():
    assert tenths_of_second(0.01, 110) == 1
    assert tenths_of_second(1000, 36) == 1000


def test_graph_format_is_the_apps():
    """tiny_graph.bin is the file the app's Dart reader is tested on."""
    data = (Path(__file__).parent / 'tiny_graph.bin').read_bytes()
    g = read_graph(Path(__file__).parent / 'tiny_graph.bin')
    assert g.nodes == 3 and g.edges == 4
    assert g.lat.tolist() == [48435100, 48436000, 48437500]
    assert g.flags.tolist() == [1, 1, 0]
    assert g.offsets.tolist() == [0, 1, 3, 4]
    assert g.tenths.tolist() == [123, 130, 65535, 1]


def test_graph_round_trip(tmp_path):
    src = Path(__file__).parent / 'tiny_graph.bin'
    write_graph(read_graph(src), tmp_path / 'g.bin')
    assert (tmp_path / 'g.bin').read_bytes() == src.read_bytes()
    (tmp_path / 'bad.bin').write_bytes(src.read_bytes()[:-1])
    with pytest.raises(ValueError):
        read_graph(tmp_path / 'bad.bin')


def test_buffer_is_metres_in_lambert93():
    square = shapely.box(2.0, 48.3, 2.2, 48.5)
    grown = buffered(square, 15000, 'EPSG:2154')
    from pack.geo import haversine_m
    # 15 km west of the west edge (at mid-latitude): inside; 15.5 km: outside
    lon_per_km = 1 / (111.32 * np.cos(np.radians(48.4)))
    assert grown.contains(shapely.Point(2.0 - 14.8 * lon_per_km, 48.4))
    assert not grown.contains(shapely.Point(2.0 - 15.5 * lon_per_km, 48.4))


def test_poly_files(tmp_path):
    p = tmp_path / 'r.poly'
    p.write_text('region\n1\n  2.0 48.0\n  3.0 48.0\n  3.0 49.0\n  2.0 49.0\nEND\n!2\n  2.4 48.4\n  2.6 48.4\n'
                 '  2.6 48.6\n  2.4 48.6\nEND\nEND\n')
    g = read_poly(p)
    assert g.contains(shapely.Point(2.1, 48.1)) and not g.contains(shapely.Point(2.5, 48.5))


def test_the_index_is_retried(monkeypatch):
    import io
    from pack import sources
    calls = []

    def flaky(url):
        calls.append(url)
        if len(calls) < 3:
            raise OSError('Network is unreachable')
        return io.BytesIO(b'{"features": []}')

    monkeypatch.setattr(sources, '_open', flaky)
    monkeypatch.setattr(sources.time, 'sleep', lambda s: None)
    assert sources.fetch_json('https://example.invalid/index.json') == {'features': []}
    assert len(calls) == 3


def test_a_download_of_the_day_is_reused(tmp_path, monkeypatch):
    import io
    from pack import sources
    calls = []

    class Resp(io.BytesIO):
        headers = {'Last-Modified': 'Mon, 07 Dec 2026 10:00:00 GMT'}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(url):
        calls.append(url)
        return Resp(b'osm data')

    monkeypatch.setattr(sources, '_open', fake_open)
    dest = tmp_path / 'sources/osm/x.osm.pbf'
    first = sources.download('https://example.invalid/x.osm.pbf', dest)
    second = sources.download('https://example.invalid/x.osm.pbf', dest)
    assert len(calls) == 1 and second['reused'] and second['sha256'] == first['sha256']
    index = tmp_path / 'sources/index.json'
    monkeypatch.setattr(sources, '_open', lambda url: Resp(b'{"features": []}'))
    sources.fetch_json('https://example.invalid/i.json', index)
    monkeypatch.setattr(sources, '_open', lambda url: (_ for _ in ()).throw(OSError('offline')))
    assert sources.fetch_json('https://example.invalid/i.json', index) == {'features': []}


def test_ipv4_is_tried_first():
    import socket
    from pack import sources
    fake = [(socket.AF_INET6, 1, 6, '', ('::1', 443, 0, 0)), (socket.AF_INET, 1, 6, '', ('127.0.0.1', 443))]
    orig = sources._getaddrinfo
    sources._getaddrinfo = lambda *a, **k: fake
    try:
        assert [r[0] for r in socket.getaddrinfo('x', 443)] == [socket.AF_INET, socket.AF_INET6]
    finally:
        sources._getaddrinfo = orig
