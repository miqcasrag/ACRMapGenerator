import io
import json
import zipfile

import pytest

from acr_map_generator.core.trace import TraceError, classify, pick_trace, read_trace, stage_labels, surface_hint

GPX = """<?xml version="1.0"?>
<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">
  <wpt lat="42.10" lon="9.10"><name>start</name></wpt>
  <trk><name>SS1</name>
    <trkseg><trkpt lat="42.10" lon="9.10"/><trkpt lat="42.11" lon="9.10"/></trkseg>
    <trkseg><trkpt lat="42.11" lon="9.10"/><trkpt lat="42.12" lon="9.11"/></trkseg>
  </trk>
  <rte><name>other</name><rtept lat="43.0" lon="9.0"/><rtept lat="43.1" lon="9.0"/></rte>
</gpx>"""

KML = """<?xml version="1.0"?>
<kml xmlns="http://www.opengis.net/kml/2.2" xmlns:gx="http://www.google.com/kml/ext/2.2"><Document><Folder>
  <Placemark><name>Start</name><Point><coordinates>9.1,42.1,0</coordinates></Point></Placemark>
  <Placemark><name>Stage</name><LineString><coordinates>
    9.10,42.10,0 9.10,42.11,0
    9.11,42.12,0</coordinates></LineString></Placemark>
  <Placemark><name>Finish</name><Point><coordinates>9.11,42.12</coordinates></Point></Placemark>
  <Placemark><name>Drive</name><gx:Track><gx:coord>9.2 42.2 10</gx:coord><gx:coord>9.21 42.2 10</gx:coord></gx:Track>
  </Placemark>
</Folder></Document></kml>"""


def _write(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
    return p


def test_gpx_tracks_routes_and_waypoints(tmp_path):
    tf = read_trace(_write(tmp_path, "a.gpx", GPX))
    assert [ln.name for ln in tf.lines] == ["SS1 #1", "SS1 #2", "other"]
    assert tf.lines[0].coords == [(9.10, 42.10), (9.10, 42.11)]
    assert [(p.name, p.lon, p.lat) for p in tf.points] == [("start", 9.10, 42.10)]
    # the two segments of track SS1 are one stage line; "other" is a second one
    with pytest.raises(TraceError, match="--pick"):
        pick_trace(tf)
    t = pick_trace(tf, pick="SS1")
    assert t.kind == "line" and t.name == "SS1" and t.coords == [(9.10, 42.10), (9.10, 42.11), (9.11, 42.12)]
    assert pick_trace(tf, pick="2").name == "other"


def test_kml_lines_tracks_points(tmp_path):
    tf = read_trace(_write(tmp_path, "a.kml", KML))
    assert [ln.name for ln in tf.lines] == ["Stage", "Drive"]
    assert tf.lines[0].coords == [(9.10, 42.10), (9.10, 42.11), (9.11, 42.12)]
    assert tf.lines[1].coords == [(9.2, 42.2), (9.21, 42.2)]
    assert [p.name for p in tf.points] == ["Start", "Finish"]
    t = pick_trace(tf, pick="Stage")
    assert t.coords[-1] == (9.11, 42.12)
    assert t.marks == [] and t.skipped == ["Start", "Finish"]  # two stage lines: names without a code are not used
    pts = pick_trace(tf, use_points=True)
    assert pts.kind == "points" and pts.coords == [(9.1, 42.1), (9.11, 42.12)]
    assert pick_trace(tf, pick="Stage", reverse=True).coords[0] == (9.11, 42.12)


def test_kmz_reads_doc_kml(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("files/other.kml", "<kml/>")
        z.writestr("doc.kml", KML)
    tf = read_trace(_write(tmp_path, "a.kmz", buf.getvalue()))
    assert tf.format == "kmz" and [ln.name for ln in tf.lines] == ["Stage", "Drive"]


def test_geojson_multilinestring_and_crs(tmp_path):
    fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "SS2"},
                "geometry": {
                    "type": "MultiLineString",
                    "coordinates": [[[9.0, 42.0], [9.0, 42.01]], [[9.0, 42.01], [9.01, 42.02]]],
                },
            }
        ],
    }
    tf = read_trace(_write(tmp_path, "a.geojson", json.dumps(fc)))
    assert [ln.name for ln in tf.lines] == ["SS2 #1", "SS2 #2"]
    t = pick_trace(tf)  # parts join end to end
    assert t.coords == [(9.0, 42.0), (9.0, 42.01), (9.01, 42.02)]
    fc["crs"] = {"type": "name", "properties": {"name": "EPSG:2154"}}
    with pytest.raises(TraceError, match="WGS84"):
        read_trace(_write(tmp_path, "b.geojson", json.dumps(fc)))


