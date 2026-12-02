"""Reference data: compressor models, sensor signals, failure modes, parts catalogue.

All values are realistic placeholders for prototyping. Replace them with AeroComp's
real model range, failure catalogue and bill of materials once available.
"""

from __future__ import annotations

from apm.db.models import CompressorType, Skill

# Sensor signals reported by every compressor. Used by simulator and analysis.
SIGNALS: dict[str, str] = {
    "discharge_pressure_bar": "Network / discharge pressure",
    "discharge_temp_c": "Airend discharge temperature",
    "oil_temp_c": "Oil / lubricant temperature",
    "ambient_temp_c": "Ambient (inlet) temperature",
    "motor_current_a": "Main motor current",
    "motor_winding_temp_c": "Motor winding temperature",
    "vibration_rms_mm_s": "Airend vibration velocity (RMS)",
    "vibration_bearing_band_g": "Vibration energy in bearing fault frequency band",
    "air_filter_dp_mbar": "Pressure drop across air intake filter",
    "separator_dp_bar": "Pressure drop across oil separator",
    "dew_point_c": "Pressure dew point after dryer",
    "load_ratio": "Share of time in load (0..1) over the sample window",
    "running_hours": "Cumulative running hours",
}

_OIS = CompressorType.OIL_INJECTED_SCREW
_OFS = CompressorType.OIL_FREE_SCREW

MACHINE_MODELS: list[dict] = [
    dict(code="AC-S11", name="AeroComp S 11", compressor_type=_OIS,
         power_kw=11, max_pressure_bar=13, free_air_delivery_m3_min=1.8,
         variable_speed=False, has_integrated_dryer=True, service_interval_h=4000),
    dict(code="AC-S22", name="AeroComp S 22", compressor_type=_OIS,
         power_kw=22, max_pressure_bar=13, free_air_delivery_m3_min=3.6,
         variable_speed=False, has_integrated_dryer=True, service_interval_h=4000),
    dict(code="AC-S45", name="AeroComp S 45", compressor_type=_OIS,
         power_kw=45, max_pressure_bar=13, free_air_delivery_m3_min=7.5,
         variable_speed=False, has_integrated_dryer=True, service_interval_h=4000),
    dict(code="AC-S75V", name="AeroComp S 75 VSD", compressor_type=_OIS,
         power_kw=75, max_pressure_bar=13, free_air_delivery_m3_min=12.9,
         variable_speed=True, has_integrated_dryer=False, service_interval_h=4000),
    dict(code="AC-OF37", name="AeroComp OF 37 (oil-free)", compressor_type=_OFS,
         power_kw=37, max_pressure_bar=10, free_air_delivery_m3_min=5.8,
         variable_speed=False, has_integrated_dryer=False, service_interval_h=8000),
]  # fmt: skip

FAILURE_MODES: list[dict] = [
    dict(code="BEARING_WEAR", name="Airend bearing wear", component="Airend",
         description="Rolling element bearing degradation in the screw airend. Rising "
                     "vibration in the bearing fault band, later higher temperature. "
                     "If ignored, can lead to airend seizure.",
         required_skill=Skill.AIREND, repair_duration_h=8, severity=3,
         affected_signals=["vibration_rms_mm_s", "vibration_bearing_band_g", "discharge_temp_c"],
         parts=[("airend_bearing_kit", 1), ("lubricant", 2)]),
    dict(code="AIR_FILTER_CLOG", name="Air intake filter clogged", component="Intake",
         description="Dust load on the intake filter increases pressure drop; delivery drops "
                     "and the compressor runs longer in load for the same demand.",
         required_skill=Skill.BASIC_SERVICE, repair_duration_h=1, severity=1,
         affected_signals=["air_filter_dp_mbar", "load_ratio", "motor_current_a"],
         parts=[("air_filter", 1)]),
    dict(code="OIL_DEGRADATION", name="Lubricant degradation", component="Lubrication",
         description="Oxidised / contaminated oil loses cooling and lubrication capacity; "
                     "oil and discharge temperatures rise.",
         required_skill=Skill.BASIC_SERVICE, repair_duration_h=2, severity=2,
         affected_signals=["oil_temp_c", "discharge_temp_c"],
         parts=[("oil_filter", 1), ("lubricant", 4)]),
    dict(code="OIL_SEPARATOR_CLOG", name="Oil separator clogged", component="Separator",
         description="Saturated separator element raises pressure drop and energy use; "
                     "oil carry-over into the air network increases.",
         required_skill=Skill.BASIC_SERVICE, repair_duration_h=2, severity=2,
         affected_signals=["separator_dp_bar", "motor_current_a"],
         parts=[("oil_separator", 1)]),
    dict(code="INLET_VALVE_LEAK", name="Inlet valve malfunction", component="Inlet valve",
         description="Worn inlet valve seal or sticking piston; unstable pressure and "
                     "abnormal load/unload behaviour.",
         required_skill=Skill.VALVES, repair_duration_h=3, severity=2,
         affected_signals=["load_ratio", "discharge_pressure_bar"],
         parts=[("inlet_valve_kit", 1)]),
    dict(code="MOTOR_OVERHEAT", name="Motor overheating / motor bearing", component="Drive motor",
         description="Motor bearing wear or cooling problems; rising winding temperature and "
                     "current. Leads to motor protection trip.",
         required_skill=Skill.ELECTRICAL, repair_duration_h=4, severity=3,
         affected_signals=["motor_winding_temp_c", "motor_current_a"],
         parts=[("motor_bearing_kit", 1)]),
    dict(code="COOLER_FOULING", name="Cooler fouling", component="Cooler",
         description="Dirt on the air/oil cooler reduces heat transfer; temperatures rise, "
                     "especially at high ambient temperature.",
         required_skill=Skill.BASIC_SERVICE, repair_duration_h=3, severity=2,
         affected_signals=["discharge_temp_c", "oil_temp_c"],
         parts=[("cooler_cleaning_kit", 1)]),
    dict(code="DRYER_FAILURE", name="Refrigerated dryer fault", component="Integrated dryer",
         description="Refrigerant loss or blocked condensate drain; pressure dew point rises "
                     "and wet air reaches the customer's network.",
         required_skill=Skill.REFRIGERATION, repair_duration_h=4, severity=2,
         affected_signals=["dew_point_c"],
         parts=[("dryer_service_kit", 1)]),
]  # fmt: skip

