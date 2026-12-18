"""ETAK, the Estonian Topographic Database: fields, grassland, forest, yards and wetland of Estonia as polygons.

The Land and Spatial Development Board's WFS (GeoServer, no account, no key), one layer per sort of land, in EPSG:3301.
Where a layer has an area, `tyyp_tekst` says which sort it is (CLASSES). The areas leave no gaps and do not overlap.
Layers that give no class are not asked for: water, roads, buildings, and the lines (rows of trees, hedges), too narrow
for the ground's triangles in the game.

Usually 1 to 3 s a layer, at times up to 26 s, an empty one too: a request waits 90 s (wfs.py's default).

Licence: the board's open data licence (1 January 2025): commercial use and redistribution allowed, with the source and
the date the data was obtained named, and a link to the licence.
"""

from __future__ import annotations

from ...core.land_cover import FIELD
from ...core.registry import SourceInfo, register
from ..terrain.estonia_maaruum import CRS, ENVELOPE, LICENCE, LICENCE_URL
from .wfs import Layer, WfsLandUse

# layer -> its sorts of land (tyyp_tekst) -> the class (core/land_cover.py); "": known, no class of its own yet
CLASSES: dict[str, dict[str, str]] = {
    "e_301_muu_kolvik_a": {"Haljasala": "meadow", "Jäätmaa": ""},  # green area, waste land
    "e_301_muu_kolvik_ka": {
        "Karjäär": "",  # quarry
        "Kalmistu": "yard",  # cemetery
        "Sadam": "yard",  # harbour
        "Prügila": "yard",  # landfill
        "Spordikompleks": "meadow",  # sports ground
        "Lennuväli": "meadow",  # airfield
    },
    "e_302_ou_a": {"Eraõu": "yard", "Tootmisõu": "yard"},  # private, commercial
    "e_303_haritav_maa_a": {"Põld": FIELD, "Aianduslik maa": "meadow"},  # arable; orchards and gardens
    "e_304_lage_a": {"Rohumaa": "meadow", "Muu lage": "", "Liivane ala": "", "Klibune ala": ""},
    "e_305_puittaimestik_a": {"Mets": "forest", "Põõsastik": "scrub"},
    "e_306_margala_a": {"Madalsoo": "wetland", "Soovik": "wetland", "Raba": "wetland", "Õõtsik": "wetland"},
    "e_306_margala_ka": {"Roostik": "wetland"},  # reeds
    "e_307_turbavali_a": {"Turbaväli": "soil", "Mahajäetud turbaväli": "wetland"},  # peat cut now, and no longer
}


class EstoniaEtak(WfsLandUse):
    info = SourceInfo(
        id="ee_etak",
        kind="landuse",
        title="Estonian Topographic Database (ETAK)",
        coverage="Estonia",
        licence=LICENCE,
        attribution="Estonian Topographic Database {date}, Republic of Estonia Land and Spatial Development Board "
        f"({LICENCE_URL})",
        url="https://geoportaal.maaruum.ee/eng/spatial-data/estonian-topographic-database-p305.html",
        country="EE",
        envelope=ENVELOPE,
    )
    url = "https://gsavalik.envir.ee/geoserver/etak/ows"
    crs = CRS
    layers = tuple(Layer(f"etak:{name}", "etak_id", "tyyp_tekst", classes) for name, classes in CLASSES.items())


register(EstoniaEtak())