def test_parts_of_one_line_are_joined_and_flipped(tmp_path):
    # a MultiLineString whose parts were drawn in different directions
    fc = {
        "type": "Feature",
        "properties": {"name": "SS2 Col"},
        "geometry": {
            "type": "MultiLineString",
            "coordinates": [[[9.0, 42.01], [9.0, 42.0]], [[9.01, 42.02], [9.0, 42.01]]],
        },
    }
    t = pick_trace(read_trace(_write(tmp_path, "c.json", json.dumps(fc))))
    assert t.name == "SS2 Col" and t.coords == [(9.0, 42.0), (9.0, 42.01), (9.01, 42.02)]


@pytest.mark.parametrize(
    "name, want",
    [
        ("start", ("start", None, None)),
        ("SS", ("start", None, None)),
        ("Départ", ("start", None, None)),
        ("split", ("split", None, None)),
        ("FF", ("finish", None, None)),
        ("Stop control", ("stop", None, None)),
        ("TarmacSmooth", (None, "TarmacSmooth", None)),
        ("gravelhard", (None, "GravelHard", None)),
        ("GravelFine", (None, "GravelFine", None)),
        ("start GravelHard", ("start", "GravelHard", None)),
        ("GravelHard wales", (None, "GravelHard", "wales")),  # a stretch's look
        ("start TarmacSmooth Alsace_Dark", ("start", "TarmacSmooth", "alsace_dark")),
        ("TarmacSmooth greece", (None, "TarmacSmooth", "greece")),  # Elatia's asphalt: greece is both kinds'
        ("TarmacSmooth wales", None),  # no Welsh asphalt
        ("GravelHard dirt", (None, "GravelHard", "dirt")),  # a dirt road, on either gravel
        ("start GravelFine Dirt_Red", ("start", "GravelFine", "dirt_red")),
        ("TarmacSmooth dirt", None),
        ("dirt", None),
        ("wales", None),  # a look needs its surface
        ("Concrete alsace", None),  # not a road surface: no look
        ("GravelHard wales elatia", None),
        ("tarmac", None),  # surfaces: the stage file's names only, no aliases
        ("loose", None),
        ("gravel_loose", None),
        ("Maurines", None),
        ("start start", None),
        ("", None),
    ],
)
def test_classify(name, want):
    assert classify(name) == want


def _pt(name, lon, lat):
    return {"type": "Feature", "properties": {"name": name}, "geometry": {"type": "Point", "coordinates": [lon, lat]}}


def _line(name, coords):
    return {"type": "Feature", "properties": {"name": name}, "geometry": {"type": "LineString", "coordinates": coords}}


def test_placemarks_belong_to_their_stage(tmp_path):
    fc = {
        "type": "FeatureCollection",
        "features": [
            _line("SS1 Maurines", [[9.0, 42.0], [9.0, 42.01]]),
            _line("SS2 Col", [[9.1, 42.0], [9.1, 42.01]]),
            _pt("SS1 start", 9.0, 42.001),
            _pt("SS1 TarmacSmooth", 9.0, 42.005),
            _pt("SS2 start", 9.1, 42.001),
            _pt("Maurines church", 9.0, 42.003),
            _pt("SS1 tarmac", 9.0, 42.006),  # misspelt: not a placemark name
            _pt("finish", 9.0, 42.009),  # no code, two stages: not used
        ],
    }
    t = pick_trace(read_trace(_write(tmp_path, "s.geojson", json.dumps(fc))), pick="ss1")
    assert [(m.name, m.timing, m.surface) for m in t.marks] == [
        ("SS1 start", "start", None),
        ("SS1 TarmacSmooth", None, "TarmacSmooth"),
    ]
    assert t.skipped == ["SS2 start", "Maurines church", "SS1 tarmac", "finish"]
    assert t.unknown == ["SS1 tarmac"]
    # one stage, no code: names that look like a surface are reported with what to write instead
    fc["features"] = [
        fc["features"][0],
        _pt("tarmac", 9.0, 42.005),
        _pt("Loose start", 9.0, 42.001),
        _pt("church", 9.0, 42.002),
    ]
    t = pick_trace(read_trace(_write(tmp_path, "h.geojson", json.dumps(fc))))
    assert t.unknown == ["tarmac", "Loose start"]
    assert surface_hint("tarmac") == "TarmacSmooth" and surface_hint("Loose start") == "GravelFine"
    assert "GravelHard" in surface_hint("gravel") and surface_hint("church") is None
    for name in ("SS1 Dirt", "dirt_red", "dirt_dark road", "GravelFine dirt-red"):
        assert "GravelHard dirt" in surface_hint(name)
    # one stage in the file: names without the code count too
    fc["features"] = [fc["features"][0], _pt("Finish", 9.0, 42.009)]
    t = pick_trace(read_trace(_write(tmp_path, "o.geojson", json.dumps(fc))))
    assert [(m.name, m.timing) for m in t.marks] == [("Finish", "finish")]


