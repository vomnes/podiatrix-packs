import pytest

from pack import build, tiles


def test_planetiler_follows_the_max_zoom(monkeypatch):
    calls = []
    monkeypatch.setattr(tiles.subprocess, 'run', lambda cmd, check: calls.append(cmd))
    tiles.planetiler('p.jar', 's.osm.pbf', 'map.mbtiles', (2.0, 48.0, 2.5, 48.5), 'data', 'tmp', max_zoom=13)
    cmd = calls[0]
    assert '--maxzoom=13' in cmd and '--render-maxzoom=13' in cmd
    assert f'--only-layers={tiles.LAYERS}' in cmd
    tiles.planetiler('p.jar', 's.osm.pbf', 'map.mbtiles', (2.0, 48.0, 2.5, 48.5), 'data', 'tmp')
    assert '--maxzoom=14' in calls[1]


def test_max_zoom_out_of_range_is_refused(monkeypatch):
    monkeypatch.setattr(tiles.subprocess, 'run', lambda cmd, check: None)
    with pytest.raises(ValueError):
        tiles.planetiler('p.jar', 's', 'o', (0, 0, 1, 1), 'd', 't', max_zoom=15)
    with pytest.raises(SystemExit):     # argparse: --max-zoom 9 is not a choice
        build.main(['--sector', 's.json', '--work', 'w', '--out', 'o', '--mini-out', 'm', '--max-zoom', '9'])
