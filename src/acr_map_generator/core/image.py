"""Decode image bytes, e.g. the tiles an imagery provider's `fetch_jpeg()` returns."""

from __future__ import annotations

import warnings

import numpy as np
from rasterio.errors import NotGeoreferencedWarning
from rasterio.io import MemoryFile


def read_rgb(image: bytes) -> np.ndarray:
    """H x W x 3 uint8 from image bytes (JPEG, PNG, ...)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)  # a plain image: the tile's bounds are known
        with MemoryFile(image) as mf, mf.open() as src:
            return np.moveaxis(src.read([1, 2, 3]), 0, -1).copy()
