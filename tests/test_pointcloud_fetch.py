"""process/pointcloud.fetch_for_scenery: the files the scenery step will read, downloaded with the rest (no network)."""

from types import SimpleNamespace

import numpy as np

from acr_map_generator.process import pointcloud as pc
from acr_map_generator.process.pointcloud import MARGIN, PAD


class _Whole:
    """A provider that downloads whole files: two tiles, the second 250 m off the line."""

    def __init__(self):
        self.asked = []

    def tiles(self, bbox, cache):
        return [{"url": "near"}, {"url": "far"}]

    def download(self, url, pts, band, cache):
        self.asked.append((url, band))
        return url == "near" or band >= 250


def _stage(**cfg):
    sc = {"enabled": True, "trees": True, "max_distance_m": 150.0, "far_trees_m": 0.0, **cfg}
    return SimpleNamespace(config=SimpleNamespace(scenery=SimpleNamespace(**sc)))


def test_the_band_reaches_the_far_trees():
    line = np.array([[0.0, 0.0], [100.0, 0.0]])
    p = _Whole()
    assert pc.fetch_for_scenery(_stage(), p, line, None) == 1  # no far trees: out to max_distance_m
    assert p.asked[0][1] == pc.SCENERY_SLACK + 150.0 + MARGIN + PAD
    p = _Whole()
    assert pc.fetch_for_scenery(_stage(far_trees_m=240.0), p, line, None) == 2  # out to far_trees_m
    assert p.asked[0][1] == pc.SCENERY_SLACK + 240.0 + MARGIN + PAD
    p = _Whole()
    pc.fetch_for_scenery(_stage(far_trees_m=240.0, trees=False), p, line, None)  # no trees: none far
    assert p.asked[0][1] == pc.SCENERY_SLACK + 150.0 + MARGIN + PAD


def test_nothing_without_scenery_or_whole_files():
    line = np.array([[0.0, 0.0], [100.0, 0.0]])
    assert pc.fetch_for_scenery(_stage(enabled=False), _Whole(), line, None) == 0
    copc = SimpleNamespace(tiles=lambda bbox, cache: [{"url": "x"}])  # reads chunks over HTTP: no download
    assert pc.fetch_for_scenery(_stage(), copc, line, None) == 0
