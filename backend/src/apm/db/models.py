"""Core data model (see docs/product-spec.md §6).

Three groups:
- Master data: customers, sites, machines, machine models, technicians, parts.
- Reference data: failure modes and which part categories they consume.
- Operational data: sensor readings, health assessments, jobs, orders, notifications.

Parts are linked to failure modes by *category* (e.g. ``air_filter``). The concrete
SKU for a job is the part in that category that fits the machine's model. So one
failure mode works across all compressor models.
"""

from __future__ import annotations

import enum
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


# --------------------------------------------------------------------------- enums


class ContractTier(enum.StrEnum):
    BASIC = "basic"
    STANDARD = "standard"
    PREMIUM = "premium"


class CompressorType(enum.StrEnum):
    OIL_INJECTED_SCREW = "oil_injected_screw"
    OIL_FREE_SCREW = "oil_free_screw"


class MachineStatus(enum.StrEnum):
    RUNNING = "running"
    IDLE = "idle"
    DOWN = "down"
    IN_MAINTENANCE = "in_maintenance"


class Skill(enum.StrEnum):
    BASIC_SERVICE = "basic_service"  # filters, oil, separator, cooler cleaning
    AIREND = "airend"  # airend / bearing overhaul
    VALVES = "valves"  # inlet & minimum-pressure valves
    ELECTRICAL = "electrical"  # motor, drives, VSD
    REFRIGERATION = "refrigeration"  # refrigerated dryers


class JobType(enum.StrEnum):
    PREDICTIVE = "predictive"  # created from a health prediction
    PREVENTIVE = "preventive"  # regular service interval
    CORRECTIVE = "corrective"  # machine already failed
    EMERGENCY = "emergency"  # Code Red


class JobStatus(enum.StrEnum):
    PROPOSED = "proposed"  # created by an agent, not yet planned
    SCHEDULED = "scheduled"  # slot + technician assigned, waiting for customer
    CONFIRMED = "confirmed"  # customer accepted
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"


class OrderStatus(enum.StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    ORDERED = "ordered"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class NotificationStatus(enum.StrEnum):
    PENDING = "pending"
    SENT = "sent"
    ACCEPTED = "accepted"
    RESCHEDULE_REQUESTED = "reschedule_requested"
    EXPIRED = "expired"


def _enum(e: type[enum.Enum]) -> Enum:
    return Enum(e, values_callable=lambda x: [m.value for m in x], native_enum=False)


# --------------------------------------------------------------------------- master data


class Customer(Base):
    __tablename__ = "customer"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    industry: Mapped[str] = mapped_column(String(100))
    contract_tier: Mapped[ContractTier] = mapped_column(_enum(ContractTier))
    annual_contract_value_chf: Mapped[float] = mapped_column(Float)
    sla_response_hours: Mapped[int] = mapped_column(Integer)
    downtime_cost_chf_per_h: Mapped[float] = mapped_column(Float)

    sites: Mapped[list[Site]] = relationship(back_populates="customer")
    blackout_windows: Mapped[list[BlackoutWindow]] = relationship(back_populates="customer")


class Site(Base):
    __tablename__ = "site"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customer.id"))
    name: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(100))
    postal_code: Mapped[str] = mapped_column(String(10))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)

    customer: Mapped[Customer] = relationship(back_populates="sites")
    machines: Mapped[list[Machine]] = relationship(back_populates="site")


class MachineModel(Base):
    __tablename__ = "machine_model"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    compressor_type: Mapped[CompressorType] = mapped_column(_enum(CompressorType))
    power_kw: Mapped[float] = mapped_column(Float)
    max_pressure_bar: Mapped[float] = mapped_column(Float)
    free_air_delivery_m3_min: Mapped[float] = mapped_column(Float)
    variable_speed: Mapped[bool] = mapped_column(Boolean, default=False)
    has_integrated_dryer: Mapped[bool] = mapped_column(Boolean, default=False)
    service_interval_h: Mapped[int] = mapped_column(Integer)

    machines: Mapped[list[Machine]] = relationship(back_populates="model")
    compatible_parts: Mapped[list[Part]] = relationship(
        secondary="part_compatibility", back_populates="compatible_models"
    )


