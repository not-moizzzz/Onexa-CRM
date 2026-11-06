"""
Foursquare Places business search.

Moved verbatim from the original Streamlit app.py (search_foursquare)
so the FastAPI backend uses the exact same request, fields, location
hint (city, county, state, country), limit clamp (1-50) and result
mapping.
"""

import os

import requests

from config.settings import settings


def search_foursquare(
    keyword,
    country,
    state,
    county,
    city,
    zip_code,
    limit,
    offset=0,
    near_override=None,
    ll=None,
    radius=None,
):
    """
    Search businesses using the Foursquare Places API.

    County is included in the Foursquare `near` location hint
    so the search is more geographically specific.
    """

    # --------------------------------------------------------
    # API KEY
    # --------------------------------------------------------

    api_key = os.getenv(
        "FOURSQUARE_API_KEY"
    )

    if not api_key:

        api_key = getattr(
            settings,
            "foursquare_api_key",
            "",
        )

    if not api_key:

        raise RuntimeError(
            "FOURSQUARE_API_KEY was not found. "
            "Make sure it exists in your .env file."
        )

    # --------------------------------------------------------
    # LOCATION
    # --------------------------------------------------------

    location_parts = []

    if city:
        location_parts.append(
            city.strip()
        )

    if county and country != "United Arab Emirates":
        location_parts.append(
            county.strip()
        )

    if country == "Pakistan" and zip_code:
        location_parts.append(zip_code.strip())

    if country == "Canada" and zip_code:
        location_parts.append(zip_code.strip())

    if state:
        location_parts.append(
            state.strip()
        )

    if country:
        location_parts.append(
            country.strip()
        )

    near = near_override.strip() if near_override else ", ".join(location_parts)

    if not near:

        raise RuntimeError(
            "Please provide at least a county, state, or country."
        )

    # --------------------------------------------------------
    # LIMIT
    # --------------------------------------------------------

    limit = max(
        1,
        min(
            int(limit),
            50,
        ),
    )
    offset = max(0, int(offset or 0))

    # --------------------------------------------------------
    # FOURSQUARE API
    # --------------------------------------------------------

    url = (
        "https://places-api.foursquare.com/"
        "places/search"
    )

    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {api_key}",
        "X-Places-Api-Version": "2025-06-17",
    }

    params = {
        "query": keyword,
        "near": near,
        "limit": limit,
        "sort": "RELEVANCE",
        "fields": (
            "fsq_place_id,"
            "name,"
            "categories,"
            "location,"
            "latitude,"
            "longitude,"
            "tel,"
            "website,"
            "email"
        ),
    }

    if offset:
        params["offset"] = offset
    if ll:
        params["ll"] = ll
    if radius is not None:
        params["radius"] = max(0, min(int(radius), 100000))

    # --------------------------------------------------------
    # REQUEST
    # --------------------------------------------------------

    try:

        response = requests.get(
            url,
            headers=headers,
            params=params,
            timeout=30,
        )

    except requests.RequestException as e:

        raise RuntimeError(
            f"Foursquare connection failed: {e}"
        )

    # --------------------------------------------------------
    # HTTP ERROR
    # --------------------------------------------------------

    if response.status_code != 200:

        try:

            error_data = response.json()

        except Exception:

            error_data = response.text

        raise RuntimeError(
            f"Foursquare API failed "
            f"(HTTP {response.status_code}): "
            f"{error_data}"
        )

    # --------------------------------------------------------
    # JSON
    # --------------------------------------------------------

    try:

        data = response.json()

    except Exception as e:

        raise RuntimeError(
            f"Foursquare returned invalid JSON: {e}"
        )

    places = data.get(
        "results",
        []
    )

    results = []

    # --------------------------------------------------------
    # CONVERT TO LEAD FORMAT
    # --------------------------------------------------------

    for place in places:

        location = (
            place.get("location")
            or {}
        )

        # Places Search exposes coordinates as top-level latitude/longitude
        # fields (not a selectable `geocodes` field). Keep a response fallback
        # for compatible payloads, but request the supported fields above.
        geocodes = place.get("geocodes") or {}
        main_geocode = geocodes.get("main") or geocodes
        try:
            raw_latitude = place.get("latitude", main_geocode.get("latitude"))
            raw_longitude = place.get("longitude", main_geocode.get("longitude"))
            latitude = float(raw_latitude)
            longitude = float(raw_longitude)
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                latitude = longitude = None
        except (TypeError, ValueError):
            raw_latitude = main_geocode.get("latitude")
            raw_longitude = main_geocode.get("longitude")
            latitude = longitude = None

        coordinate_diagnostic = (
            "valid" if latitude is not None and longitude is not None
            else "missing" if raw_latitude is None and raw_longitude is None
            else "invalid"
        )

        categories = (
            place.get("categories")
            or []
        )

        category_names = []

        for category in categories:

            category_name = category.get(
                "name"
            )

            if category_name:

                category_names.append(
                    category_name
                )

        address = location.get(
            "formatted_address",
            "",
        )

        if not address:

            address_parts = []

            if location.get("address"):
                address_parts.append(
                    location.get("address")
                )

            if location.get("locality"):
                address_parts.append(
                    location.get("locality")
                )

            if location.get("region"):
                address_parts.append(
                    location.get("region")
                )

            if location.get("postcode"):
                address_parts.append(
                    location.get("postcode")
                )

            address = ", ".join(
                str(x)
                for x in address_parts
                if x
            )

        result = {

            "business_name":
                place.get(
                    "name",
                    "",
                ),

            # Search-result-only coordinates. They are not part of the
            # persisted lead schema; the map must use only provider data.
            "search_latitude": latitude,
            "search_longitude": longitude,
            "coordinate_diagnostic": coordinate_diagnostic,

            "website":
                place.get(
                    "website",
                    "",
                ),

            "industry":
                (
                    ", ".join(
                        category_names
                    )
                    if category_names
                    else keyword
                ),

            "description":
                "",

            "contact_name":
                "",

            "job_title":
                "",

            "email":
                place.get(
                    "email",
                    "",
                ),

            "phone":
                place.get(
                    "tel",
                    "",
                ),

            "address":
                address,

            "city":
                location.get(
                    "locality",
                    "",
                ),

            "county":
                county or "",

            "state":
                location.get(
                    "region",
                    state or "",
                ),

            "country":
                location.get(
                    "country",
                    country or "",
                ),

            "zip_code":
                location.get(
                    "postcode",
                    zip_code or "",
                ),

            "linkedin_url":
                "",

            "source":
                "Foursquare",

            "lead_score":
                0,

            "lead_status":
                "NEW",

            "email_status":
                "UNKNOWN",

            "email_sent":
                0,

            "sender_name":
                "",

            "campaign_id":
                "",

            "created_at":
                "",

            "updated_at":
                "",

            "sent_at":
                "",

            "ai_analysis":
                "",

            "services":
                ", ".join(
                    category_names
                ),
        }

        results.append(
            result
        )

    return results
