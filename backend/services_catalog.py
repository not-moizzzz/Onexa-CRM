"""
Official service catalog + keyword autocomplete and county data.

Moved verbatim from the original Streamlit app.py (OFFICIAL_SERVICES,
SERVICE_KNOWLEDGE, normalize_search_text, get_matching_services,
counties.json loading).
"""

import json
import os
import re

COUNTIES_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "counties.json",
)

try:
    with open(COUNTIES_FILE, "r", encoding="utf-8") as f:
        COUNTIES_BY_STATE = json.load(f)
    COUNTIES_ERROR = ""
except Exception as e:  # surfaced through /api/locations/states
    COUNTIES_BY_STATE = {}
    COUNTIES_ERROR = f"Could not load counties.json: {e}"


CANADIAN_PROVINCES = [
    ("Alberta", "AB"),
    ("British Columbia", "BC"),
    ("Manitoba", "MB"),
    ("New Brunswick", "NB"),
    ("Newfoundland and Labrador", "NL"),
    ("Nova Scotia", "NS"),
    ("Ontario", "ON"),
    ("Prince Edward Island", "PE"),
    ("Quebec", "QC"),
    ("Saskatchewan", "SK"),
]

UAE_EMIRATES = [
    ("Abu Dhabi", "AZ"),
    ("Dubai", "DU"),
    ("Sharjah", "SH"),
    ("Ajman", "AJ"),
    ("Umm Al Quwain", "UQ"),
    ("Ras Al Khaimah", "RK"),
    ("Fujairah", "FU"),
]

PAKISTAN_REGIONS = [
    ("Punjab", "PB"),
    ("Sindh", "SD"),
    ("Khyber Pakhtunkhwa", "KP"),
    ("Balochistan", "BA"),
    ("Islamabad Capital Territory", "ICT"),
    ("Gilgit-Baltistan", "GB"),
    ("Azad Jammu and Kashmir", "AJK"),
]


def get_counties(state_name):

    if not state_name:
        return []

    return COUNTIES_BY_STATE.get(
        state_name,
        []
    )


OFFICIAL_SERVICES = [
    "Architectural Plans",
    "Structural Services",
    "House Plans",
    "New Home Construction",
    "Basement Design",
    "Garage Design",
    "Deck Design",
    "Dock Design",
    "Swimming Pool Design",
    "Landscape Design",
    "Interior Design",
    "Exterior Design",
    "Wood / Timber Design",
    "Shop Drawings",
    "Cabinet & Millwork Design",
    "General Contractor Support",
    "Renovation & Remodeling",
    "Commercial Design & Construction",
    "Roofing Design",
    "Patio, Porch & Pergola Design",
]


