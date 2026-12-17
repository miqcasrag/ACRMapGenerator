"""Façades of the building boxes with storeys: one small procedural texture atlas (render/facades.dds, numpy only, no
game pixels) and the `acr_facade` field of their templates, with which the builder's fork extension draws each wall as
cells a bay wide and a storey high, each cell a piece of the atlas.

The atlas (ATLAS px square, BC1 with mips, about 0.7 MB in the installed stage) is a 4 x 4 grid of CELL px cells, each
one bay (BAY_M) by one storey (FLOOR_M):
- row 0, the ground floor, shared by every colour: a grey stone plinth with a shop's roller shutter, a shop window, a
  doorway, a window behind a grille;
- rows 1-3, the upper floors in one plaster colour each (COLOURS): a window with its roller shutter a quarter, two
  thirds and nearly all the way down, and a balcony (a door, its slab and railing).
The plaster's grain tiles across cells and storeys (one noise tile, wrapped), so the cells join in any order. The
builder picks per building's wall which bays are balconies (BALCONY_SHARE of them, a whole column) and, per cell, which
window or ground floor; the colour is the template's, one per building (FACADE_COLOURS templates).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter

from .dds import write_bc1_dds

ATLAS = 1024  # px
CELL = 256  # px: a bay by a storey
BAY_M = 3.4  # m
FLOOR_M = 3.0  # m
INSET = 1.5  # px each cell's UVs stay inside its edges (bilinear filtering)
BALCONY_SHARE = 0.35
TEXTURE = "render/facades.dds"  # in the Stage IR folder
# plaster, roller shutter (RGB)
COLOURS = (
    ((201, 167, 116), (118, 94, 70)),  # ochre, brown shutters
    ((224, 218, 203), (148, 148, 143)),  # off-white, grey shutters
    ((206, 152, 126), (226, 220, 204)),  # salmon, cream shutters
)
FACADE_COLOURS = len(COLOURS)
PLINTH = (146, 138, 127)
FRAME = (226, 224, 218)
GLASS = (52, 62, 74)
SILL = (214, 210, 200)
IRON = (40, 40, 42)
SEED = 20261209


def facade_template(colour: int) -> str:
    return f"acrmg_building_facade_{colour}"


class _Canvas:
    """The atlas being drawn: rectangles in metres within a cell (x from its left edge, y up from its floor)."""

    def __init__(self):
        self.px = np.zeros((ATLAS, ATLAS, 3), np.float32)

    def rect(self, col: int, row: int, x0: float, y0: float, x1: float, y1: float, rgb) -> None:
        sx, sy = CELL / BAY_M, CELL / FLOOR_M
        c0, c1 = col * CELL + int(round(x0 * sx)), col * CELL + int(round(x1 * sx))
        r0, r1 = row * CELL + int(round((FLOOR_M - y1) * sy)), row * CELL + int(round((FLOOR_M - y0) * sy))
        lo_c, hi_c = col * CELL, (col + 1) * CELL
        lo_r, hi_r = row * CELL, (row + 1) * CELL
        self.px[max(r0, lo_r) : min(r1, hi_r), max(c0, lo_c) : min(c1, hi_c)] = rgb

    def lines(self, col, row, x0, x1, y0, y1, step, width, rgb) -> None:
        """Horizontal lines every `step` m from y1 down to y0 (shutter slats, stone joints)."""
        y = y1 - step
        while y > y0:
            self.rect(col, row, x0, y, x1, min(y + width, y1), rgb)
            y -= step

    def bars(self, col, row, x0, x1, y0, y1, step, width, rgb) -> None:
        """Vertical bars every `step` m from x0 to x1 (railings, grilles)."""
        x = x0
        while x <= x1 + 1e-6:
            self.rect(col, row, x - width / 2, y0, x + width / 2, y1, rgb)
            x += step


def _shade(rgb, k: float) -> tuple:
    return tuple(c * k for c in rgb)


def _window(cv: _Canvas, col: int, row: int, shutter_rgb, down: float) -> None:
    """A 1.2 x 1.4 m window, its sill 0.9 m above the floor, its roller shutter `down` of the way down."""
    x0, x1, y0, y1 = 1.1, 2.3, 0.9, 2.3
    cv.rect(col, row, x0 - 0.07, y0 - 0.07, x1 + 0.07, y1 + 0.07, FRAME)
    cv.rect(col, row, x0, y0, x1, y1, GLASS)
    cv.rect(col, row, 1.68, y0, 1.72, y1, FRAME)
    cut = y1 - down * (y1 - y0)
    cv.rect(col, row, x0, cut, x1, y1, shutter_rgb)
    cv.lines(col, row, x0, x1, cut, y1, 0.06, 0.015, _shade(shutter_rgb, 0.8))
    cv.rect(col, row, x0 - 0.1, y1 + 0.07, x1 + 0.1, y1 + 0.25, _shade(shutter_rgb, 0.78))  # shutter box
    cv.rect(col, row, x0 - 0.12, y0 - 0.13, x1 + 0.12, y0 - 0.06, SILL)


def _balcony(cv: _Canvas, col: int, row: int, shutter_rgb) -> None:
    """A 1.0 x 2.2 m door onto a balcony: its slab 1.8 m wide and an iron railing 1.0 m high."""
    x0, x1, y0, y1 = 1.2, 2.2, 0.15, 2.35
    cv.rect(col, row, x0 - 0.07, y0, x1 + 0.07, y1 + 0.07, FRAME)
    cv.rect(col, row, x0, y0, x1, y1, GLASS)
    cv.rect(col, row, 1.68, y0, 1.72, y1, FRAME)
    cut = y1 - 0.4 * (y1 - y0)
    cv.rect(col, row, x0, cut, x1, y1, shutter_rgb)
    cv.lines(col, row, x0, x1, cut, y1, 0.06, 0.015, _shade(shutter_rgb, 0.8))
    cv.rect(col, row, x0 - 0.1, y1 + 0.07, x1 + 0.1, y1 + 0.25, _shade(shutter_rgb, 0.78))
    bx0, bx1 = 0.8, 2.6
    cv.rect(col, row, bx0, 0.0, bx1, 0.15, (196, 194, 186))  # slab
    cv.rect(col, row, bx0, -0.05, bx1, 0.0, (120, 118, 112))  # its shadow on the floor below
    cv.bars(col, row, bx0 + 0.03, bx1 - 0.03, 0.15, 1.15, 0.12, 0.025, IRON)
    cv.rect(col, row, bx0, 1.1, bx1, 1.17, IRON)


def _ground(cv: _Canvas, col: int) -> None:
    """Ground-floor cell `col`: plinth, then a shop shutter, a shop window, a doorway or a grilled window."""
    cv.lines(col, 0, 0.0, BAY_M, 0.0, FLOOR_M, 0.5, 0.025, _shade(PLINTH, 0.82))  # stone courses
    if col == 0:  # shop: metal roller shutter
        cv.rect(col, 0, 0.35, 0.0, 3.05, 2.6, (88, 90, 94))
        cv.lines(col, 0, 0.35, 3.05, 0.0, 2.6, 0.08, 0.02, (112, 114, 118))
        cv.rect(col, 0, 0.3, 2.6, 3.1, 2.75, (70, 72, 76))
    elif col == 1:  # shop window
        cv.rect(col, 0, 0.35, 0.0, 3.05, 2.6, (70, 72, 76))
        cv.rect(col, 0, 0.45, 0.45, 2.95, 2.5, (60, 72, 84))
        cv.rect(col, 0, 1.68, 0.45, 1.74, 2.5, (70, 72, 76))
        cv.rect(col, 0, 0.45, 0.1, 2.95, 0.45, (98, 100, 104))
    elif col == 2:  # doorway: wooden door under a fanlight
        cv.rect(col, 0, 1.05, 0.0, 2.35, 2.7, (205, 200, 190))
        cv.rect(col, 0, 1.15, 0.0, 2.25, 2.25, (92, 62, 40))
        cv.rect(col, 0, 1.68, 0.0, 1.72, 2.25, (70, 46, 30))
        cv.rect(col, 0, 1.15, 2.3, 2.25, 2.6, GLASS)
    else:  # window behind a grille
        cv.rect(col, 0, 1.0, 0.95, 2.4, 2.45, FRAME)
        cv.rect(col, 0, 1.07, 1.02, 2.33, 2.38, GLASS)
        cv.bars(col, 0, 1.1, 2.3, 0.95, 2.45, 0.15, 0.03, IRON)
        cv.rect(col, 0, 1.0, 1.65, 2.4, 1.69, IRON)
    cv.rect(col, 0, 0.0, 2.85, BAY_M, FLOOR_M, _shade(PLINTH, 0.7))  # the first floor's slab


def atlas() -> np.ndarray:
    """The façade atlas, ATLAS x ATLAS x 3 uint8 (the same every time: seeded)."""
    rng = np.random.default_rng(SEED)
    grain = gaussian_filter(rng.normal(0, 1, (CELL, CELL)), 3.0, mode="wrap")
    grain = gaussian_filter(rng.normal(0, 1, (CELL, CELL)), 14.0, mode="wrap") * 2.5 + grain  # blotches and grain
    grain /= np.abs(grain).max()
    cv = _Canvas()
    for col in range(4):
        cv.rect(col, 0, 0.0, 0.0, BAY_M, FLOOR_M, PLINTH)
        _ground(cv, col)
    for k, (plaster, shutter) in enumerate(COLOURS):
        row = k + 1
        for col in range(4):
            cv.rect(col, row, 0.0, 0.0, BAY_M, FLOOR_M, plaster)
            cv.rect(col, row, 0.0, 0.0, BAY_M, 0.12, _shade(plaster, 0.86))  # the slab's line
            if col < 3:
                _window(cv, col, row, shutter, (0.25, 0.65, 0.92)[col])
            else:
                _balcony(cv, col, row, shutter)
    tile = 1.0 + 0.06 * np.tile(grain, (ATLAS // CELL, ATLAS // CELL))
    return np.clip(np.rint(cv.px * tile[..., None]), 0, 255).astype(np.uint8)


def _cell_uv(col: int, row: int) -> list[float]:
    return [
        round((col * CELL + INSET) / ATLAS, 6),
        round((row * CELL + INSET) / ATLAS, 6),
        round(((col + 1) * CELL - INSET) / ATLAS, 6),
        round(((row + 1) * CELL - INSET) / ATLAS, 6),
    ]


def facade_field(colour: int) -> dict:
    """A template's `acr_facade` (the builder's fork extension): the atlas, a cell's size in metres and the cells
    (UV rectangles u0, v0, u1, v1; v down the image) of the ground floor, the windows and the balconies."""
    row = colour + 1
    return {
        "texture": TEXTURE,
        "bay_m": BAY_M,
        "floor_m": FLOOR_M,
        "ground": [_cell_uv(c, 0) for c in range(4)],
        "window": [_cell_uv(c, row) for c in range(3)],
        "balcony": [_cell_uv(3, row)],
        "balcony_share": BALCONY_SHARE,
    }


def write_atlas(ir_dir: Path) -> int:
    """render/facades.dds in the Stage IR folder; its size in bytes."""
    path = Path(ir_dir) / TEXTURE
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_bc1_dds(path, atlas())
