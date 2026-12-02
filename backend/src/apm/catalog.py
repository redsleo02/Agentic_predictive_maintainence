"""Lookups between failure modes, machine models and spare parts."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from apm.db.models import FailureMode, MachineModel, Part, PartCompatibility


def required_parts(
    session: Session, model: MachineModel, failure_mode: FailureMode
) -> list[tuple[Part, int]] | None:
    """Concrete parts (and quantities) to repair ``failure_mode`` on ``model``.

    Returns ``None`` if the failure mode does not apply to this model, i.e. some
    required part category has no compatible part (e.g. no oil separator on an
    oil-free compressor).
    """
    result: list[tuple[Part, int]] = []
    for fmp in failure_mode.parts:
        part = session.scalars(
            select(Part)
            .join(PartCompatibility, PartCompatibility.part_id == Part.id)
            .where(
                Part.category == fmp.part_category,
                PartCompatibility.machine_model_id == model.id,
            )
        ).first()
        if part is None:
            return None
        result.append((part, fmp.quantity))
    return result


def applicable_failure_modes(session: Session, model: MachineModel) -> list[FailureMode]:
    """Failure modes that can occur on ``model`` (all required parts exist for it)."""
    modes = session.scalars(select(FailureMode).order_by(FailureMode.id)).all()
    return [fm for fm in modes if required_parts(session, model, fm) is not None]