OIL_INJECTED = ["AC-S11", "AC-S22", "AC-S45", "AC-S75V"]
ALL_MODELS = OIL_INJECTED + ["AC-OF37"]
WITH_DRYER = [m["code"] for m in MACHINE_MODELS if m["has_integrated_dryer"]]

# Parts that exist once per model:
# (category, name, base cost EUR, lead time days, supplier, models)
_PER_MODEL_PARTS: list[tuple[str, str, float, int, str, list[str]]] = [
    ("air_filter", "Air filter element", 45, 3, "FiltraTec", ALL_MODELS),
    ("oil_filter", "Oil filter", 38, 3, "FiltraTec", ALL_MODELS),
    ("oil_separator", "Oil separator element", 160, 5, "FiltraTec", OIL_INJECTED),
    ("airend_bearing_kit", "Airend bearing kit", 1450, 21, "AeroComp Werk", ALL_MODELS),
    ("inlet_valve_kit", "Inlet valve service kit", 290, 10, "AeroComp Werk", ALL_MODELS),
    ("motor_bearing_kit", "Motor bearing kit", 520, 14, "DriveParts", ALL_MODELS),
]

# Parts shared between models: (sku, category, name, unit, cost, lead time, supplier, models)
_SHARED_PARTS: list[tuple[str, str, str, str, float, int, str, list[str]]] = [
    ("LUB-OI-5L", "lubricant", "Compressor oil, synthetic, 5 L", "can", 85, 3,
     "LubriChem", OIL_INJECTED),
    ("LUB-OF-5L", "lubricant", "Gear oil for oil-free airend, 5 L", "can", 110, 5,
     "LubriChem", ["AC-OF37"]),
    ("CLN-COOLER", "cooler_cleaning_kit", "Cooler cleaning kit", "pcs", 65, 4,
     "CleanServ", ALL_MODELS),
    ("DRY-SVC", "dryer_service_kit", "Refrigerated dryer service kit", "pcs", 340, 7,
     "CoolTech", WITH_DRYER),
]  # fmt: skip

_SIZE_FACTOR = {"AC-S11": 0.6, "AC-S22": 0.8, "AC-S45": 1.0, "AC-S75V": 1.4, "AC-OF37": 1.6}


def parts_catalogue() -> list[dict]:
    """All parts with their compatible model codes (stock levels are added in seeding)."""
    parts: list[dict] = []
    for category, name, cost, lead, supplier, models in _PER_MODEL_PARTS:
        for model in models:
            parts.append(dict(
                sku=f"{category.upper().replace('_', '-')}-{model}",
                name=f"{name} {model}",
                category=category,
                unit="pcs",
                unit_cost_eur=round(cost * _SIZE_FACTOR[model], 2),
                lead_time_days=lead,
                supplier=supplier,
                models=[model],
            ))  # fmt: skip
    for sku, category, name, unit, cost, lead, supplier, models in _SHARED_PARTS:
        parts.append(dict(sku=sku, name=name, category=category, unit=unit,
                          unit_cost_eur=cost, lead_time_days=lead, supplier=supplier,
                          models=list(models)))  # fmt: skip
    return parts
