"""The road graph for cars: graph.bin (format of the app, ARCHITECTURE.md §6).

little-endian: magic "TGR1", nodeCount u32, edgeCount u32, lat i32[n] and
lon i32[n] (micro-degrees), flags u8[n] (bit 0: snappable), offsets u32[n+1],
targets u32[m], tenthsOfSecond u16[m].

Directed edges (one-way streets), roads open to cars, NOT simplified: every
node of a road is kept. Only the largest strongly connected component is
kept, so every node can reach every other one and come back.
"""
from dataclasses import dataclass
from array import array

import numpy as np
import osmium
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

from .geo import haversine_m
from .roads import SNAPPABLE, is_car_road, oneway, speed_kmh, tenths_of_second

MAGIC = b'TGR1'


@dataclass
class Graph:
    lat: np.ndarray        # i32 micro-degrees
    lon: np.ndarray
    flags: np.ndarray      # u8
    offsets: np.ndarray    # u32, n + 1
    targets: np.ndarray    # u32
    tenths: np.ndarray     # u16

    @property
    def nodes(self) -> int:
        return len(self.lat)

    @property
    def edges(self) -> int:
        return len(self.targets)

    def sources(self) -> np.ndarray:
        return np.repeat(np.arange(self.nodes, dtype=np.int64), np.diff(self.offsets.astype(np.int64)))


class _Reader(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.index = {}                       # OSM node id -> our index
        self.lat, self.lon, self.flags = array('d'), array('d'), array('B')
        self.src, self.dst, self.time = array('q'), array('q'), array('l')
        self.ways = 0

    def _node(self, n, snappable):
        i = self.index.get(n.ref)
        if i is None:
            i = len(self.lat)
            self.index[n.ref] = i
            self.lat.append(n.location.lat)
            self.lon.append(n.location.lon)
            self.flags.append(0)
        if snappable:
            self.flags[i] = 1
        return i

    def way(self, w):
        tags = {t.k: t.v for t in w.tags}
        if not is_car_road(tags):
            return
        direction = oneway(tags)
        if direction is None:
            return
        kmh = speed_kmh(tags)
        snappable = tags['highway'] in SNAPPABLE
        refs = [n for n in w.nodes if n.location.valid()]
        if len(refs) < 2:
            return
        self.ways += 1
        ids = [self._node(n, snappable) for n in refs]
        for a, b, na, nb in zip(ids, ids[1:], refs, refs[1:]):
            if a == b:
                continue
            t = tenths_of_second(float(haversine_m(na.location.lat, na.location.lon,
                                                   nb.location.lat, nb.location.lon)), kmh)
            if direction >= 0:
                self.src.append(a); self.dst.append(b); self.time.append(t)
            if direction <= 0:
                self.src.append(b); self.dst.append(a); self.time.append(t)


@dataclass
class BuildStats:
    ways: int
    nodes_before: int
    edges_before: int
    nodes: int
    edges: int
    largest_scc_share: float


def build_graph(osm_path: str) -> tuple[Graph, BuildStats]:
    r = _Reader()
    r.apply_file(osm_path, locations=True, idx='flex_mem')
    lat, lon = np.frombuffer(r.lat, dtype=np.float64), np.frombuffer(r.lon, dtype=np.float64)
    flags = np.frombuffer(r.flags, dtype=np.uint8)
    src, dst = np.frombuffer(r.src, dtype=np.int64), np.frombuffer(r.dst, dtype=np.int64)
    time = np.frombuffer(r.time, dtype=np.int64)
    return keep_largest_scc(lat, lon, flags, src, dst, time, ways=r.ways)


def keep_largest_scc(lat, lon, flags, src, dst, time, ways=0) -> tuple[Graph, BuildStats]:
    """Parallel edges merged (fastest kept), then only the largest strongly
    connected component, renumbered in the original order."""
    n = len(lat)
    if n == 0 or len(src) == 0:
        raise ValueError('no road for cars in the extract')
    order = np.lexsort((time, dst, src))
    src, dst, time = src[order], dst[order], time[order]
    first = np.ones(len(src), dtype=bool)
    first[1:] = (src[1:] != src[:-1]) | (dst[1:] != dst[:-1])
    src, dst, time = src[first], dst[first], time[first]
    edges_before = len(src)

    adjacency = csr_matrix((np.ones(len(src), dtype=np.int8), (src, dst)), shape=(n, n))
    _, labels = connected_components(adjacency, directed=True, connection='strong')
    biggest = np.bincount(labels).argmax()
    keep = labels == biggest
    new_id = np.full(n, -1, dtype=np.int64)
    new_id[keep] = np.arange(keep.sum())
    e = keep[src] & keep[dst]
    s, d, t = new_id[src[e]], new_id[dst[e]], time[e]
    order = np.lexsort((d, s))
    s, d, t = s[order], d[order], t[order]
    k = int(keep.sum())
    offsets = np.zeros(k + 1, dtype=np.int64)
    np.cumsum(np.bincount(s, minlength=k), out=offsets[1:])
    if t.max(initial=0) > 0xFFFF:
        raise ValueError('an edge takes more than 6553 s: absurd, refusing to clip it')
    graph = Graph(
        lat=np.round(lat[keep] * 1e6).astype(np.int32),
        lon=np.round(lon[keep] * 1e6).astype(np.int32),
        flags=flags[keep].astype(np.uint8),
        offsets=offsets.astype(np.uint32),
        targets=d.astype(np.uint32),
        tenths=t.astype(np.uint16),
    )
    return graph, BuildStats(ways, n, edges_before, k, len(d), k / n)


def write_graph(g: Graph, path) -> None:
    with open(path, 'wb') as f:
        f.write(MAGIC)
        f.write(np.array([g.nodes, g.edges], dtype='<u4').tobytes())
        for a, dtype in ((g.lat, '<i4'), (g.lon, '<i4'), (g.flags, 'u1'), (g.offsets, '<u4'),
                         (g.targets, '<u4'), (g.tenths, '<u2')):
            f.write(np.ascontiguousarray(a, dtype=dtype).tobytes())


def read_graph(path) -> Graph:
    data = open(path, 'rb').read()
    if data[:4] != MAGIC:
        raise ValueError('not a TGR1 graph')
    n, m = np.frombuffer(data, dtype='<u4', count=2, offset=4)
    n, m = int(n), int(m)
    at = 12

    def take(dtype, count):
        nonlocal at
        a = np.frombuffer(data, dtype=dtype, count=count, offset=at)
        at += a.nbytes
        return a

    g = Graph(take('<i4', n), take('<i4', n), take('u1', n), take('<u4', n + 1), take('<u4', m), take('<u2', m))
    if at != len(data):
        raise ValueError('graph.bin has the wrong size')
    return g


def subgraph(g: Graph, keep_nodes: np.ndarray) -> tuple[Graph, BuildStats]:
    """The graph induced by keep_nodes (bool mask), largest SCC only (the mini pack)."""
    src = g.sources()
    e = keep_nodes[src] & keep_nodes[g.targets.astype(np.int64)]
    idx = np.flatnonzero(keep_nodes)
    remap = np.full(g.nodes, -1, dtype=np.int64)
    remap[idx] = np.arange(len(idx))
    return keep_largest_scc(
        g.lat[idx] / 1e6, g.lon[idx] / 1e6, g.flags[idx],
        remap[src[e]], remap[g.targets[e].astype(np.int64)], g.tenths[e].astype(np.int64))
