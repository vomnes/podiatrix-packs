"""OSRM (car profile, MLD) on the same extract, only to check our travel times."""
import json
import subprocess
import time
import urllib.request

IMAGE = 'ghcr.io/project-osrm/osrm-backend'


def _docker(*args: str, capture: bool = False) -> str:
    r = subprocess.run(['docker', *args], check=True, text=True, capture_output=capture)
    return r.stdout.strip() if capture else ''


def prepare(data_dir: str, pbf_name: str) -> str:
    """osrm-extract (car.lua), osrm-partition, osrm-customize. Returns the image digest."""
    _docker('pull', '-q', IMAGE)
    base = pbf_name.removesuffix('.osm.pbf')
    vol = f'{data_dir}:/data'
    _docker('run', '--rm', '-v', vol, IMAGE, 'osrm-extract', '-p', '/opt/car.lua', f'/data/{pbf_name}')
    _docker('run', '--rm', '-v', vol, IMAGE, 'osrm-partition', f'/data/{base}.osrm')
    _docker('run', '--rm', '-v', vol, IMAGE, 'osrm-customize', f'/data/{base}.osrm')
    return _docker('image', 'inspect', '--format', '{{index .RepoDigests 0}}', IMAGE, capture=True)


def start(data_dir: str, pbf_name: str, port: int = 5000) -> str:
    base = pbf_name.removesuffix('.osm.pbf')
    name = 'podiatrix-osrm'
    subprocess.run(['docker', 'rm', '-f', name], capture_output=True)
    _docker('run', '-d', '--name', name, '-p', f'{port}:5000', '-v', f'{data_dir}:/data', IMAGE,
            'osrm-routed', '--algorithm', 'mld', '--max-table-size', '1000', f'/data/{base}.osrm')
    url = f'http://127.0.0.1:{port}'
    for _ in range(120):
        try:
            with urllib.request.urlopen(f'{url}/nearest/v1/driving/2.16,48.43', timeout=5) as r:
                if json.load(r).get('code') == 'Ok':
                    return url
        except OSError:
            pass
        time.sleep(2)
    raise RuntimeError('OSRM did not start')


def stop() -> None:
    subprocess.run(['docker', 'rm', '-f', 'podiatrix-osrm'], capture_output=True)
