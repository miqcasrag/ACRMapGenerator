"""The working CRS of a stage: the projected CRS (metres) its build computes in.

National open data comes in the country's official CRS, so a stage uses that one: the data is then read as it
comes, and a national provider added later serves stages made before it. The country is the location's
`[location] country`. Order: the country's official CRS (where the point is in its area of use), else the CRS
of the terrain provider at the point, else the point's UTM zone.
"""

from __future__ import annotations

from functools import cache

from pyproj import CRS

# "ETRS89 / UTM zone of the point" (EPSG:258xx): the official grid of countries that span several UTM zones.
ETRS89_UTM = "ETRS89_UTM"

# Official projected CRS per country (ISO 3166-1 alpha-2), as the national mapping agency publishes its data.
NATIONAL_CRS: dict[str, str] = {
    "AT": "EPSG:31287",  # MGI / Austria Lambert (BEV)
    "BE": "EPSG:3812",  # ETRS89 / Belgian Lambert 2008 (NGI)
    "CH": "EPSG:2056",  # CH1903+ / LV95 (swisstopo)
    "CZ": "EPSG:5514",  # S-JTSK / Krovak East North (ČÚZK)
    "DE": ETRS89_UTM,  # ETRS89 / UTM 32N, 33N (AdV, state survey offices)
    "EE": "EPSG:3301",  # Estonian Coordinate System of 1997 (Maa- ja Ruumiamet)
    "ES": ETRS89_UTM,  # ETRS89 / UTM 29N to 31N on the mainland (IGN-CNIG)
    "FI": "EPSG:3067",  # EUREF-FIN / TM35FIN (NLS)
    "FR": "EPSG:2154",  # RGF93 / Lambert-93 (IGN)
    "GB": "EPSG:27700",  # OSGB36 / British National Grid (Ordnance Survey)
    "GR": "EPSG:2100",  # GGRS87 / Greek Grid (Ktimatologio)
    "HR": "EPSG:3765",  # HTRS96 / Croatia TM (DGU)
    "IE": "EPSG:2157",  # IRENET95 / Irish Transverse Mercator (Tailte Éireann)
    "IT": ETRS89_UTM,  # ETRS89 (RDN2008) / UTM 32N, 33N (IGM)
    "LT": "EPSG:3346",  # LKS94 / Lithuania TM (NŽT)
    "LV": "EPSG:3059",  # LKS-92 / Latvia TM (LĢIA)
    "NO": ETRS89_UTM,  # EUREF89 / UTM 32N, 33N, 35N (Kartverket)
    "NZ": "EPSG:2193",  # NZGD2000 / NZTM2000 (LINZ)
    "PL": "EPSG:2180",  # ETRF2000-PL / CS92 (GUGiK)
    "PT": "EPSG:3763",  # ETRS89 / Portugal TM06 (DGT)
    "SE": "EPSG:3006",  # SWEREF99 TM (Lantmäteriet)
    "SI": "EPSG:3794",  # Slovenia 1996 / Slovene National Grid (GURS)
}


def _zone(lon: float) -> int:
    return min(int((lon + 180) // 6) + 1, 60)


def utm_crs(lon: float, lat: float) -> str:
    """WGS84 / UTM zone of a point (EPSG:326xx north, 327xx south)."""
    return f"EPSG:{(32600 if lat >= 0 else 32700) + _zone(lon)}"


@cache
def _area(code: str) -> tuple[float, float, float, float] | None:
    a = CRS.from_user_input(code).area_of_use
    return a.bounds if a else None


def in_area(code: str, lon: float, lat: float) -> bool:
    """Is the point in the CRS's area of use (a WGS84 box from the EPSG database)?"""
    b = _area(code)
    return b is not None and b[0] <= lon <= b[2] and b[1] <= lat <= b[3]


def national_crs(lon: float, lat: float, country: str | None) -> str | None:
    """The country's official CRS at the point, or None (country not in the table, or the point outside the CRS's
    area of use, e.g. an overseas territory)."""
    entry = NATIONAL_CRS.get((country or "").upper())
    if entry == ETRS89_UTM:
        entry = f"EPSG:{25800 + _zone(lon)}" if lat >= 0 else None
    return entry if entry and in_area(entry, lon, lat) else None


def stage_crs(lon: float, lat: float, country: str | None = None) -> str:
    """Working CRS for a stage starting at the point: national CRS > terrain provider's CRS > UTM zone."""
    from . import registry

    return national_crs(lon, lat, country) or registry.native_crs(lon, lat)
