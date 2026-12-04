"""Connected Care price and the value it creates for a customer. All amounts in CHF.

The customer value is an estimate per machine and year from the closed-loop evaluation
(``apm evaluate-strategies``, docs/phase8-evaluation.md): without Connected Care a machine
breaks down about 1.4 times a year, with it about 0.3 times. Each breakdown stops the machine
for the contract response time plus the repair; it costs the customer lost production during
its operating hours (downtime cost per hour x criticality factor; a backup compressor softens
the loss). Planned visits are put into idle time where possible; the few that stop production
are counted against the saving.
"""

from __future__ import annotations

from apm.optimizer.model import CRITICALITY_FACTOR

CONNECTED_CARE_FEE = 4_000  # per machine and year: monitoring, predictive service, parts
# The alternative for the customer (business case, Customer view): a basic service contract,
# reactive service only (Assumptions B5). Connected Care costs this much more per machine.
BASIC_CONTRACT_FEE = 2_500
EXTRA_FEE_OVER_BASIC = CONNECTED_CARE_FEE - BASIC_CONTRACT_FEE
# Response time to a breakdown under Connected Care (one contract for every customer)
CONNECTED_CARE_RESPONSE_H = 24
# Business case (Assumptions B33): typical lost production per hour of compressor stop
TYPICAL_DOWNTIME_COST_PER_H = 2_000

# Closed-loop evaluation, per machine and year
BREAKDOWNS_PER_YEAR_WITHOUT = 1.43
BREAKDOWNS_PER_YEAR_WITH = 0.33
# Production hours a 24/7 machine loses to planned visits per year: most visits fit into low-load
# periods or run on the backup compressor (machines with idle time: proportionally less)
PLANNED_STOP_H_PER_YEAR_24_7 = 2.0
HOURS_PER_YEAR = 8_760


def downtime_per_breakdown_h(sla_response_h: float, repair_h: float, weekly_hours: float) -> float:
    """Operating hours lost by one breakdown: response time + repair, while scheduled to run."""
    return (sla_response_h + repair_h) * weekly_hours / 168


def machine_value(
    *,
    weekly_hours: float,
    sla_response_h: float,
    mean_repair_h: float,
    downtime_cost_per_h: float,
    criticality: int,
) -> dict:
    """Expected yearly downtime and lost production for one machine, without and with CC."""
    loss_per_h = downtime_cost_per_h * CRITICALITY_FACTOR[criticality]
    per_breakdown = downtime_per_breakdown_h(sla_response_h, mean_repair_h, weekly_hours)
    operating_h = weekly_hours * 52
    without_h = BREAKDOWNS_PER_YEAR_WITHOUT * per_breakdown
    with_h = BREAKDOWNS_PER_YEAR_WITH * per_breakdown
    planned_h = PLANNED_STOP_H_PER_YEAR_24_7 * weekly_hours / 168
    return {
        "operating_h": operating_h,
        "breakdowns_without": BREAKDOWNS_PER_YEAR_WITHOUT,
        "breakdowns_with": BREAKDOWNS_PER_YEAR_WITH,
        "downtime_h_without": without_h,
        "downtime_h_with": with_h + planned_h,
        "lost_production_without": without_h * loss_per_h,
        "lost_production_with": (with_h + planned_h) * loss_per_h,
    }
