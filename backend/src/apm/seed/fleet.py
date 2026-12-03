"""Fictional customer fleet, technicians and calendars.

All company and person names are invented. City coordinates are real, so travel
times between sites are realistic. The pilot region is south-west Germany (Baden-Württemberg
and Bavarian Swabia): a compact service area of about 200 km, served by four technicians.
"""

from __future__ import annotations

# city -> (postal code, lat, lon)
CITIES: dict[str, tuple[str, float, float]] = {
    "Stuttgart": ("70173", 48.7758, 9.1829),
    "Ulm": ("89073", 48.4011, 9.9876),
    "Freiburg im Breisgau": ("79098", 47.9990, 7.8421),
    "Mannheim": ("68159", 49.4875, 8.4660),
    "Karlsruhe": ("76133", 49.0069, 8.4037),
    "Heilbronn": ("74072", 49.1427, 9.2109),
    "Pforzheim": ("75175", 48.8922, 8.6946),
    "Reutlingen": ("72764", 48.4914, 9.2043),
    "Augsburg": ("86150", 48.3705, 10.8978),
    "Friedrichshafen": ("88045", 47.6500, 9.4797),
    "Kempten (Allgäu)": ("87435", 47.7267, 10.3139),
    "Schwäbisch Hall": ("74523", 49.1123, 9.7376),
    "Aalen": ("73430", 48.8378, 10.0933),
}

_WEEKDAYS = ["mon", "tue", "wed", "thu", "fri"]
_ALL_DAYS = _WEEKDAYS + ["sat", "sun"]
_FULL_DAY = [["00:00", "24:00"]]


def _week(days: list[str], intervals: list[list[str]]) -> dict[str, list[list[str]]]:
    return {d: (intervals if d in days else []) for d in _ALL_DAYS}


# Standard machine operating patterns that a customer can choose in the portal.
USAGE_PATTERNS: dict[str, dict[str, list[list[str]]]] = {
    "one_shift": _week(_WEEKDAYS, [["06:00", "14:00"]]),
    "two_shift": _week(_WEEKDAYS, [["06:00", "22:00"]]),
    "two_shift_sat": {
        **_week(_WEEKDAYS, [["06:00", "22:00"]]),
        "sat": [["06:00", "14:00"]],
    },
    "three_shift": _week(_WEEKDAYS, _FULL_DAY),
    "continuous": _week(_ALL_DAYS, _FULL_DAY),
}

# tier -> (SLA response hours, legacy value per machine; contract values now come from the
# business case fees per machine, see apm.business_case)
TIER_TERMS = {
    "basic": (72, 1_500),
    "standard": (24, 3_000),
    "premium": (8, 5_500),
}

# name, industry, tier, usage pattern, downtime cost CHF/h, sites, machines, model weights
CUSTOMERS: list[dict] = [
    dict(name="Brauerei Talblick GmbH", aaas=1, industry="Food & beverage", tier="premium",
         pattern="three_shift", downtime_cost=2_000, sites=["Ulm"], machines=5,
         models={"AC-S45": 2, "AC-OF37": 3}),
    dict(name="Neckar Metallbau AG", aaas=1, industry="Metal fabrication", tier="standard",
         pattern="two_shift", downtime_cost=1_200, sites=["Heilbronn", "Stuttgart"], machines=6,
         models={"AC-S22": 2, "AC-S45": 3, "AC-S75V": 1}),
    dict(name="Rheinpharm Produktion GmbH", aaas=1, industry="Pharmaceuticals", tier="premium",
         pattern="continuous", downtime_cost=5_000, sites=["Mannheim", "Karlsruhe"], machines=7,
         models={"AC-OF37": 5, "AC-S45": 1}),
    dict(name="Alpenblick Molkerei eG", industry="Dairy", tier="standard",
         pattern="continuous", downtime_cost=2_500, sites=["Kempten (Allgäu)"], machines=4,
         models={"AC-OF37": 2, "AC-S22": 1}),
    dict(name="Kunststofftechnik Enz GmbH", industry="Plastics", tier="basic",
         pattern="two_shift", downtime_cost=900, sites=["Pforzheim"], machines=4,
         models={"AC-S22": 2, "AC-S45": 2}),
    dict(name="Schwaben Automotive Komponenten GmbH", aaas=2, industry="Automotive supplier",
         tier="premium", pattern="three_shift", downtime_cost=4_000,
         sites=["Stuttgart", "Reutlingen"], machines=8,
         models={"AC-S45": 3, "AC-S75V": 3, "AC-S22": 1}),
    dict(name="Schwarzwald Holzwerke KG", industry="Woodworking", tier="basic",
         pattern="one_shift", downtime_cost=500, sites=["Freiburg im Breisgau"], machines=3,
         models={"AC-S11": 2, "AC-S22": 1}),
    dict(name="Donau Druckerei GmbH", industry="Printing", tier="standard",
         pattern="two_shift_sat", downtime_cost=1_000, sites=["Ulm", "Augsburg"], machines=4,
         models={"AC-S11": 1, "AC-S22": 2}),
    dict(name="Bodensee Glas & Keramik AG", aaas=1, industry="Glass & ceramics", tier="premium",
         pattern="continuous", downtime_cost=3_500, sites=["Friedrichshafen"], machines=5,
         models={"AC-S75V": 2, "AC-S45": 2}),
    dict(name="Hohenlohe Textil GmbH", industry="Textiles", tier="basic",
         pattern="two_shift", downtime_cost=600, sites=["Schwäbisch Hall", "Aalen"],
         machines=4, models={"AC-S11": 2, "AC-S22": 2}),
]  # fmt: skip

TECHNICIANS: list[dict] = [
    dict(name="Jonas Becker", city="Stuttgart", skills=["basic_service", "airend", "valves"],
         cost=78),
    dict(name="Lea Hoffmann", city="Ulm", skills=["basic_service", "electrical", "refrigeration"],
         cost=74),
    dict(name="Murat Yilmaz", city="Mannheim", skills=["basic_service", "airend", "electrical"],
         cost=80),
    dict(name="Sofia Wagner", city="Freiburg im Breisgau",
         skills=["basic_service", "valves", "refrigeration"], cost=72),
]  # fmt: skip

TECHNICIAN_HOURS = _week(_WEEKDAYS, [["07:00", "16:00"]])

# Absences relative to the reference date: (technician, start offset days, length days, reason)
TECHNICIAN_ABSENCES = [
    ("Sofia Wagner", 7, 5, "Vacation"),
    ("Murat Yilmaz", 2, 2, "Training"),
]

# Customer blackout windows: (customer, site city or None, start offset days, length, reason)
BLACKOUT_WINDOWS = [
    ("Brauerei Talblick GmbH", None, 10, 7, "Christmas production peak"),
    ("Schwaben Automotive Komponenten GmbH", "Stuttgart", 3, 5, "Customer audit (IATF 16949)"),
    ("Rheinpharm Produktion GmbH", "Mannheim", 21, 14, "Validation batch, no interventions"),
    ("Donau Druckerei GmbH", None, 5, 3, "Large print order for key account"),
    ("Bodensee Glas & Keramik AG", None, 28, 7, "Furnace campaign start"),
]
