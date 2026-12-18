"""The engine-neutral stage package, written end to end for a small stage (no network)."""

import json
from dataclasses import replace

import numpy as np
import rasterio
from rasterio.transform import from_origin

from acr_map_generator.core import manifest
from acr_map_generator.core.stage import load_stage
from acr_map_generator.export.package import write_package


def test_a_package_is_written_with_the_road_s_whole_width(example_location):
    toml = example_location() / "t.toml"
    text = toml.read_text(encoding="utf-8")
    toml.write_text(text + '\n[export.package]\nid = "TTest"\n', encoding="utf-8")
    area = load_stage("x_t").area

    x0, y0, _, _ = area.projected_bbox()
    tif = area.kind_dir("terrain") / "dtm.tif"
    profile = {"driver": "GTiff", "width": 400, "height": 400, "count": 1, "dtype": "float32",
               "crs": area.crs, "transform": from_origin(x0, y0 + 400, 1, 1)}  # fmt: skip
    with rasterio.open(tif, "w", **profile) as d:
        d.write(np.full((400, 400), 50, np.float32), 1)
    manifest.record_derived(area, "terrain", tif, inputs=[], osm_derived=False)

    n = 101  # 200 m, 4 m to the left edge and 2.5 m to the right
    line = [[x0 + 100 + 2.0 * i, y0 + 200, 50.0] for i in range(n)]
    feat = {"type": "Feature", "geometry": {"type": "LineString", "coordinates": line},
            "properties": {"left_m": [4.0] * n, "right_m": [2.5] * n}}  # fmt: skip
    cl = area.kind_dir("centreline") / "centreline.geojson"
    cl.write_text(json.dumps({"type": "FeatureCollection", "features": [feat]}), encoding="utf-8")
    manifest.record_derived(area, "centreline", cl, inputs=["terrain"], osm_derived=False)

    stage = load_stage("x_t")
    route = stage.config.route.model_copy(update={"surfaces": []})  # the example's lie on its own road
    out = write_package(replace(stage, config=stage.config.model_copy(update={"route": route})))
    spline = json.loads((out / "spline.json").read_text(encoding="utf-8"))
    assert spline["width_m"] == [6.5] * n
    assert len(spline["points"]) == n
    meta = json.loads((out / "stage.json").read_text(encoding="utf-8"))
    assert meta["terrain"]["tiles"] and all((out / t["file"]).is_file() for t in meta["terrain"]["tiles"])
