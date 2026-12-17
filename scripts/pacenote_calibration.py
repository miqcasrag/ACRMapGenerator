"""Calibrate pacenote severity against stock Assetto Corsa Rally tables.

Input: CSVs from the builder's `acr-ref pacenote-survey --legacy <root> --table <table> --cell <cell> --dump <prefix>`,
named `<Stage>_<Forward|Reverse>_<cell>_rows.csv` / `_spline.csv`, one pair per candidate cell (the CenterSpline of
the forward and the reverse direction live in different cells; the right one is picked from direction agreement).
The CSVs are game data: keep them outside the repository.

    uv run python scripts/pacenote_calibration.py <dump dir>

Measures every stock corner row on its driving spline with the same smoothing and curvature window as
`export/pacenotes.py`, then prints the current rule's confusion matrix, best-fit SCORE_CUTS (all stages and
leave-one-stage-out) and corner detection recall/precision for a few MIN_TURN values.
"""

from __future__ import annotations

import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from scipy.interpolate import CubicSpline

from acr_map_generator.export import pacenotes as pn

CORNER = re.compile(r"^(Left|Right)(\d|HP|AcuteHP|OpenHP|Square|Flat|Kink)$")
CALLED = re.compile(r"^(Left|Right)(\d|HP|AcuteHP|OpenHP|Square|Flat|Kink)$|^Kinks")
TRUTH = {"HP": "hairpin", "AcuteHP": "hairpin", "OpenHP": "hairpin", "Square": "square"}
LABELS = ["hairpin", "square", "1", "2", "3", "4", "5", "6"]


def load_spline(path: Path, sign: float = 1.0):
    """-> (t, plan, heading, radius) on the pacenotes.py resampling and smoothing. sign flips Y (UE is left-handed)."""
    a = np.genfromtxt(path, delimiter=",", names=True)
    ok = ~np.isnan(a["s_m"])
    s = a["s_m"][ok]
    t = np.arange(0, s[-1], pn.STEP_M)
    plan = np.column_stack([CubicSpline(s, a["x_m"][ok])(t), sign * CubicSpline(s, a["y_m"][ok])(t)])
    plan = pn._smooth(plan, pn.SMOOTH_M / pn.STEP_M)
    head = np.unwrap(np.arctan2(np.gradient(plan[:, 1]), np.gradient(plan[:, 0])))
    ia = np.clip(np.searchsorted(t, t - pn.WINDOW_M), 0, len(t) - 1)
    ib = np.clip(np.searchsorted(t, t + pn.WINDOW_M), 0, len(t) - 1)
    span = t[ib] - t[ia]
    k = np.where(span > 1, (head[ib] - head[ia]) / np.maximum(span, 1e-9), 0.0)
    r = np.where(np.abs(k) > 1e-6, 1 / np.maximum(np.abs(k), 1e-9), 1e9)
    return t, plan, head, r


def rows(path: Path):
    for line in path.read_text().splitlines()[1:]:
        f = line.split(",")
        yield float(f[1]), float(f[2]), f[7].split()


def measure(rows_csv: Path, spline):
    """-> [(direction, grade, turn_deg (+ = ccw), min_radius)] for rows with exactly one corner token."""
    t, _, head, r = spline
    out = []
    for s0, ln, toks in rows(rows_csv):
        cs = [m for tk in toks if (m := CORNER.match(tk))]
        i, j = np.searchsorted(t, s0), np.searchsorted(t, s0 + ln)
        if len(cs) == 1 and ln > 0 and j < len(t) and j > i:
            out.append((cs[0].group(1), cs[0].group(2), math.degrees(head[j] - head[i]), float(r[i : j + 1].min())))
    return out


def pick_cells(dump: Path):
    """For each stage/direction, the cell whose spline matches the table (directions all agree or all disagree)."""
    groups = defaultdict(dict)
    for p in dump.glob("*_rows.csv"):
        stage, direction, cell = p.name.split("_")[:3]
        groups[f"{stage}_{direction}"][cell] = p
    picked = {}
    for name, cells in sorted(groups.items()):
        best = None
        for p in cells.values():
            m = measure(p, load_spline(Path(str(p).replace("_rows", "_spline"))))
            agree = np.mean([(c[2] > 0) == (c[0] == "Left") for c in m if abs(c[2]) > 20])
            if best is None or abs(agree - 0.5) > abs(best[0] - 0.5):
                best = (agree, p)
        picked[name] = best
    return picked


def fit_cuts(items, a=0.5):
    """Thresholds on score = turn^a / r maximising exact matches of grades 1..6 (monotone, by dynamic programming)."""
    sc = np.array([t**a / max(r, 1) for _, g, t, r in items])
    g = np.array([g for _, g, _, _ in items])
    o = np.argsort(-sc)
    sc, g = sc[o], g[o]
    n = len(sc)
    cnt = np.zeros((7, n + 1))
    for c in range(1, 7):
        cnt[c, 1:] = np.cumsum(g == c)
    best = np.full((7, n + 1), -1.0)
    arg = np.zeros((7, n + 1), int)
    best[0, 0] = 0
    for c in range(1, 7):
        for i in range(n + 1):
            v = best[c - 1, : i + 1] + (cnt[c, i] - cnt[c, : i + 1])
            arg[c, i] = int(np.argmax(v))
            best[c, i] = v[arg[c, i]]
    js, i = [], n
    for c in range(6, 0, -1):
        i = arg[c, i]
        js.append(i)
    return [float((sc[j - 1] + sc[j]) / 2) if 0 < j < n else float(sc[0] + 1 if j == 0 else 0) for j in sorted(js)[1:]]


