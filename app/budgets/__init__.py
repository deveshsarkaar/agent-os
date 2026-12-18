"""Tenant monthly budget limits (leads / runs / messages).

One row per tenant; a NULL limit means unlimited for that resource.
The table is created by ``create_all`` like every other model, so an
existing SQLite database gains it on boot without any data being touched.
"""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow


class TenantBudget(Base):
    __tablename__ = "tenant_budgets"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), unique=True, index=True)
    leads_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    runs_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    messages_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# Importing the package registers the before-run spend check (service.py).
from .service import BudgetExceededError, check_before_run, get_budget, set_limits, usage  # noqa: E402,F401
