"""Figures from the business case (AeroComp_Business_Case_v3.xlsx) that the prototype uses.

The demo fleet stands for year 3 of the plan, option "Connected Care + Air-as-a-Service".
Its 50 machines are a sample of the connected fleet with the same contract mix
(Connected Care vs Air-as-a-Service). All amounts in CHF.
"""

from __future__ import annotations

CURRENCY = "CHF"

# Prices (Assumptions sheet)
CONNECTED_CARE_FEE = 4_000  # per machine and year
AIR_AS_A_SERVICE_FEE = 11_000  # per machine and year, energy excluded
BASIC_CONTRACT_FEE = 2_500

# Year 3, option "Connected Care + AaaS" (sheet 'Connected Care + AaaS', column E)
YEAR = 3
YEAR_3 = {
    "installed_base": 8_000,
    "connected_care_machines": 1_855,
    "air_as_a_service_fleet": 270,
    "connected_machines": 2_125,
    "basic_contract_machines": 618,
    "uncontracted_machines": 5_256,
    "revenue_chf": 39_593_200,
    "connected_care_revenue_chf": 7_420_800,
    "air_as_a_service_revenue_chf": 2_970_000,
    "ebit_chf": 1_677_520,
    "ebit_margin": 0.0424,
    "recurring_revenue_share": 0.3015,
}
SOURCE = "AeroComp_Business_Case_v3.xlsx, sheet 'Connected Care + AaaS', year 3"

# Share of the connected fleet that is Air-as-a-Service: 270 / 2,125 = 12.7 % -> 6 of 50
AAAS_SHARE_OF_CONNECTED = YEAR_3["air_as_a_service_fleet"] / YEAR_3["connected_machines"]