class Machine(Base):
    __tablename__ = "machine"

    id: Mapped[int] = mapped_column(primary_key=True)
    serial: Mapped[str] = mapped_column(String(50), unique=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("site.id"))
    model_id: Mapped[int] = mapped_column(ForeignKey("machine_model.id"))
    install_date: Mapped[date] = mapped_column(Date)
    running_hours: Mapped[float] = mapped_column(Float)
    # 1 = backup machine, 2 = normal, 3 = production stops without it
    criticality: Mapped[int] = mapped_column(Integer)
    status: Mapped[MachineStatus] = mapped_column(
        _enum(MachineStatus), default=MachineStatus.RUNNING
    )

    @property
    def annual_fee_chf(self) -> float:
        from apm.connected_care import CONNECTED_CARE_FEE

        return CONNECTED_CARE_FEE

    site: Mapped[Site] = relationship(back_populates="machines")
    model: Mapped[MachineModel] = relationship(back_populates="machines")
    usage_schedule: Mapped[UsageSchedule | None] = relationship(back_populates="machine")


class UsageSchedule(Base):
    """Standard operating hours, entered by the customer.

    ``weekly_hours`` maps weekday (``"mon"`` .. ``"sun"``) to a list of
    ``["HH:MM", "HH:MM"]`` intervals when the machine normally runs.
    ``"24:00"`` means end of day.
    """

    __tablename__ = "usage_schedule"

    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machine.id"), unique=True)
    pattern: Mapped[str] = mapped_column(String(50))  # e.g. "two_shift"
    weekly_hours: Mapped[dict] = mapped_column(JSON)
    timezone: Mapped[str] = mapped_column(String(50), default="Europe/Berlin")

    machine: Mapped[Machine] = relationship(back_populates="usage_schedule")


class BlackoutWindow(Base):
    """Time window in which the customer does not want any maintenance.

    Scope: whole customer (site_id and machine_id null), one site, or one machine.
    """

    __tablename__ = "blackout_window"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customer.id"))
    site_id: Mapped[int | None] = mapped_column(ForeignKey("site.id"))
    machine_id: Mapped[int | None] = mapped_column(ForeignKey("machine.id"))
    start: Mapped[datetime] = mapped_column(DateTime)
    end: Mapped[datetime] = mapped_column(DateTime)
    reason: Mapped[str] = mapped_column(String(200))
    # The customer explicitly declined these days (reschedule): binding even for Code Red.
    strict: Mapped[bool] = mapped_column(Boolean, default=False)

    customer: Mapped[Customer] = relationship(back_populates="blackout_windows")
    site: Mapped[Site | None] = relationship()
    machine: Mapped[Machine | None] = relationship()


class Technician(Base):
    __tablename__ = "technician"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    home_base_city: Mapped[str] = mapped_column(String(100))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    skills: Mapped[list[str]] = mapped_column(JSON)  # values of Skill
    weekly_hours: Mapped[dict] = mapped_column(JSON)  # same format as UsageSchedule
    hourly_cost_chf: Mapped[float] = mapped_column(Float)

    absences: Mapped[list[TechnicianAbsence]] = relationship(back_populates="technician")


class TechnicianAbsence(Base):
    __tablename__ = "technician_absence"

    id: Mapped[int] = mapped_column(primary_key=True)
    technician_id: Mapped[int] = mapped_column(ForeignKey("technician.id"))
    start: Mapped[datetime] = mapped_column(DateTime)
    end: Mapped[datetime] = mapped_column(DateTime)
    reason: Mapped[str] = mapped_column(String(100))

    technician: Mapped[Technician] = relationship(back_populates="absences")


