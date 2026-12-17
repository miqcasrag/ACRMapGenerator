"""Aerial imagery (orthophoto) providers, highest resolution first: national aerial imagery (IGN in France, the
countries of aerials.AERIALS), then Sentinel-2 (10 m, anywhere) where none serves."""

from . import aerials, ign_bdortho, sentinel2  # noqa: F401
