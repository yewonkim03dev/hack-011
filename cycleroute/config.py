"""Central configuration: material physics, emission factors, sample library, campus layout."""

from __future__ import annotations

import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
SAMPLE_DIR = os.path.join(DATA_DIR, "samples")
THUMB_DIR = os.path.join(DATA_DIR, "thumbs")
DB_PATH = os.path.join(DATA_DIR, "cycleroute.db")

# ---------------------------------------------------------------------------
# Material knowledge base
# ---------------------------------------------------------------------------
# `co2e_kg_per_kg` is the avoided emission factor: kg CO2e saved when 1 kg of the
# material is recycled instead of landfilled.  Values are order-of-magnitude
# figures assembled from EPA WARM v16 (PET/HDPE/corrugated), IAI aluminium
# primary-vs-recycled delta and beverage-carton LCA literature; they are
# indicative, not audited, and are exposed in one place so judges can swap in
# their own local factors.
MATERIALS = {
    "PET": {
        "label": "PET bottle (rPET #1)",
        "co2e_kg_per_kg": 1.90,
        "typical_item_kg": 0.028,
        "stream": "recycling",
        "color": "#38bdf8",
    },
    "HDPE": {
        "label": "HDPE container (#2)",
        "co2e_kg_per_kg": 1.55,
        "typical_item_kg": 0.060,
        "stream": "recycling",
        "color": "#a3e635",
    },
    "ALUMINUM_CAN": {
        "label": "Aluminium can",
        "co2e_kg_per_kg": 8.60,
        "typical_item_kg": 0.015,
        "stream": "recycling",
        "color": "#e2e8f0",
    },
    "PAPER_CARTON": {
        "label": "Paper / carton",
        "co2e_kg_per_kg": 1.05,
        "typical_item_kg": 0.030,
        "stream": "recycling",
        "color": "#f0abfc",
    },
    "MIXED": {
        "label": "Mixed / unknown resin",
        "co2e_kg_per_kg": 0.35,
        "typical_item_kg": 0.040,
        "stream": "landfill",
        "color": "#fb923c",
    },
}

MATERIAL_ORDER = ["PET", "HDPE", "ALUMINUM_CAN", "PAPER_CARTON", "MIXED"]

# Action catalogue returned to the operator.  `code` is stable for the API,
# `text` is what a resident or a sorting line operator actually reads.
ACTIONS = {
    "rinse": {
        "code": "rinse",
        "title": "Rinse and drain",
        "text": "Empty and rinse the container; food residue is the #1 cause of bale rejection.",
    },
    "remove_label": {
        "code": "remove_label",
        "title": "Remove label and cap",
        "text": "Peel the sleeve and separate the cap - mixed polymer labels downgrade the wash lot.",
    },
    "flatten": {
        "code": "flatten",
        "title": "Flatten before drop-off",
        "text": "Flattening raises bin density and cuts collection trips per tonne.",
    },
    "separate": {
        "code": "separate",
        "title": "Separate by resin",
        "text": "Keep this item out of the mixed stream; route it to the matching resin bay.",
    },
    "landfill": {
        "code": "landfill",
        "title": "Route to general waste",
        "text": "Contamination is too high to recover; sending it to recycling would spoil the lot.",
    },
    "accept": {
        "code": "accept",
        "title": "Accept as-is",
        "text": "Clean enough for the recycling stream - drop it in the nearest recycling bin.",
    },
}

# ---------------------------------------------------------------------------
# Vision thresholds (HSV uses OpenCV ranges: H 0-180, S 0-255, V 0-255)
# ---------------------------------------------------------------------------
VISION = {
    "bg_distance": 34.0,         # Lab/RGB distance that separates object from backdrop
    "specular_v": 232,           # V at which a pixel counts as a specular highlight
    "specular_s": 42,            # ...and it must be this desaturated
    "transparent_s": 48,         # desaturated + bright pixels behave like clear plastic
    "transparent_v": 168,
    "dark_v": 78,
    "edge_canny": (60, 160),
    "paper_print_tolerance": 0.45,
    "min_cluster_frac": 0.035,   # a colour cluster must cover 3.5% of the item to count
    "body_tolerance": 34.0,      # Lab distance still treated as body shading
    "residue_dark_delta": 26.0,  # L drop that marks soil rather than print
    "label_min_area": 0.004,     # 0.4% of the object area
    "residue_v_max": 132,
    "residue_s_max": 120,
}

# ---------------------------------------------------------------------------
# Logistics simulation parameters
# ---------------------------------------------------------------------------
LOGISTICS = {
    "fill_trigger_pct": 62.0,     # a bin is "ready" above this fill level
    "critical_fill_pct": 88.0,    # overflow risk - always serviced
    "truck_km_per_l": 7.6,        # diesel box truck, mixed urban driving
    "diesel_kg_co2e_per_l": 2.68,
    "baseline_mixing_penalty": 0.955,   # bale purity lost when everything is co-collected
    "min_purity_pct": 55.0,
    "grid_rows": 7,
    "grid_cols": 9,
    "block_km": 0.30,             # spacing between intersections
}

# 14 smart bins around a campus / neighbourhood, expressed as grid intersections.
# (row, col) is snapped to the road network; fill levels are the "last sensor read".
BINS = [
    {"id": "B01", "name": "Library North", "grid": (0, 1), "fill": 34, "alert": False, "purity": 96.0, "material": "PET"},
    {"id": "B02", "name": "Engineering Hall", "grid": (0, 4), "fill": 91, "alert": False, "purity": 94.0, "material": "PET"},
    {"id": "B03", "name": "Student Union", "grid": (1, 2), "fill": 77, "alert": True, "purity": 71.0, "material": "MIXED"},
    {"id": "B04", "name": "Cafeteria Dock", "grid": (1, 6), "fill": 96, "alert": True, "purity": 63.0, "material": "MIXED"},
    {"id": "B05", "name": "Dorm A", "grid": (2, 0), "fill": 52, "alert": False, "purity": 95.0, "material": "HDPE"},
    {"id": "B06", "name": "Dorm C", "grid": (2, 3), "fill": 68, "alert": False, "purity": 92.0, "material": "PET"},
    {"id": "B07", "name": "Sports Center", "grid": (2, 7), "fill": 41, "alert": False, "purity": 97.0, "material": "ALUMINUM_CAN"},
    {"id": "B08", "name": "Main Gate", "grid": (3, 5), "fill": 88, "alert": False, "purity": 90.0, "material": "PAPER_CARTON"},
    {"id": "B09", "name": "Bus Stop East", "grid": (4, 1), "fill": 24, "alert": False, "purity": 89.0, "material": "PAPER_CARTON"},
    {"id": "B10", "name": "Market Street", "grid": (4, 6), "fill": 73, "alert": False, "purity": 88.0, "material": "MIXED"},
    {"id": "B11", "name": "Park Pavilion", "grid": (5, 2), "fill": 58, "alert": False, "purity": 93.0, "material": "PET"},
    {"id": "B12", "name": "Clinic", "grid": (5, 7), "fill": 93, "alert": True, "purity": 66.0, "material": "MIXED"},
    {"id": "B13", "name": "Residence West", "grid": (6, 3), "fill": 47, "alert": False, "purity": 91.0, "material": "HDPE"},
    {"id": "B14", "name": "Recycling Yard", "grid": (6, 6), "fill": 81, "alert": False, "purity": 95.0, "material": "ALUMINUM_CAN"},
]

DEPOT = {"id": "DEPOT", "name": "Depot", "grid": (3, 3)}
