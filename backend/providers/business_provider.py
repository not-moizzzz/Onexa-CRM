"""OpenStreetMap Overpass business/place search adapter."""

import re
import time

import requests

from config.settings import settings
from providers.base_provider import BusinessSearchProvider


OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
_LAST_REQUEST_AT = 0.0
_OVERPASS_TIMEOUT = 35


def _term_pattern(keyword):
    terms = [part.strip() for part in re.split(r"[,;/]+", keyword) if part.strip()]
    return "|".join(re.escape(term) for term in terms) or ".*"


def _element_record(element, keyword, country, state, county, city, zip_code):
    tags = element.get("tags") or {}
    point = element if element.get("lat") is not None else element.get("center") or {}
    name = tags.get("name") or tags.get("brand") or tags.get("operator") or ""
    street = " ".join(part for part in (tags.get("addr:housenumber"), tags.get("addr:street")) if part)
    address_parts = [street, tags.get("addr:suburb"), tags.get("addr:city") or tags.get("addr:town") or tags.get("addr:village") or city,
                     tags.get("addr:state") or state, tags.get("addr:postcode") or zip_code, tags.get("addr:country") or country]
    address = ", ".join(part for part in address_parts if part)
    website = tags.get("contact:website") or tags.get("website") or ""
    if website and not website.lower().startswith(("http://", "https://")):
        website = "https://" + website
    categories = [value for key, value in tags.items() if key in {"amenity", "shop", "office", "craft", "tourism", "healthcare", "leisure"}]
    return {
        "business_name": name,
        "website": website,
        "industry": ", ".join(categories) or keyword,
        "description": tags.get("description", ""),
        "address": address,
        "city": tags.get("addr:city") or tags.get("addr:town") or tags.get("addr:village") or city or "",
        "county": tags.get("addr:county") or county or "",
        "state": tags.get("addr:state") or state or "",
        "country": tags.get("addr:country") or country or "",
        "zip_code": tags.get("addr:postcode") or zip_code or "",
        "phone": tags.get("contact:phone") or tags.get("phone") or "",
        "email": tags.get("contact:email") or tags.get("email") or "",
        "contact_name": "",
        "job_title": "",
        "linkedin_url": "",
        "source": "OpenStreetMap",
        "provider_id": f"osm:{element.get('type')}:{element.get('id')}",
        "latitude": point.get("lat"),
        "longitude": point.get("lon"),
        "source_metadata": {"osm_type": element.get("type"), "osm_id": element.get("id"), "tags": tags},
    }


class OSMOverpassProvider(BusinessSearchProvider):
    """Single bounded-area Overpass query; deliberately rate limited."""

    def search(self, keyword, country, state="", county="", city="", zip_code="", limit=50, bbox=None):
        global _LAST_REQUEST_AT
        if not bbox or len(bbox) != 4:
            raise ValueError("OSM search needs a geographic bounding box; no boundary lookup is configured.")
        south, west, north, east = (float(value) for value in bbox)
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
            raise ValueError("Invalid OSM bounding box.")
        pattern = _term_pattern(keyword)
        region = f"({south},{west},{north},{east})"
        query = (f"[out:json][timeout:25];"
                 f"(nwr[~\"^(name|brand|operator)$\"~\"{pattern}\",i]{region};"
                 f"nwr[~\"^(amenity|shop|office|craft|tourism|healthcare|leisure)$\"~\"{pattern}\",i]{region};);"
                 "out center tags;")
        last_error = None
        for endpoint in OVERPASS_URLS:
            wait = 1.0 - (time.monotonic() - _LAST_REQUEST_AT)
            if wait > 0:
                time.sleep(wait)
            try:
                _LAST_REQUEST_AT = time.monotonic()
                response = requests.post(endpoint, data={"data": query},
                                         headers={"User-Agent": settings.user_agent}, timeout=_OVERPASS_TIMEOUT)
                response.raise_for_status()
                payload = response.json()
                results = []
                for element in payload.get("elements", []):
                    record = _element_record(element, keyword, country, state, county, city, zip_code)
                    if record["business_name"]:
                        results.append(record)
                return results[:max(1, int(limit))]
            except Exception as exc:
                last_error = exc
        raise RuntimeError(f"OpenStreetMap Overpass search failed: {last_error}")