class PartCompatibility(Base):
    __tablename__ = "part_compatibility"

    part_id: Mapped[int] = mapped_column(ForeignKey("part.id"), primary_key=True)
    machine_model_id: Mapped[int] = mapped_column(ForeignKey("machine_model.id"), primary_key=True)


class Part(Base):
    __tablename__ = "part"

    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(50), index=True)
    unit: Mapped[str] = mapped_column(String(10), default="pcs")
    unit_cost_chf: Mapped[float] = mapped_column(Float)
    stock_qty: Mapped[int] = mapped_column(Integer)
    safety_stock: Mapped[int] = mapped_column(Integer)
    reorder_point: Mapped[int] = mapped_column(Integer)
    lead_time_days: Mapped[int] = mapped_column(Integer)
    supplier: Mapped[str] = mapped_column(String(100))

    compatible_models: Mapped[list[MachineModel]] = relationship(
        secondary="part_compatibility", back_populates="compatible_parts"
    )


# --------------------------------------------------------------------------- reference data


class FailureMode(Base):
    __tablename__ = "failure_mode"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    component: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text)
    required_skill: Mapped[Skill] = mapped_column(_enum(Skill))
    repair_duration_h: Mapped[float] = mapped_column(Float)
    # 1 = efficiency loss, 2 = degraded operation, 3 = machine stops
    severity: Mapped[int] = mapped_column(Integer)
    # Sensor signals that show this failure mode (used by simulator and analysis).
    affected_signals: Mapped[list[str]] = mapped_column(JSON)

    parts: Mapped[list[FailureModePart]] = relationship(back_populates="failure_mode")


class FailureModePart(Base):
    __tablename__ = "failure_mode_part"

    failure_mode_id: Mapped[int] = mapped_column(ForeignKey("failure_mode.id"), primary_key=True)
    part_category: Mapped[str] = mapped_column(String(50), primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer, default=1)

    failure_mode: Mapped[FailureMode] = relationship(back_populates="parts")


# --------------------------------------------------------------------------- operational data


