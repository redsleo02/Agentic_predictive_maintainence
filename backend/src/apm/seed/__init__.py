"""Seed the database with reference data and a fictional demo fleet.

Seeding is deterministic for a given ``reference_date`` and ``rng_seed``, so tests
and demos always see the same fleet.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from apm import business_case as bc
from apm.db.models import (
    BlackoutWindow,
    ContractTier,
    Customer,
    FailureMode,
    FailureModePart,
    Machine,
    MachineModel,
    Part,
    ServiceContract,
    Site,
    Technician,
    TechnicianAbsence,
    UsageSchedule,
)
from apm.seed import fleet, reference

__all__ = ["SeedSummary", "seed_database", "weekly_operating_hours"]


@dataclass
class SeedSummary:
    customers: int
    sites: int
    machines: int
    technicians: int
    parts: int
    failure_modes: int
    blackout_windows: int


def weekly_operating_hours(weekly: dict[str, list[list[str]]]) -> float:
    def hours(t: str) -> float:
        h, m = t.split(":")
        return int(h) + int(m) / 60

    return sum(hours(end) - hours(start) for day in weekly.values() for start, end in day)


def _at(day: date, offset_days: int) -> datetime:
    return datetime.combine(day + timedelta(days=offset_days), time.min)


def seed_database(session: Session, reference_date: date, rng_seed: int = 42) -> SeedSummary:
    """Insert all seed data. Expects an empty database."""
    rng = random.Random(rng_seed)

    # --- reference data -------------------------------------------------------
    models = {m["code"]: MachineModel(**m) for m in reference.MACHINE_MODELS}
    session.add_all(models.values())

    for fm in reference.FAILURE_MODES:
        fm = dict(fm)
        parts = fm.pop("parts")
        mode = FailureMode(**fm)
        mode.parts = [FailureModePart(part_category=c, quantity=q) for c, q in parts]
        session.add(mode)

    parts: list[Part] = []
    for p in reference.parts_catalogue():
        p = dict(p)
        compatible = p.pop("models")
        safety = rng.randint(1, 4) * (4 if p["unit"] == "can" else 1)
        parts.append(Part(
            **p,
            safety_stock=safety,
            reorder_point=safety * 2,
            stock_qty=rng.randint(safety, safety * 4),
            compatible_models=[models[c] for c in compatible],
        ))  # fmt: skip
    session.add_all(parts)

    # --- customers, sites, machines ------------------------------------------
    n_sites = n_machines = 0
    customers: dict[str, Customer] = {}
    for idx, c in enumerate(fleet.CUSTOMERS, start=1):
        sla_h, _ = fleet.TIER_TERMS[c["tier"]]
        n_aaas = c.get("aaas", 0)
        customer = Customer(
            name=c["name"],
            industry=c["industry"],
            contract_tier=ContractTier(c["tier"]),
            # Business case prices: Connected Care per customer-owned machine, AaaS fee per unit
            annual_contract_value_chf=(c["machines"] - n_aaas) * bc.CONNECTED_CARE_FEE
            + n_aaas * bc.AIR_AS_A_SERVICE_FEE,
            sla_response_hours=sla_h,
            downtime_cost_chf_per_h=c["downtime_cost"],
        )
        customers[customer.name] = customer
        session.add(customer)

        sites = []
        for city in c["sites"]:
            postal, lat, lon = fleet.CITIES[city]
            sites.append(Site(customer=customer, name=f"{customer.name.split()[0]} {city}",
                              city=city, postal_code=postal, lat=lat, lon=lon))  # fmt: skip
        n_sites += len(sites)

        weekly = fleet.USAGE_PATTERNS[c["pattern"]]
        annual_h = weekly_operating_hours(weekly) * 52
        model_codes = list(c["models"])
        weights = list(c["models"].values())
        for m in range(c["machines"]):
            aaas = m >= c["machines"] - n_aaas
            # AaaS units were placed in business-case years 1-3, so they are young
            age_days = rng.randint(60, 3 * 365) if aaas else rng.randint(180, 8 * 365)
            n_machines += 1
            machine = Machine(
                serial=f"AC{idx:02d}{m + 1:03d}-{rng.randint(1000, 9999)}",
                site=sites[m % len(sites)],
                model=models[rng.choices(model_codes, weights)[0]],
                install_date=reference_date - timedelta(days=age_days),
                running_hours=round(age_days / 365 * annual_h * rng.uniform(0.6, 0.9)),
                # first machine per customer is always production-critical
                criticality=3 if m == 0 else rng.choice([1, 2, 2, 3]),
                service_contract=ServiceContract.AIR_AS_A_SERVICE
                if aaas
                else ServiceContract.CONNECTED_CARE,
            )
            machine.usage_schedule = UsageSchedule(pattern=c["pattern"], weekly_hours=weekly)
            session.add(machine)

    # --- technicians ------------------------------------------------------------
    technicians: dict[str, Technician] = {}
    for t in fleet.TECHNICIANS:
        _, lat, lon = fleet.CITIES[t["city"]]
        tech = Technician(name=t["name"], home_base_city=t["city"], lat=lat, lon=lon,
                          skills=t["skills"], weekly_hours=fleet.TECHNICIAN_HOURS,
                          hourly_cost_chf=t["cost"])  # fmt: skip
        technicians[tech.name] = tech
        session.add(tech)

    for name, offset, length, reason in fleet.TECHNICIAN_ABSENCES:
        session.add(TechnicianAbsence(
            technician=technicians[name],
            start=_at(reference_date, offset),
            end=_at(reference_date, offset + length),
            reason=reason,
        ))  # fmt: skip

    # --- blackout windows ---------------------------------------------------------
    for name, city, offset, length, reason in fleet.BLACKOUT_WINDOWS:
        customer = customers[name]
        site = next(s for s in customer.sites if s.city == city) if city else None
        session.add(BlackoutWindow(
            customer=customer,
            site=site,
            start=_at(reference_date, offset),
            end=_at(reference_date, offset + length),
            reason=reason,
        ))  # fmt: skip

    session.flush()
    return SeedSummary(
        customers=len(customers),
        sites=n_sites,
        machines=n_machines,
        technicians=len(technicians),
        parts=len(parts),
        failure_modes=len(reference.FAILURE_MODES),
        blackout_windows=len(fleet.BLACKOUT_WINDOWS),
    )
