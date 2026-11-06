"""Local, geographic Overture Places Parquet adapter.

Set OVERTURE_PLACES_PATH to a local Places Parquet/GeoParquet file. The adapter
queries only rows inside an explicit WGS84 bounding box; it never downloads the
global dataset as part of a search.
"""

from pathlib import Path

from config.settings import settings


class OverturePlacesProvider:
    def __init__(self, path=None):
        self.path = str(path or settings.overture_places_path or "").strip()

    def search(self, keyword, country, state="", county="", city="", zip_code="", limit=500, bbox=None):
        if not self.path:
            raise RuntimeError("Overture Places is unavailable: configure OVERTURE_PLACES_PATH with a local Places Parquet dataset.")
        if not Path(self.path).is_file():
            raise RuntimeError("Overture Places is unavailable: configured dataset path is not a local file.")
        if not bbox or len(bbox) != 4:
            raise ValueError("Overture search requires an explicitly configured geographic bounding box.")

        try:
            import duckdb
        except ImportError as exc:
            raise RuntimeError("Overture Places requires the optional DuckDB dependency.") from exc

        south, west, north, east = (float(value) for value in bbox)
        # Overture Places schemas evolve. These columns match the current
        # geometry-centric Places parquet contract and failures are surfaced.
        query = """
            SELECT id, names.primary AS name, categories.primary AS category,
                   addresses[1].freeform AS address, websites[1] AS website,
                   phones[1] AS phone, emails[1] AS email,
                   ST_Y(ST_Centroid(geometry)) AS latitude,
                   ST_X(ST_Centroid(geometry)) AS longitude
            FROM read_parquet(?)
            WHERE ST_Intersects(geometry, ST_MakeEnvelope(?, ?, ?, ?, 4326))
              AND (lower(coalesce(names.primary, '')) LIKE ?
                   OR lower(coalesce(categories.primary, '')) LIKE ?)
            LIMIT ?
        """
        needle = f"%{keyword.strip().lower()}%"
        try:
            with duckdb.connect() as connection:
                connection.execute("INSTALL spatial; LOAD spatial;")
                rows = connection.execute(query, [self.path, west, south, east, north, needle, needle,
                                                   max(1, int(limit))]).fetchall()
        except Exception as exc:
            raise RuntimeError(f"Overture Places query failed: {exc}") from exc

        results = []
        for place_id, name, category, address, website, phone, email, lat, lon in rows:
            results.append({
                "business_name": name or "",
                "website": website or "",
                "industry": category or keyword,
                "description": "",
                "address": address or "",
                "city": city or "",
                "county": county or "",
                "state": state or "",
                "country": country or "",
                "zip_code": zip_code or "",
                "phone": phone or "",
                "email": email or "",
                "contact_name": "",
                "job_title": "",
                "linkedin_url": "",
                "source": "Overture Maps",
                "provider_id": f"overture:{place_id}",
                "latitude": lat,
                "longitude": lon,
                "source_metadata": {"overture_id": place_id},
            })
        return results