class SensorReading(Base):
    """Long format: one row per machine, timestamp and signal.

    In production this table becomes a TimescaleDB hypertable.
    """

    __tablename__ = "sensor_reading"
    __table_args__ = (Index("ix_sensor_reading_machine_ts", "machine_id", "ts"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machine.id"))
    ts: Mapped[datetime] = mapped_column(DateTime)
    signal: Mapped[str] = mapped_column(String(50))
    value: Mapped[float] = mapped_column(Float)


class HealthAssessment(Base):
    __tablename__ = "health_assessment"
    __table_args__ = (Index("ix_health_assessment_machine_ts", "machine_id", "ts"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machine.id"))
    ts: Mapped[datetime] = mapped_column(DateTime)
    health_score: Mapped[float] = mapped_column(Float)  # 0 (failed) .. 100 (as new)
    failure_mode_id: Mapped[int | None] = mapped_column(ForeignKey("failure_mode.id"))
    p_failure_7d: Mapped[float] = mapped_column(Float)
    p_failure_30d: Mapped[float] = mapped_column(Float)
    rul_days: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    explanation: Mapped[str | None] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(String(50))


class MaintenanceJob(Base):
    __tablename__ = "maintenance_job"

    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machine.id"))
    failure_mode_id: Mapped[int | None] = mapped_column(ForeignKey("failure_mode.id"))
    health_assessment_id: Mapped[int | None] = mapped_column(ForeignKey("health_assessment.id"))
    job_type: Mapped[JobType] = mapped_column(_enum(JobType))
    status: Mapped[JobStatus] = mapped_column(_enum(JobStatus), default=JobStatus.PROPOSED)
    priority_score: Mapped[float] = mapped_column(Float, default=0.0)
    is_code_red: Mapped[bool] = mapped_column(Boolean, default=False)
    required_skill: Mapped[Skill] = mapped_column(_enum(Skill))
    estimated_duration_h: Mapped[float] = mapped_column(Float)
    due_by: Mapped[datetime | None] = mapped_column(DateTime)
    scheduled_start: Mapped[datetime | None] = mapped_column(DateTime)
    scheduled_end: Mapped[datetime | None] = mapped_column(DateTime)
    technician_id: Mapped[int | None] = mapped_column(ForeignKey("technician.id"))
    priority_reason: Mapped[str | None] = mapped_column(Text)
    # Set when a Code Red job is planned inside a customer blackout window.
    needs_customer_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Priority factor set by the planning agent (1.0 = formula unchanged) and its reason.
    agent_factor: Mapped[float] = mapped_column(Float, default=1.0)
    agent_reason: Mapped[str | None] = mapped_column(Text)


class JobPart(Base):
    """Spare parts reserved for a maintenance job."""

    __tablename__ = "job_part"

    job_id: Mapped[int] = mapped_column(ForeignKey("maintenance_job.id"), primary_key=True)
    part_id: Mapped[int] = mapped_column(ForeignKey("part.id"), primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer)
    available: Mapped[bool] = mapped_column(Boolean, default=True)


class PurchaseOrder(Base):
    __tablename__ = "purchase_order"

    id: Mapped[int] = mapped_column(primary_key=True)
    part_id: Mapped[int] = mapped_column(ForeignKey("part.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    status: Mapped[OrderStatus] = mapped_column(_enum(OrderStatus), default=OrderStatus.PROPOSED)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expected_delivery: Mapped[date | None] = mapped_column(Date)
    sap_reference: Mapped[str | None] = mapped_column(String(50))
    # "planner" (automatic parts planning), "agent" or "user"
    created_by: Mapped[str] = mapped_column(String(20), default="user")
    auto_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    delivered_at: Mapped[date | None] = mapped_column(Date)


class Notification(Base):
    __tablename__ = "notification"
    __table_args__ = (UniqueConstraint("job_id", "sent_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customer.id"))
    # Null once the job was replaced by a re-plan; the payload keeps what was proposed.
    job_id: Mapped[int | None] = mapped_column(ForeignKey("maintenance_job.id"))
    channel: Mapped[str] = mapped_column(String(20))  # email | web_push | sms
    status: Mapped[NotificationStatus] = mapped_column(
        _enum(NotificationStatus), default=NotificationStatus.PENDING
    )
    payload: Mapped[dict] = mapped_column(JSON)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime)
    requested_start: Mapped[datetime | None] = mapped_column(DateTime)


# --------------------------------------------------------------------------- simulation


class SimulationRun(Base):
    """One run of the synthetic fleet simulator.

    ``reference_date`` is the simulated "now": telemetry covers [start, reference_date),
    while ground-truth events are also drawn for a look-ahead period after it, so some
    machines are degrading at "now" and fail later.
    """

    __tablename__ = "simulation_run"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    start: Mapped[datetime] = mapped_column(DateTime)
    reference_date: Mapped[datetime] = mapped_column(DateTime)
    lookahead_end: Mapped[datetime] = mapped_column(DateTime)
    freq_minutes: Mapped[int] = mapped_column(Integer)
    seed: Mapped[int] = mapped_column(Integer)
    telemetry_path: Mapped[str] = mapped_column(String(500))

    failures: Mapped[list[SimulatedFailure]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class SimulatedFailure(Base):
    """Ground truth: when a failure mode started degrading and when it fails.

    Analysis and planning modules must NOT read this table; it is for evaluation only.
    """

    __tablename__ = "simulated_failure"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("simulation_run.id"))
    machine_id: Mapped[int] = mapped_column(ForeignKey("machine.id"))
    failure_mode_id: Mapped[int] = mapped_column(ForeignKey("failure_mode.id"))
    onset: Mapped[datetime] = mapped_column(DateTime)
    failure: Mapped[datetime] = mapped_column(DateTime)
    restored: Mapped[datetime] = mapped_column(DateTime)

    run: Mapped[SimulationRun] = relationship(back_populates="failures")
    failure_mode: Mapped[FailureMode] = relationship()


# --------------------------------------------------------------------------- agents


class AgentRun(Base):
    """One run of the maintenance coordination agent (for traceability)."""

    __tablename__ = "agent_run"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(30))  # weekly_plan | event | ask | ...
    # coordinator | diagnosis | parts | customer_comms | customer_chat
    role: Mapped[str] = mapped_column(String(30), default="coordinator")
    # What started the run: manual | customer_reschedule | parts_delivery | assessment | ...
    trigger: Mapped[str] = mapped_column(String(30), default="manual")
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("agent_run.id"))
    task: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(String(50))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    stop_reason: Mapped[str | None] = mapped_column(String(30))
    turns: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    final_text: Mapped[str | None] = mapped_column(Text)

    actions: Mapped[list[AgentAction]] = relationship(
        back_populates="run", order_by="AgentAction.seq", cascade="all, delete-orphan"
    )


class AgentAction(Base):
    """A tool call made by the agent: what it did, with which input, and the result."""

    __tablename__ = "agent_action"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_run.id"))
    seq: Mapped[int] = mapped_column(Integer)
    tool: Mapped[str] = mapped_column(String(50))
    input: Mapped[dict] = mapped_column(JSON)
    output: Mapped[str] = mapped_column(Text)
    is_error: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime)

    run: Mapped[AgentRun] = relationship(back_populates="actions")


class AgentDiagnosis(Base):
    """Diagnosis written by the diagnosis agent from the sensor history of one machine."""

    __tablename__ = "agent_diagnosis"

    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machine.id"), index=True)
    assessment_id: Mapped[int | None] = mapped_column(ForeignKey("health_assessment.id"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_run.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    failure_mode: Mapped[str] = mapped_column(String(50))  # code, NONE or UNCLEAR
    agrees_with_model: Mapped[bool] = mapped_column(Boolean)
    confidence: Mapped[str] = mapped_column(String(10))  # low | medium | high
    summary: Mapped[str] = mapped_column(Text)  # for the technician / dispatcher
    evidence: Mapped[list[str]] = mapped_column(JSON)
    recommended_action: Mapped[str] = mapped_column(Text)
    customer_summary: Mapped[str] = mapped_column(Text)  # plain wording for the customer


class PriorityAdjustment(Base):
    """Bounded change of a machine's job priority by the planning agent, with its reason."""

    __tablename__ = "priority_adjustment"

    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machine.id"), index=True)
    factor: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(Text)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_run.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class DispatcherRequest(Base):
    """A request for the dispatcher, e.g. forwarded by the customer chat agent."""

    __tablename__ = "dispatcher_request"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(30))  # customer_chat
    customer_id: Mapped[int] = mapped_column(ForeignKey("customer.id"))
    machine_id: Mapped[int | None] = mapped_column(ForeignKey("machine.id"))
    text: Mapped[str] = mapped_column(Text)
    preferred_dates: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | handed_to_agent | done
    run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_run.id"))


class PlanRun(Base):
    """KPIs of a stored weekly plan (optimizer) and of naive dispatching for comparison."""

    __tablename__ = "plan_run"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    plan_start: Mapped[datetime] = mapped_column(DateTime)
    jobs: Mapped[int] = mapped_column(Integer)
    kpis: Mapped[dict] = mapped_column(JSON)  # {"optimized": {...}, "naive": {...}}


class ErpSync(Base):
    """Log of synchronisations with the ERP system (SAP)."""

    __tablename__ = "erp_sync"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    system: Mapped[str] = mapped_column(String(30))
    summary: Mapped[dict] = mapped_column(JSON)
