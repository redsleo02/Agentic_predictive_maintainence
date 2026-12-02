"""Fictional customer fleet, technicians and calendars.

All company and person names are invented. City coordinates are real, so travel
times between sites are realistic.
"""

from __future__ import annotations

# city -> (postal code, lat, lon)
CITIES: dict[str, tuple[str, float, float]] = {
    "Hamburg": ("20095", 53.5511, 9.9937),
    "Berlin": ("10115", 52.5200, 13.4050),
    "Köln": ("50667", 50.9375, 6.9603),
    "Frankfurt am Main": ("60311", 50.1109, 8.6821),
    "Stuttgart": ("70173", 48.7758, 9.1829),
    "München": ("80331", 48.1351, 11.5820),
    "Leipzig": ("04109", 51.3397, 12.3731),
    "Hannover": ("30159", 52.3759, 9.7320),
    "Nürnberg": ("90402", 49.4521, 11.0767),
    "Dortmund": ("44135", 51.5136, 7.4653),
    "Bremen": ("28195", 53.0793, 8.8017),
    "Dresden": ("01067", 51.0504, 13.7373),
    "Augsburg": ("86150", 48.3705, 10.8978),
    "Bielefeld": ("33602", 52.0302, 8.5325),
    "Mannheim": ("68159", 49.4875, 8.4660),
    "Ulm": ("89073", 48.4011, 9.9876),
    "Regensburg": ("93047", 49.0134, 12.1016),
    "Kassel": ("34117", 51.3127, 9.4797),
    "Freiburg im Breisgau": ("79098", 47.9990, 7.8421),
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

# tier -> (SLA response hours, contract value per machine per year in EUR)
TIER_TERMS = {
    "basic": (72, 1_500),
    "standard": (24, 3_000),
    "premium": (8, 5_500),
}

# name, industry, tier, usage pattern, downtime cost EUR/h, sites, machines, model weights
CUSTOMERS: list[dict] = [
    dict(name="Brauerei Talblick GmbH", industry="Food & beverage", tier="premium",
         pattern="three_shift", downtime_cost=4_000, sites=["Nürnberg"], machines=5,
         models={"AC-S45": 2, "AC-OF37": 3}),
    dict(name="Nordwerft Metallbau AG", industry="Metal fabrication", tier="standard",
         pattern="two_shift", downtime_cost=2_500, sites=["Bremen", "Hamburg"], machines=6,
         models={"AC-S22": 2, "AC-S45": 3, "AC-S75V": 1}),
    dict(name="Rheinpharm Produktion GmbH", industry="Pharmaceuticals", tier="premium",
         pattern="continuous", downtime_cost=12_000, sites=["Köln", "Mannheim"], machines=7,
         models={"AC-OF37": 5, "AC-S45": 1}),
    dict(name="Alpenblick Molkerei eG", industry="Dairy", tier="standard",
         pattern="continuous", downtime_cost=5_000, sites=["Augsburg"], machines=4,
         models={"AC-OF37": 2, "AC-S22": 1}),
    dict(name="Kunststofftechnik Weser GmbH", industry="Plastics", tier="basic",
         pattern="two_shift", downtime_cost=1_800, sites=["Bielefeld"], machines=4,
         models={"AC-S22": 2, "AC-S45": 2}),
    dict(name="Sachsen Automotive Komponenten GmbH", industry="Automotive supplier",
         tier="premium", pattern="three_shift", downtime_cost=9_000,
         sites=["Leipzig", "Dresden"], machines=8,
         models={"AC-S45": 3, "AC-S75V": 3, "AC-S22": 1}),
    dict(name="Schwarzwald Holzwerke KG", industry="Woodworking", tier="basic",
         pattern="one_shift", downtime_cost=800, sites=["Freiburg im Breisgau"], machines=3,
         models={"AC-S11": 2, "AC-S22": 1}),
    dict(name="Donau Druckerei GmbH", industry="Printing", tier="standard",
         pattern="two_shift_sat", downtime_cost=2_000, sites=["Regensburg", "Ulm"], machines=4,
         models={"AC-S11": 1, "AC-S22": 2}),
    dict(name="Ruhr Glas & Keramik AG", industry="Glass & ceramics", tier="premium",
         pattern="continuous", downtime_cost=7_500, sites=["Dortmund"], machines=5,
         models={"AC-S75V": 2, "AC-S45": 2}),
    dict(name="Hessen Textil GmbH", industry="Textiles", tier="basic",
         pattern="two_shift", downtime_cost=1_200, sites=["Kassel", "Frankfurt am Main"],
         machines=4, models={"AC-S11": 2, "AC-S22": 2}),
]  # fmt: skip

TECHNICIANS: list[dict] = [
    dict(name="Jonas Becker", city="Hamburg", skills=["basic_service", "airend"], cost=72),
    dict(name="Lea Hoffmann", city="Berlin", skills=["basic_service", "electrical"], cost=74),
    dict(name="Murat Yilmaz", city="Köln", skills=["basic_service", "valves", "airend"], cost=82),
    dict(name="Sofia Wagner", city="Frankfurt am Main",
         skills=["basic_service", "refrigeration"], cost=70),
    dict(name="Tobias Schulz", city="Stuttgart",
         skills=["basic_service", "electrical", "valves"], cost=80),
    dict(name="Anna Keller", city="München",
         skills=["basic_service", "airend", "refrigeration"], cost=84),
    dict(name="Felix Richter", city="Leipzig", skills=["basic_service", "valves"], cost=68),
    dict(name="Nina Krause", city="Hannover",
         skills=["basic_service", "electrical", "refrigeration"], cost=76),
]  # fmt: skip

TECHNICIAN_HOURS = _week(_WEEKDAYS, [["07:00", "16:00"]])

# Absences relative to the reference date: (technician, start offset days, length days, reason)
TECHNICIAN_ABSENCES = [
    ("Anna Keller", 7, 5, "Vacation"),
    ("Murat Yilmaz", 2, 2, "Training"),
    ("Lea Hoffmann", 14, 10, "Vacation"),
]

# Customer blackout windows: (customer, site city or None, start offset days, length, reason)
BLACKOUT_WINDOWS = [
    ("Brauerei Talblick GmbH", None, 10, 7, "Christmas production peak"),
    ("Sachsen Automotive Komponenten GmbH", "Leipzig", 3, 5, "Customer audit (IATF 16949)"),
    ("Rheinpharm Produktion GmbH", "Köln", 21, 14, "Validation batch, no interventions"),
    ("Donau Druckerei GmbH", None, 5, 3, "Large print order for key account"),
    ("Ruhr Glas & Keramik AG", None, 28, 7, "Furnace campaign start"),
]