def graded_errors(fn, items):
    e = np.array([int(p) - g for _, g, t, r in items if (p := fn(t, r)).isdigit()])
    return np.mean(e == 0), np.mean(np.abs(e) <= 1), np.mean(e)


def with_cuts(cuts):
    def fn(t, r):
        saved = pn.SCORE_CUTS
        pn.SCORE_CUTS = list(zip(cuts, "12345", strict=True))
        try:
            return pn.severity(t, r)
        finally:
            pn.SCORE_CUTS = saved

    return fn


def main(dump: Path) -> None:
    picked = pick_cells(dump)
    sign = -1.0 if np.mean([a for a, _ in picked.values()]) < 0.5 else 1.0
    data = {}
    for name, (agree, p) in picked.items():
        data[name] = (p, measure(p, load_spline(Path(str(p).replace("_rows", "_spline")), sign)))
        print(
            f"{name}: {p.name.split('_')[2]}, direction agreement {abs(agree - 0.5) + 0.5:.2f}, {len(data[name][1])} corners"
        )
    allc = [(n, d, g, t, r) for n, (_, m) in data.items() for d, g, t, r in m]
    print(
        f"direction right: {np.mean([(t > 0) == (d == 'Left') for _, d, _, t, _ in allc if abs(t) >= pn.MIN_TURN]):.3f}"
    )

    conf = Counter((TRUTH.get(g, g), pn.severity(t, r)) for _, _, g, t, r in allc if g not in ("Flat", "Kink"))
    print(
        "\ncurrent rule, truth (rows) x predicted (columns):\n" + " " * 8 + "".join(f"{lab[:4]:>6}" for lab in LABELS)
    )
    for a in LABELS:
        print(f"{a:>8}" + "".join(f"{conf[(a, b)]:6d}" for b in LABELS))
    num = [(n, int(g), abs(t), r) for n, _, g, t, r in allc if g.isdigit()]
    e = graded_errors(pn.severity, num)
    print(f"graded: exact {e[0]:.2f}, within one step {e[1]:.2f}, bias {e[2]:+.2f}")

    cuts = fit_cuts(num)
    stages = sorted({n.split("_")[0] for n in data})
    loso = np.array(
        [
            graded_errors(
                with_cuts(fit_cuts([x for x in num if not x[0].startswith(h)])), [x for x in num if x[0].startswith(h)]
            )
            for h in stages
        ]
    )
    print(f"\nbest-fit SCORE_CUTS {[round(c, 3) for c in cuts]}: in-sample exact {graded_errors(with_cuts(cuts), num)[0]:.2f}; "
          f"leave-one-stage-out exact {loso[:, 0].mean():.2f}, within one {loso[:, 1].mean():.2f}, bias {loso[:, 2].mean():+.2f}")  # fmt: skip

    print("\nend to end (find_corners + severity on the stock splines, against the calls):")
    saved = pn.MAX_RADIUS, pn.MIN_TURN
    for mr, mt in sorted({saved, (140, 20), (200, 8), (200, 12), (300, 12), (400, 5)}):
        pn.MAX_RADIUS, pn.MIN_TURN = mr, mt
        rec, pre, err, hp = [0, 0], [0, 0], [], [0, 0]
        for p, _ in data.values():
            t, plan, _, _ = load_spline(Path(str(p).replace("_rows", "_spline")), sign)
            det = [(t[i], t[j], pn.severity(tu, r)) for i, j, tu, r in pn.find_corners(plan, t, 0, len(t) - 1)]
            calls = [(s0, s0 + ln, toks) for s0, ln, toks in rows(p) if any(CALLED.match(tk) for tk in toks)]
            hit = lambda a, b: a[0] <= b[1] + 5 and b[0] <= a[1] + 5  # noqa: E731
            rec = [rec[0] + sum(any(hit(c, d) for d in det) for c in calls), rec[1] + len(calls)]
            pre = [pre[0] + sum(any(hit(d, c) for c in calls) for d in det), pre[1] + len(det)]
            for d in det:
                m = [
                    g
                    for c in calls
                    if hit(d, c)
                    for tk in c[2]
                    if (x := CORNER.match(tk)) and (g := x.group(2)).isdigit()
                ]
                if m and d[2].isdigit():
                    err.append(int(d[2]) - int(m[0]))
            for c in calls:
                if any(tk.endswith("HP") for tk in c[2]):
                    hp = [hp[0] + any(hit(c, d) and d[2] == "hairpin" for d in det), hp[1] + 1]
        e = np.array(err)
        print(f"  MAX_RADIUS {mr:3.0f}, MIN_TURN {mt:2.0f}: found {rec[0] / rec[1]:.2f} of {rec[1]} calls, "
              f"precision {pre[0] / pre[1]:.2f}; grade exact {np.mean(e == 0):.2f}, within one {np.mean(np.abs(e) <= 1):.2f}, "
              f"bias {e.mean():+.2f}; hairpins {hp[0]}/{hp[1]}")  # fmt: skip
    pn.MAX_RADIUS, pn.MIN_TURN = saved


if __name__ == "__main__":
    main(Path(sys.argv[1]))
