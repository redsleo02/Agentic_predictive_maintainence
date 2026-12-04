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

# Every customer is on Connected Care (CHF 4,000 per machine and year, 24 h response time to a
# breakdown, see apm.connected_care). The mix follows the business case: customer-owned
# machines at industrial SMEs, mostly one- or two-shift operation, with a few 24/7 plants;
# lost production per hour of compressor stop around the business case's typical CHF 2,000
# (Assumptions B33), from CHF 800 (woodworking) to CHF 4,500 (pharma).
# name, industry, usage pattern, downtime cost CHF/h, sites, machines, model weights
CUSTOMERS: list[dict] = [
    dict(name="Brauerei Talblick GmbH", industry="Food & beverage",
         pattern="two_shift_sat", downtime_cost=2_000, sites=["Ulm"], machines=5,
         models={"AC-S45": 2, "AC-OF37": 3}),
    dict(name="Neckar Metallbau AG", industry="Metal fabrication",
         pattern="one_shift", downtime_cost=1_500, sites=["Heilbronn", "Stuttgart"], machines=6,
         models={"AC-S22": 2, "AC-S45": 3, "AC-S75V": 1}),
    dict(name="Rheinpharm Produktion GmbH", industry="Pharmaceuticals",
         pattern="continuous", downtime_cost=4_500, sites=["Mannheim", "Karlsruhe"], machines=7,
         models={"AC-OF37": 5, "AC-S45": 1}),
    dict(name="Alpenblick Molkerei eG", industry="Dairy",
         pattern="continuous", downtime_cost=2_500, sites=["Kempten (Allgäu)"], machines=4,
         models={"AC-OF37": 2, "AC-S22": 1}),
    dict(name="Kunststofftechnik Enz GmbH", industry="Plastics",
         pattern="two_shift", downtime_cost=1_800, sites=["Pforzheim"], machines=4,
         models={"AC-S22": 2, "AC-S45": 2}),
    dict(name="Schwaben Automotive Komponenten GmbH", industry="Automotive supplier",
         pattern="three_shift", downtime_cost=3_500,
         sites=["Stuttgart", "Reutlingen"], machines=8,
         models={"AC-S45": 3, "AC-S75V": 3, "AC-S22": 1}),
    dict(name="Schwarzwald Holzwerke KG", industry="Woodworking",
         pattern="one_shift", downtime_cost=800, sites=["Freiburg im Breisgau"], machines=3,
         models={"AC-S11": 2, "AC-S22": 1}),
    dict(name="Donau Druckerei GmbH", industry="Printing",
         pattern="two_shift_sat", downtime_cost=1_200, sites=["Ulm", "Augsburg"], machines=4,
         models={"AC-S11": 1, "AC-S22": 2}),
    dict(name="Bodensee Glas & Keramik AG", industry="Glass & ceramics",
         pattern="continuous", downtime_cost=3_500, sites=["Friedrichshafen"], machines=5,
         models={"AC-S75V": 2, "AC-S45": 2}),
    dict(name="Hohenlohe Textil GmbH", industry="Textiles",
         pattern="one_shift", downtime_cost=1_000, sites=["Schwäbisch Hall", "Aalen"],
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

# Demo week: developing faults at the simulated "now", added on top of the random ones by
# `apm simulate` (switch off with --no-demo-week). They give the dispatcher a realistic busy
# week in which the plan matters: a Code Red (critical 24/7 machine that broke down on Sunday),
# one-shift plants with free afternoons, 24/5 and two-shift plants that are idle on Saturday,
# 24/7 plants without idle time, refrigeration work for two technicians only, and a technician
# on training mid-week.
# (machine id, failure mode, days from "now" to the failure, symptom severity)
DEMO_WEEK_FAULTS: list[tuple[int, str, float, float]] = [
    (12, "BEARING_WEAR", -0.3, 1.3),        # Rheinpharm Mannheim, 24/7, critical: down, Code Red
    (27, "OIL_DEGRADATION", 9, 1.3),        # Schwaben Automotive Stuttgart, 24/5: Saturday
    (32, "COOLER_FOULING", 9, 1.5),         # Schwaben Automotive Reutlingen, 24/5: Saturday
    (23, "OIL_SEPARATOR_CLOG", 10, 1.3),    # Kunststofftechnik Enz, two shifts: Saturday
    (6, "OIL_SEPARATOR_CLOG", 12, 1.2),     # Neckar Metallbau Heilbronn, one shift: afternoon
    (35, "AIR_FILTER_CLOG", 9, 1.2),        # Schwarzwald Holzwerke, one shift: afternoon
    (48, "COOLER_FOULING", 13, 1.2),        # Hohenlohe Textil Aalen, one shift: afternoon
    (43, "DRYER_FAILURE", 6, 1.2),          # Bodensee Glas, 24/7: refrigeration
    (20, "DRYER_FAILURE", 8, 1.3),          # Alpenblick Molkerei, 24/7: refrigeration
]  # fmt: skip
