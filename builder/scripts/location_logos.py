"""Location logos of the menu without System.Drawing (Windows-only in .NET): the same drawing in Pillow, for Linux.

    plates --specs a.json;dir --out DIR     menu-location-logos.ps1: the generated rally-plate logo of every spec with
                                            Location.GenLogo, 485x218 transparent PNG named <Row>.png
    fit --in IMAGE --out PNG                location-logo-png.ps1: an own logo fitted into the plate (white background
                                            connected to the border made transparent, cropped, scaled, centred)

The PowerShell scripts call this when they do not run on Windows (python: ACRMG_PYTHON, else python3); it needs Pillow,
numpy and scipy, which ACR Map Generator's environment has.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

W, H = 485, 218
SS = 4  # supersampling of the plate drawing (System.Drawing's AntiAlias)


# ---------------------------------------------------------------- plates (menu-location-logos.ps1)


def _arc(cx: float, cy: float, r: float, start: float, sweep: float, n: int = 16) -> list[tuple[float, float]]:
    a = np.radians(start + np.linspace(0, sweep, n))
    return list(zip(cx + r * np.cos(a), cy + r * np.sin(a)))


def _bezier(p0, p1, p2, p3, n: int = 32) -> list[tuple[float, float]]:
    t = np.linspace(0, 1, n)[:, None]
    pts = (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t**2 * p2 + t**3 * p3
    return [tuple(p) for p in pts]


def plate(grow: float) -> list[tuple[float, float]]:
    """Body 6..479 x 58..212 (corner 22) plus a centre arch rising to y 6, grown by `grow` px (the outline layers)."""
    x0, x1, y0, y1, r = 6 - grow, 479 + grow, 58 - grow, 212 + grow, 22 + grow
    pts = _arc(x0 + r, y0 + r, r, 180, 90)
    pts += [(96 - grow, y0)]
    pts += _bezier(
        np.array([96 - grow, y0]), np.array([140, 6 - grow]), np.array([345, 6 - grow]), np.array([389 + grow, y0])
    )
    pts += [(x1 - r, y0)]
    pts += _arc(x1 - r, y0 + r, r, 270, 90)
    pts += _arc(x1 - r, y1 - r, r, 0, 90)
    pts += _arc(x0 + r, y1 - r, r, 90, 90)
    return [(x * SS, y * SS) for x, y in pts]


def _font_file() -> str | None:
    if shutil.which("fc-match"):
        for pattern in ("Bahnschrift:semibold", "DejaVu Sans:bold", "Liberation Sans:bold", "Sans:bold"):
            try:
                f = subprocess.run(
                    ["fc-match", "-f", "%{file}", pattern], capture_output=True, text=True, timeout=10
                ).stdout
            except (OSError, subprocess.SubprocessError):
                break
            if f and Path(f).is_file():
                return f
    for f in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ):
        if Path(f).is_file():
            return f
    return None


FONT_FILE = _font_file()


def font(size: float) -> ImageFont.FreeTypeFont:
    px = max(1, int(round(size * SS)))
    if FONT_FILE:
        return ImageFont.truetype(FONT_FILE, px)
    return ImageFont.load_default(px)


def _text_centred(d: ImageDraw.ImageDraw, text: str, f, box: tuple[float, float, float, float]) -> None:
    x, y, w, h = (v * SS for v in box)
    d.text((x + w / 2, y + h / 2), text, font=f, fill=(255, 255, 255, 255), anchor="mm")


def draw_plate(name: str, colors: list[str]) -> Image.Image:
    rgba = [ImageColor.getcolor(c.strip(), "RGBA") for c in colors]
    img = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.polygon(plate(0), fill=ImageColor.getcolor("#9AA0A6", "RGBA"))
    d.polygon(plate(-2), fill=(255, 255, 255, 255))
    d.polygon(plate(-8), fill=rgba[0])
    stripes = rgba[1:]
    text_right = 470
    if stripes:
        # diagonal bands at the right end, clipped to the inner plate
        band = Image.new("RGBA", img.size, (0, 0, 0, 0))
        bd = ImageDraw.Draw(band)
        w = 18
        x = 440 - w * len(stripes)
        for i, c in enumerate(stripes):
            r = 520 if i == len(stripes) - 1 else x + w  # the last band runs to the plate's right edge
            bd.polygon([((x + 36) * SS, 0), ((r + 36) * SS, 0), (r * SS, H * SS), (x * SS, H * SS)], fill=c)
            x += w
        mask = Image.new("L", img.size, 0)
        ImageDraw.Draw(mask).polygon(plate(-8), fill=255)
        img.paste(band, (0, 0), Image.composite(band.getchannel("A"), Image.new("L", img.size, 0), mask))
        text_right = 440 - w * len(stripes) - 8
    cx = (16 + text_right) / 2
    _text_centred(d, "RALLY", font(34), (cx - 150, 66, 300, 44))
    upper, size = name.upper(), 76
    while True:
        f = font(size)
        width = d.textlength(upper, font=f) / SS
        size -= 2
        if not (width > text_right - 26 and size > 20):
            break
    _text_centred(d, upper, f, (16, 106, text_right - 16, 96))
    return img.resize((W, H), Image.Resampling.LANCZOS)


def plates(specs: str, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []
    for s in (p for p in specs.split(";") if p):
        p = Path(s)
        files += sorted(p.glob("*.json")) if p.is_dir() else [p]
    done: set[str] = set()
    for f in files:
        loc = json.loads(f.read_text(encoding="utf-8-sig")).get("Location") or {}
        row = loc.get("Row")
        if not loc.get("GenLogo") or not row or row in done:
            continue
        done.add(row)
        png = out / f"{row}.png"
        draw_plate(loc.get("Name", row), (loc.get("LogoColors") or "#1F3A93,#FFFFFF").split(",")).save(png)
        print(f"logo {row} -> {png}")
    return 0


# ---------------------------------------------------------------- fit (location-logo-png.ps1)


def clear_background(px: np.ndarray, tol: int) -> int:
    """Near-white pixels connected to the border become transparent; opaque pixels touching them get an alpha from how
    far they are from white (and the white mixed out of their colour), so the outline keeps no white fringe."""
    from scipy import ndimage

    rgb = px[..., :3].astype(np.int32)
    white = (px[..., 3] > 0) & np.all(255 - rgb <= tol, axis=-1)
    labels, _ = ndimage.label(white)  # 4-connected, as the flood fill
    border = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    cleared = np.isin(labels, border[border > 0])
    px[cleared] = 0
    opaque = px[..., 3] > 0
    near = np.zeros_like(cleared)
    near[1:] |= cleared[:-1]
    near[:-1] |= cleared[1:]
    near[:, 1:] |= cleared[:, :-1]
    near[:, :-1] |= cleared[:, 1:]
    edge = opaque & near
    c = px[edge][:, :3].astype(np.float64)
    a = np.clip(np.max(255 - c, axis=1) * 2, 32, 255)
    af = (a / 255.0)[:, None]
    f = np.clip((c - 255 * (1 - af)) / af, 0, 255).astype(np.uint8)
    px[edge] = np.concatenate([f, a[:, None].astype(np.uint8)], axis=1)
    return int(cleared.sum())


def fit(src: Path, out: Path, width: int, height: int, tol: int, keep_background: bool) -> int:
    img = Image.open(src).convert("RGBA")
    w, h = img.size
    px = np.array(img)
    has_alpha = bool((px[..., 3] < 250).any())
    cleared = 0
    if not keep_background and not has_alpha:
        cleared = clear_background(px, tol)
    ys, xs = np.nonzero(px[..., 3] > 8)
    if not len(xs):
        sys.exit(f"{src}: nothing visible left")
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    cw, ch = x1 - x0 + 1, y1 - y0 + 1
    s = min(width / cw, height / ch)
    dw, dh = max(1, round(cw * s)), max(1, round(ch * s))
    logo = Image.fromarray(px).crop((x0, y0, x1 + 1, y1 + 1)).resize((dw, dh), Image.Resampling.BICUBIC)
    dst = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dst.paste(logo, ((width - dw) // 2, (height - dh) // 2))
    out.parent.mkdir(parents=True, exist_ok=True)
    dst.save(out)
    note = " (has alpha)" if has_alpha else f", background cleared {cleared} px"
    print(f"logo {src.name}: {w}x{h}{note}, logo {cw}x{ch} -> {dw}x{dh} in {width}x{height} -> {out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plates")
    p.add_argument("--specs", required=True)
    p.add_argument("--out", required=True, type=Path)
    f = sub.add_parser("fit")
    f.add_argument("--in", dest="src", required=True, type=Path)
    f.add_argument("--out", required=True, type=Path)
    f.add_argument("--width", type=int, default=W)
    f.add_argument("--height", type=int, default=H)
    f.add_argument("--tolerance", type=int, default=40)
    f.add_argument("--keep-background", action="store_true")
    a = ap.parse_args()
    if a.cmd == "plates":
        return plates(a.specs, a.out)
    return fit(a.src, a.out, a.width, a.height, a.tolerance, a.keep_background)


if __name__ == "__main__":
    sys.exit(main())
