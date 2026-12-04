"""How each failure mode develops and shows up in the sensor signals.

Assumptions (based on typical screw compressor behaviour, not on real AeroComp data):

- Every failure mode has a *degradation phase* between onset and functional failure.
  Degradation ``d`` goes from 0 to 1 along a power curve ``d = x ** exponent``
  (``x`` = share of the phase passed), so most change happens near the end, as in
  real wear processes. At ``d = 1`` the machine stops (or is shut down by its
  controller) and needs a corrective repair.
- Occurrence rates are given per 4,000 running hours (a typical service interval) and
  grow ~8 % per year of machine age. A 24/7 machine therefore sees ~4x as many
  failures per year as a one-shift machine.
- ``RATE_CALIBRATION`` scales all rates. It is set so that the demo fleet sees about one
  to one and a half breakdowns per machine and year without predictive maintenance, in line
  with the service cost assumptions of the business case (AeroComp_Business_Case.xlsx).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

EffectKind = Literal["add", "mul", "noise"]

RATE_CALIBRATION = 0.575


@dataclass(frozen=True)
class Effect:
    """Change of one signal at full degradation (d = 1).

    - ``add``: value + magnitude * d**exponent
    - ``mul``: value * (1 + magnitude * d**exponent)
    - ``noise``: noise std * (1 + magnitude * d**exponent)
    """

    signal: str
    magnitude: float
    kind: EffectKind = "add"
    exponent: float = 2.0


@dataclass(frozen=True)
class FailureProfile:
    code: str
    rate_per_4000h: float
    degradation_days: tuple[float, float]
    effects: tuple[Effect, ...] = field(default_factory=tuple)
    # Effects get stronger with high ambient temperature (e.g. cooler fouling in summer).
    ambient_sensitive: bool = False


PROFILES: dict[str, FailureProfile] = {
    p.code: p
    for p in [
        FailureProfile(
            "BEARING_WEAR", 0.08, (21, 56),
            (
                Effect("vibration_bearing_band_g", 0.9, exponent=1.5),
                Effect("vibration_rms_mm_s", 4.0, exponent=2.0),
                Effect("discharge_temp_c", 6.0, exponent=3.0),
            ),
        ),
        FailureProfile(
            "AIR_FILTER_CLOG", 0.6, (14, 42),
            (
                Effect("air_filter_dp_mbar", 55.0, exponent=1.5),
                Effect("load_ratio", 0.15, exponent=2.0),
                Effect("motor_current_a", -0.04, kind="mul", exponent=2.0),
            ),
        ),
        FailureProfile(
            "OIL_DEGRADATION", 0.35, (21, 42),
            (
                Effect("oil_temp_c", 14.0),
                Effect("discharge_temp_c", 11.0),
            ),
        ),
        FailureProfile(
            "OIL_SEPARATOR_CLOG", 0.3, (28, 56),
            (
                Effect("separator_dp_bar", 0.9),
                Effect("motor_current_a", 0.08, kind="mul"),
            ),
        ),
        FailureProfile(
            "INLET_VALVE_LEAK", 0.15, (7, 21),
            (
                Effect("load_ratio", 0.22, exponent=1.5),
                Effect("discharge_pressure_bar", -0.5),
                Effect("discharge_pressure_bar", 4.0, kind="noise", exponent=1.5),
            ),
        ),
        FailureProfile(
            "MOTOR_OVERHEAT", 0.08, (7, 28),
            (
                Effect("motor_winding_temp_c", 45.0),
                Effect("motor_current_a", 0.12, kind="mul", exponent=2.5),
            ),
        ),
        FailureProfile(
            "COOLER_FOULING", 0.25, (28, 70),
            (
                Effect("discharge_temp_c", 14.0, exponent=1.5),
                Effect("oil_temp_c", 14.0, exponent=1.5),
            ),
            ambient_sensitive=True,
        ),
        FailureProfile(
            "DRYER_FAILURE", 0.15, (5, 21),
            (Effect("dew_point_c", 16.0, exponent=1.5),),
        ),
    ]
}  # fmt: skip
