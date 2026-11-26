"""Build simplified topological major river basin (Päävesistöalueet) GeoJSON for Vuolas."""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

from syke_http import fetch_odata_all

REPO_ROOT = Path(__file__).resolve().parent.parent
RAW_SHP = REPO_ROOT / "data" / "raw" / "valuma" / "Paajako.shp"
OUT_GEOJSON = REPO_ROOT / "web" / "public" / "data" / "catchments.geojson"
OUT_LABELS = REPO_ROOT / "web" / "public" / "data" / "catchment_labels.geojson"
ODATA_BASE = "https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.1/odata"

# Official SYKE 1993 Päävesistöalueet names for small un-gauged coastal/border watersheds
FALLBACK_BASIN_NAMES: dict[int, str] = {
    5: "Juustilanjoki",
    8: "Vilajoki",
    10: "Tervajoki",
    45: "Oravaistenjoki",
    52: "Pöntiönjoki",
    55: "Liminkaoja",
    62: "Olhavanjoki",
    66: "Kaakamajoki",
    70: "Uutuanjoki",
    81: "Suomenlahden rannikko",
    82: "Suomenlahden rannikko",
    83: "Saaristomeren rannikko",
    84: "Selkämeren rannikko",
    85: "Merenkurkun rannikko",
    86: "Perämeren rannikko",
    91: "Ahvenanmaa",
}


def fetch_basin_names() -> dict[int, str]:
    rows = fetch_odata_all(
        ODATA_BASE,
        "Paikka",
        {"$select": "H_PaaVesal_Id,PaaVesalNimi"},
    )
    names: dict[int, str] = dict(FALLBACK_BASIN_NAMES)
    for r in rows:
        bid = r.get("H_PaaVesal_Id")
        bname = r.get("PaaVesalNimi")
        if bid is not None and bname:
            names[int(bid)] = str(bname).strip()
    return names


def main():
    OUT_GEOJSON.parent.mkdir(parents=True, exist_ok=True)
    gdf = gpd.read_file(RAW_SHP).to_crs("EPSG:3067")
    gdf["basin_id"] = pd.to_numeric(gdf["PaajakoTun"], errors="coerce").fillna(0).astype(int)
    gdf["area_km2"] = (gdf["Shape_STAr"].astype(float) / 1e6).round(1)

    # Dissolve multiparts by basin_id if any split rows exist
    gdf = gdf.dissolve(by="basin_id", as_index=False, aggfunc={"area_km2": "sum"})
    gdf["area_km2"] = gdf["area_km2"].round(1)

    basin_names = fetch_basin_names()
    gdf["basin"] = gdf["basin_id"].map(lambda i: basin_names.get(int(i), f"Vesistöalue {i}"))

    # Drop tiny sea skerries (< 4 km²) in coastal MultiPolygons before coverage_simplify
    def drop_tiny_islets(geom):
        if geom.geom_type != "MultiPolygon":
            return geom
        kept = [p for p in geom.geoms if p.area >= 4_000_000.0]
        if not kept:
            kept = [max(geom.geoms, key=lambda p: p.area)]
        return kept[0] if len(kept) == 1 else shapely.MultiPolygon(kept)

    gdf["geometry"] = [drop_tiny_islets(g) for g in gdf.geometry]

    # Coverage simplify preserves shared boundaries between neighboring basins without gaps/slivers
    simplified_geoms = shapely.coverage_simplify(gdf.geometry.to_numpy(), tolerance=300.0)
    gdf["geometry"] = simplified_geoms

    # Compute interior pole-of-inaccessibility label points in EPSG:3067 before reprojecting
    label_pts_3067 = [shapely.ops.polylabel(g.geoms[0] if g.geom_type == "MultiPolygon" else g, tolerance=500.0)
                      if g.geom_type == "Polygon"
                      else shapely.ops.polylabel(max(g.geoms, key=lambda p: p.area), tolerance=500.0)
                      for g in gdf.geometry]
    labels_gdf = gpd.GeoDataFrame(
        gdf[["basin_id", "basin", "area_km2"]].copy(),
        geometry=label_pts_3067,
        crs="EPSG:3067",
    ).to_crs("EPSG:4326")

    wgs_gdf = gdf[["basin_id", "basin", "area_km2", "geometry"]].to_crs("EPSG:4326")

    # Write compact 4-decimal coordinate GeoJSON
    poly_features = []
    for row in wgs_gdf.itertuples():
        prec_geom = shapely.set_precision(row.geometry, 0.0001)
        geom_json = json.loads(shapely.to_geojson(prec_geom))
        poly_features.append(
            {
                "type": "Feature",
                "id": int(row.basin_id),
                "properties": {
                    "basin_id": int(row.basin_id),
                    "basin": row.basin,
                    "area_km2": float(row.area_km2),
                },
                "geometry": geom_json,
            }
        )

    label_features = []
    for row in labels_gdf.itertuples():
        label_features.append(
            {
                "type": "Feature",
                "properties": {
                    "basin_id": int(row.basin_id),
                    "basin": row.basin,
                    "area_km2": float(row.area_km2),
                },
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(float(row.geometry.x), 4), round(float(row.geometry.y), 4)],
                },
            }
        )

    OUT_GEOJSON.write_text(
        json.dumps({"type": "FeatureCollection", "features": poly_features}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    OUT_LABELS.write_text(
        json.dumps({"type": "FeatureCollection", "features": label_features}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"Wrote {len(poly_features)} major river basins -> {OUT_GEOJSON} ({OUT_GEOJSON.stat().st_size / 1024:.1f} KB)")
    print(f"Wrote {len(label_features)} label points -> {OUT_LABELS} ({OUT_LABELS.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
