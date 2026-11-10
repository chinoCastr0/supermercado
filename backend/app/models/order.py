"""Pedidos a proveedores separados por organización."""
from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKeyConstraint, Index, Integer, JSON, Numeric, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base


class OrderCreation(Base):
    """Clave durable, independiente del pedido mutable y de su eliminación."""
    __tablename__ = "order_creations"
    organization_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    # Sin FK: conservar la clave incluso al eliminar el pedido.
    order_id: Mapped[int] = mapped_column(Integer)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_orders_org_id"),
        Index("ix_orders_org_expected", "organization_id", "expected_date"),
        Index("ix_orders_org_order_date", "organization_id", "order_date"),
        Index("ix_orders_org_pending_expected", "organization_id", "expected_date",
              postgresql_where=text("delivered IS FALSE AND cancelled_at IS NULL")),
        Index("ix_orders_org_cancelled", "organization_id", "cancelled_at", "id",
              postgresql_where=text("cancelled_at IS NOT NULL")),
        # ROUND is a no-op for PostgreSQL NUMERIC(12,2), and avoids SQLite's
        # binary-storage artifacts in the local test database.
        CheckConstraint("total > 0 AND cash_amount >= 0 AND mp_amount >= 0 AND round(cash_amount + mp_amount, 2) = total", name="ck_orders_amounts"),
        CheckConstraint("payment_status IN ('paid', 'debt') AND payment_method IN ('cash', 'mp', 'mixed') AND billing IN ('white', 'black')", name="ck_orders_states"),
        CheckConstraint("expected_date >= order_date AND original_expected_date >= order_date AND reschedule_count >= 0", name="ck_orders_dates"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64))
    supplier: Mapped[str] = mapped_column(String(255))
    supplier_key: Mapped[str] = mapped_column(String(512))
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    order_date: Mapped[date] = mapped_column(Date)
    original_expected_date: Mapped[date] = mapped_column(Date)
    expected_date: Mapped[date] = mapped_column(Date)
    delivered: Mapped[bool] = mapped_column(Boolean, default=False)
    arrived_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    payment_status: Mapped[str] = mapped_column(String(8), default="debt")
    payment_method: Mapped[str] = mapped_column(String(8), default="cash")
    cash_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    mp_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    billing: Mapped[str] = mapped_column(String(8))
    notes: Mapped[str] = mapped_column(Text, default="")
    reschedule_count: Mapped[int] = mapped_column(Integer, default=0)
    missed_closures: Mapped[list] = mapped_column(JSON, default=list)
    # Control optimista: sube con cada escritura del usuario (editar, entrega).
    # La reprogramación automática al consultar no la incrementa.
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"), nullable=False)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OrderEvent(Base):
    """Registro append-only: sólo se inserta junto con la mutación del pedido."""
    __tablename__ = "order_events"
    __table_args__ = (UniqueConstraint("organization_id", "order_id", "sequence", name="uq_order_event_sequence"),
        ForeignKeyConstraint(["organization_id", "order_id"], ["orders.organization_id", "orders.id"], name="fk_order_events_org_order"))
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64))
    order_id: Mapped[int] = mapped_column(Integer)
    sequence: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(32))
    changes: Mapped[list] = mapped_column(JSON)
    actor_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict] = mapped_column(JSON)


class OrderPayment(Base):
    """Declaración explícita de un pago completo; nunca inferida del legado."""
    __tablename__ = "order_payments"
    __table_args__ = (
        UniqueConstraint("organization_id", "order_id", name="uq_order_payment"),
        ForeignKeyConstraint(["organization_id", "order_id"], ["orders.organization_id", "orders.id"], name="fk_order_payments_org_order"),
        CheckConstraint("total > 0 AND cash_amount >= 0 AND mp_amount >= 0 AND round(cash_amount + mp_amount, 2) = total", name="ck_order_payment_amounts"),
        CheckConstraint("payment_method IN ('cash', 'mp', 'mixed')", name="ck_order_payment_method"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64))
    order_id: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[str] = mapped_column(String(255))
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    cash_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    mp_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    payment_method: Mapped[str] = mapped_column(String(8))
