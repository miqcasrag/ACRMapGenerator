"""The Ground look preview draws the builder's patches: native_ground.js's ngVariant gives what NativeGround.Variant
(builder/tools/acr-ref/NativeGround.cs) gives, for the same seed, class, patch size and point.

The C# is read for its constants (so a change there fails here), the formula is written out once more in Python, and
the page's function is run in a headless Chrome or Edge (skipped when there is none)."""

import re
import subprocess
from pathlib import Path

import pytest
from test_page_loads import _browser

import acr_map_generator

ROOT = Path(__file__).resolve().parents[1]
JS = Path(acr_map_generator.__file__).parent / "gui" / "web" / "native_ground.js"
CS = ROOT / "builder" / "tools" / "acr-ref" / "NativeGround.cs"


def _i32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v >= 1 << 31 else v


def _hash(x: int, y: int, salt: int) -> float:
    h = (x * 374761393 + y * 668265263 + salt * 1442695041) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    h ^= h >> 16
    return (h & 0xFFFFFF) / 0x1000000


def _salt(seed: int, name: str) -> int:
    s = 17
    for ch in name:
        s = _i32(s * 31 + ord(ch))
    return _i32(seed * 7919 + s)


def _variant(x: float, y: float, patch: float, salt: int, n: int) -> int:
    def ease(t):
        return t * t * (3 - 2 * t)

    def lerp(a, b, t):
        return a + (b - a) * t

    gx, gy = x / patch, y / patch
    ix, iy = int(gx // 1), int(gy // 1)
    fx, fy = ease(gx - ix), ease(gy - iy)
    top = lerp(_hash(ix, iy, salt), _hash(ix + 1, iy, salt), fx)
    bottom = lerp(_hash(ix, iy + 1, salt), _hash(ix + 1, iy + 1, salt), fx)
    return min(max(int(lerp(top, bottom, fy) * n), 0), n - 1)


def test_the_python_copy_is_the_builders_formula():
    cs = CS.read_text(encoding="utf-8")
    for piece in (
        "uint h = (uint)(x * 374761393 + y * 668265263 + salt * 1442695041);",
        "h = (h ^ (h >> 13)) * 1274126177u;",
        "h ^= h >> 16;",
        "return (h & 0xFFFFFF) / (double)0x1000000;",
        "int salt = cfg.Seed * 7919 + c.Name.Aggregate(17, (h, ch) => h * 31 + ch);",
        "double gx = xCm / (cfg.PatchM * 100), gy = yCm / (cfg.PatchM * 100);",
        "static double Smooth(double t) => t * t * (3 - 2 * t);",
        "return Math.Clamp((int)(v * n), 0, n - 1);",
    ):
        assert piece in cs, (
            f"NativeGround.Variant changed: {piece!r} - update native_ground.js's ngVariant and this test"
        )


POINTS = [(x * 7.3 - 40, y * 11.9 - 60) for x in range(12) for y in range(12)]
CASES = [
    (1, "grass", 20, 2),
    (7, "grass", 5, 2),
    (999_999, "dirt", 200, 3),
    (0, "rock", 37.5, 4),
    (424242, "grass", 12, 2),
]


def test_the_preview_places_the_patches_as_the_builder(tmp_path):
    browser = _browser()
    if browser is None:
        pytest.skip("no Chrome or Edge to run the page's script in")
    calls = ",".join(f"[{seed},{name!r},{patch},{n}]" for seed, name, patch, n in CASES)
    pts = ",".join(f"[{x},{y}]" for x, y in POINTS)
    page = tmp_path / "preview.html"
    page.write_text(
        f'<!DOCTYPE html><html><body><script src="{JS.as_uri()}"></script><script>'
        f"const out = [{calls}].map(([seed, name, patch, n]) => {{ const salt = ngSalt(seed, name);"
        f" return [{pts}].map(([x, y]) => ngVariant(x, y, patch, salt, n)).join(''); }});"
        'const p = document.createElement("pre"); p.id = "out"; p.textContent = "OUT[" + out.join(",") + "]";'
        "document.body.append(p);</script></body></html>",
        encoding="utf-8",
    )
    args = [browser, "--headless=new", "--disable-gpu", "--no-sandbox", f"--user-data-dir={tmp_path / 'profile'}"]
    args += ["--allow-file-access-from-files", "--dump-dom", page.as_uri()]
    dom = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=120).stdout
    found = re.search(r'<pre id="out">OUT\[(.*?)\]</pre>', dom, re.S)
    assert found, "the page's script did not run"
    want = [
        "".join(str(_variant(x, y, patch, _salt(seed, name), n)) for x, y in POINTS) for seed, name, patch, n in CASES
    ]
    assert found.group(1).split(",") == want
    assert len(set("".join(want))) > 1  # the cases do mix textures
