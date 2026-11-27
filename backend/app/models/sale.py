"""Ventas y detalle histórico, aislados por organización."""
from datetime import date, datetime, timezone
from decimal import Decimal
from sqlalchemy import Date, DateTime, ForeignKeyConstraint, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base

class Sale(Base):
    __tablename__ = "sales"
    __table_args__ = (UniqueConstraint("organization_id", "client_id", name="uq_sales_org_client"),
                      UniqueConstraint("organization_id", "id", name="uq_sales_org_id"),
                      Index("ix_sales_org_date_created", "organization_id", "date", "created_at", "id"))
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), index=True)
    client_id: Mapped[str] = mapped_column(String(36))
    cashier: Mapped[str] = mapped_column(String(255))
    name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    paid: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    change: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    items: Mapped[list["SaleItem"]] = relationship(cascade="all, delete-orphan", order_by="SaleItem.id", lazy="selectin")

class SaleItem(Base):
    __tablename__ = "sale_items"
    __table_args__ = (ForeignKeyConstraint(["organization_id", "sale_id"],
        ["sales.organization_id", "sales.id"], name="fk_sale_items_org_sale"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), index=True)
    sale_id: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(10))
    product_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(255))
    barcode: Mapped[str] = mapped_column(String(50))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    quantity: Mapped[int] = mapped_column(Integer)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2))