def test_rejects_bad_input(tmp_path):
    with pytest.raises(TraceError, match="unknown format"):
        read_trace(_write(tmp_path, "a.txt", "x"))
    with pytest.raises(TraceError, match="not valid XML"):
        read_trace(_write(tmp_path, "b.gpx", "<gpx"))
    with pytest.raises(TraceError, match="out of range"):
        read_trace(
            _write(
                tmp_path,
                "c.kml",
                "<kml><Placemark><LineString><coordinates>200,1 1,1</coordinates></LineString></Placemark></kml>",
            )
        )
    with pytest.raises(TraceError, match="fewer than two points"):
        pick_trace(read_trace(_write(tmp_path, "d.gpx", "<gpx/>")))


FOLDERS_KML = """<?xml version="1.0"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document>
  <Folder><name>SS1 Maurines</name>
    <Placemark><name>route</name><LineString><coordinates>9.0,42.0 9.0,42.01</coordinates></LineString></Placemark>
    <Placemark><name>start</name><Point><coordinates>9.0,42.001</coordinates></Point></Placemark>
    <Placemark><name>GravelFine</name><Point><coordinates>9.0,42.0</coordinates></Point></Placemark>
    <Placemark><name>SS1 finish</name><Point><coordinates>9.0,42.009</coordinates></Point></Placemark>
  </Folder>
  <Folder><name>SS2 Col</name>
    <Placemark><name>route</name><LineString><coordinates>9.1,42.0 9.1,42.01</coordinates></LineString></Placemark>
    <Placemark><name>start</name><Point><coordinates>9.1,42.001</coordinates></Point></Placemark>
    <Placemark><name>tarmac</name><Point><coordinates>9.1,42.005</coordinates></Point></Placemark>
  </Folder>
</Document></kml>"""


def test_kml_folders_group_a_stage(tmp_path):
    tf = read_trace(_write(tmp_path, "f.kml", FOLDERS_KML))
    # both lines are called "route": one per folder, not two parts of one line
    assert [(ln.name, ln.folder) for ln in tf.lines] == [("route", "SS1 Maurines"), ("route", "SS2 Col")]
    assert stage_labels(tf) == ["SS1 Maurines", "SS2 Col"]
    with pytest.raises(TraceError, match="--pick"):
        pick_trace(tf)
    t = pick_trace(tf, pick="SS1 Maurines")  # by folder name: its placemarks need no stage code
    assert t.name == "SS1 Maurines"  # the folder names the stage; the line is just "route"
    assert [(m.name, m.timing, m.surface) for m in t.marks] == [
        ("start", "start", None),
        ("GravelFine", None, "GravelFine"),
        ("SS1 finish", "finish", None),  # with the stage code (from the folder name) too
    ]
    t = pick_trace(tf, pick="ss2 col")
    assert [m.name for m in t.marks] == ["start"] and t.unknown == ["tarmac"]


SIDE_KML = """<?xml version="1.0"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>La Fauge</name>
<Folder><name>SS1</name><description>Col</description>
  <Folder><name>route</name>
    <Placemark><name>route</name><LineString><coordinates>6.00,45.00 6.00,45.01 6.00,45.02</coordinates></LineString></Placemark>
    <Placemark><name>start</name><Point><coordinates>6.00,45.001</coordinates></Point></Placemark>
  </Folder>
  <Folder><name>Side Roads</name>
    <Placemark><name>Chemin</name><LineString><coordinates>6.0005,45.01 6.00,45.01</coordinates></LineString></Placemark>
    <Placemark><name>far away</name><LineString><coordinates>6.10,45.10 6.11,45.10</coordinates></LineString></Placemark>
    <Placemark><name>a note</name><Point><coordinates>6.0005,45.01</coordinates></Point></Placemark>
  </Folder>
</Folder>
<Folder><name>SS2</name>
  <Placemark><name>route</name><LineString><coordinates>7.00,45.00 7.00,45.01</coordinates></LineString></Placemark>
  <Folder><name>sideRoads</name></Folder>
</Folder>
<Folder><name>SS3</name>
  <Placemark><name>route</name><LineString><coordinates>8.00,45.00 8.00,45.01</coordinates></LineString></Placemark>
</Folder>
</Document></kml>"""


def test_side_roads_folder_and_route_folder(tmp_path):
    tf = read_trace(_write(tmp_path, "a.kml", SIDE_KML))
    assert stage_labels(tf) == ["SS1", "SS2", "SS3"]  # side roads are not stages; the route sub-folder is the stage's
    t = pick_trace(tf, "SS1")
    assert t.place == "Col"
    assert [m.name for m in t.marks] == ["start"]  # placemarks in the route sub-folder count, the side roads' not
    assert [sr.name for sr in t.side_roads] == ["Chemin"]  # the far one belongs to no stage line
    assert pick_trace(tf, "SS2").side_roads == []  # an empty folder: no side roads (not "find them in OSM")
    assert pick_trace(tf, "SS3").side_roads is None  # no folder: the build finds them in OSM