SERVICE_KNOWLEDGE = {
    "Architectural Plans": [
        "architectural",
        "architecture",
        "architect",
        "floor plans",
        "floor plan",
        "room layouts",
        "site plans",
        "elevations",
        "building sections",
        "permit drawings",
        "construction drawings",
        "drawing sets",
        "architectural details",
        "as built",
        "as-built",
        "bim",
        "3d",
        "design drawings",
    ],

    "Structural Services": [
        "structural",
        "structure",
        "struct",
        "foundation",
        "footing",
        "beam",
        "beams",
        "column",
        "columns",
        "framing",
        "steel",
        "concrete",
        "wood structure",
        "load calculations",
        "load analysis",
        "seismic",
        "retrofit",
        "reinforcement",
        "connections",
        "structural drawings",
        "structural engineering",
    ],

    "House Plans": [
        "house",
        "houses",
        "home plans",
        "house plans",
        "floor plans",
        "custom house",
        "custom home",
        "home design",
        "residential plans",
        "residential design",
        "elevations",
        "building sections",
        "foundation",
        "framing",
        "permit package",
        "3d home",
    ],

    "New Home Construction": [
        "new home",
        "new house",
        "new construction",
        "new home construction",
        "home construction",
        "house construction",
        "residential construction",
        "construction company",
        "builders",
        "home builder",
        "general contractor",
        "construction documents",
        "foundation",
        "framing",
        "permit",
        "construction drawings",
    ],

    "Basement Design": [
        "basement",
        "basement design",
        "basement remodeling",
        "basement remodel",
        "basement renovation",
        "egress",
        "basement framing",
        "basement plans",
        "basement bathroom",
        "basement kitchen",
    ],

    "Garage Design": [
        "garage",
        "garage design",
        "garage plans",
        "garage builder",
        "garage addition",
        "garage conversion",
        "attached garage",
        "detached garage",
        "carport",
        "workshop",
        "storage",
    ],

    "Deck Design": [
        "deck",
        "decks",
        "deck design",
        "deck plans",
        "deck builder",
        "deck contractor",
        "decking",
        "deck framing",
        "deck footing",
        "deck stairs",
        "deck railing",
        "outdoor deck",
        "composite deck",
        "wood deck",
        "outdoor living",
    ],

    "Dock Design": [
        "dock",
        "docks",
        "dock design",
        "dock plans",
        "dock builder",
        "dock contractor",
        "boat dock",
        "marine contractor",
        "waterfront",
        "seawall",
        "dock construction",
        "dock framing",
    ],

    "Swimming Pool Design": [
        "pool",
        "pools",
        "swimming pool",
        "pool design",
        "pool plans",
        "pool builder",
        "pool contractor",
        "pool house",
        "pool deck",
        "pool remodeling",
        "pool renovation",
        "outdoor pool",
    ],

    "Landscape Design": [
        "landscape",
        "landscaping",
        "landscape design",
        "landscape contractor",
        "landscape architect",
        "hardscape",
        "garden",
        "walkways",
        "retaining wall",
        "pergola",
        "gazebo",
        "water feature",
        "outdoor kitchen",
        "outdoor living",
    ],

    "Interior Design": [
        "interior",
        "interior design",
        "kitchen",
        "bathroom",
        "bath",
        "living room",
        "bedroom",
        "furniture",
        "space planning",
        "cabinet",
        "cabinets",
        "millwork",
        "lighting",
        "finishes",
        "3d interior",
        "remodeling",
    ],

    "Exterior Design": [
        "exterior",
        "exterior design",
        "facade",
        "facade design",
        "elevation",
        "siding",
        "windows",
        "doors",
        "roofing",
        "porch",
        "patio",
        "balcony",
        "exterior remodeling",
        "exterior renovation",
        "3d exterior",
    ],

    "Wood / Timber Design": [
        "wood",
        "timber",
        "wood design",
        "timber design",
        "wood framing",
        "timber framing",
        "wood beams",
        "wood columns",
        "roof framing",
        "wood deck",
        "pergola",
        "gazebo",
        "wood connections",
        "wood shop drawings",
        "fabrication",
    ],

    "Shop Drawings": [
        "shop",
        "shop drawings",
        "shop drawing",
        "fabrication",
        "fabrication drawings",
        "architectural shop",
        "structural shop",
        "steel shop drawings",
        "concrete shop drawings",
        "rebar",
        "wood framing drawings",
        "millwork drawings",
        "cabinet drawings",
        "installation drawings",
        "as built",
        "as-built",
    ],

    "Cabinet & Millwork Design": [
        "cabinet",
        "cabinets",
        "cabinet design",
        "cabinet drawings",
        "millwork",
        "millwork design",
        "millwork drawings",
        "kitchen cabinet",
        "bathroom vanity",
        "vanity",
        "joinery",
        "built ins",
        "built-ins",
        "furniture",
        "fabrication",
        "installation",
    ],

    "General Contractor Support": [
        "general contractor",
        "general contractors",
        "gc",
        "contractor support",
        "construction support",
        "permit support",
        "construction documents",
        "drafting",
        "architectural drafting",
        "structural drafting",
        "shop drawings",
        "as built",
        "as-built",
        "revisions",
        "construction details",
        "3d coordination",
    ],

    "Renovation & Remodeling": [
        "renovation",
        "renovations",
        "remodel",
        "remodeling",
        "remodeler",
        "renovation company",
        "kitchen remodel",
        "bathroom remodel",
        "basement remodel",
        "garage conversion",
        "addition",
        "home addition",
        "existing building",
        "as built",
        "as-built",
        "permit",
    ],

    "Commercial Design & Construction": [
        "commercial",
        "commercial design",
        "commercial construction",
        "office",
        "retail",
        "restaurant",
        "hospitality",
        "warehouse",
        "industrial",
        "tenant improvement",
        "commercial architect",
        "commercial contractor",
        "developer",
        "bim",
        "revit",
        "construction plans",
    ],

    "Roofing Design": [
        "roof",
        "roofs",
        "roofing",
        "roof design",
        "roof plans",
        "roof framing",
        "roof replacement",
        "roof renovation",
        "roof contractor",
        "roofing contractor",
        "structural roof",
        "roof details",
        "roof construction",
    ],

    "Patio, Porch & Pergola Design": [
        "patio",
        "porch",
        "pergola",
        "gazebo",
        "outdoor",
        "outdoor living",
        "outdoor kitchen",
        "patio design",
        "porch design",
        "pergola design",
        "gazebo design",
        "patio plans",
        "porch plans",
        "outdoor design",
    ],
}


def normalize_search_text(text):

    text = str(text or "").lower().strip()

    text = text.replace("-", " ")
    text = text.replace("/", " ")

    text = re.sub(
        r"[^a-z0-9\s]",
        " ",
        text,
    )

    text = re.sub(
        r"\s+",
        " ",
        text,
    )

    return text


def get_matching_services(query):

    query = normalize_search_text(query)

    if not query:
        return []

    query_words = query.split()

    results = []

    for service in OFFICIAL_SERVICES:

        service_normalized = normalize_search_text(
            service
        )

        knowledge_items = [
            normalize_search_text(x)
            for x in SERVICE_KNOWLEDGE.get(
                service,
                []
            )
        ]

        score_value = 0

        if query == service_normalized:
            score_value += 1000

        if service_normalized.startswith(query):
            score_value += 500

        if query in service_normalized:
            score_value += 300

        for word in query_words:

            if word in service_normalized:
                score_value += 150

            for item in knowledge_items:

                if word == item:
                    score_value += 250

                elif item.startswith(word):
                    score_value += 180

                elif word in item:
                    score_value += 100

        for item in knowledge_items:

            if query == item:
                score_value += 400

            elif query in item:
                score_value += 250

        if score_value > 0:

            results.append(
                (
                    service,
                    score_value,
                )
            )

    results.sort(
        key=lambda x: (
            -x[1],
            OFFICIAL_SERVICES.index(x[0]),
        )
    )

    return [
        service
        for service, _
        in results
    ]
