"""Terrain (DTM) providers, highest resolution first: national ones, then Copernicus DEM (30 m, anywhere) where
none serves."""

from . import copernicus_dem, estonia_maaruum, icgc_met, ign_lidarhd, wales_lidar  # noqa: F401
