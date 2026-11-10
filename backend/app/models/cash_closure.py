"""Un cierre por fecha y organización; importes JSON como strings decimales."""
from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import Date, DateTime, ForeignKeyConstraint, Integer, JSON, Numeric, String, UniqueConstraint, text, func
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class CashClosure(Base):
    __tablename__ = "cash_closures"
    __table_args__ = (UniqueConstraint("organization_id", "date", name="uq_closures_org_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), index=True)
    date: Mapped[date] = mapped_column(Date)
    amounts: Mapped[dict] = mapped_column(JSON)
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    sales_total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(12), default="draft")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Sube con guardar, confirmar y reabrir; 0 en la API significa "todavía no existe".
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"), nullable=False)


class CashClosureEvent(Base):
    """Fotografía independiente; las operaciones habituales sólo agregan eventos."""
    __tablename__ = "cash_closure_events"
    __table_args__ = (UniqueConstraint("organization_id", "date", "revision", name="uq_closure_event_revision"),
        ForeignKeyConstraint(["organization_id", "date"], ["cash_closures.organization_id", "cash_closures.date"], name="fk_closure_events_org_date"))
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64))
    date: Mapped[date] = mapped_column(Date)
    revision: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))
    actor_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    snapshot: Mapped[dict] = mapped_column(JSON)
