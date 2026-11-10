"""Mapeo SQLAlchemy del catálogo.

revision protege ediciones que verifican expected_revision; label_version cambia
cuando cambia el contenido visible. La positividad y compatibilidad con caja se
validan fuera de este modelo: Numeric fija precisión, no reglas de negocio."""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import DateTime, Index, Integer, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Product(Base):
    """Representa un registro persistido del catálogo de productos."""

    __tablename__ = "products"
    # El código de barras es único dentro de cada organización, no global: dos
    # negocios pueden vender el mismo artículo. El índice también resuelve las
    # búsquedas por barcode, que siempre llevan organization_id.
    __table_args__ = (
        Index(
            "uq_products_organization_barcode",
            "organization_id",
            "barcode",
            unique=True,
        ),
        # Listados paginados con orden estable (migración 0012_growth_indexes).
        Index("ix_products_org_updated", "organization_id", "last_updated", "id"),
        Index("ix_products_org_name", "organization_id", "name", "id"),
        Index("ix_products_org_price", "organization_id", "price", "id"),
        Index(
            "ix_products_org_pending_updated",
            "organization_id",
            "last_updated",
            "id",
            postgresql_where=text(
                "printed_at IS NULL OR printed_label_version IS NULL "
                "OR printed_label_version <> label_version"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    # ID de organización de Clerk (org_...). Clerk es la fuente de verdad; no
    # hay tabla local de organizaciones.
    organization_id: Mapped[str] = mapped_column(
        String(64),
        index=True,
        nullable=False,
    )

    barcode: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    name: Mapped[str] = mapped_column(
        String(255),
        index=True,
        nullable=False,
    )

    price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )

    # Dato exclusivo del sistema/etiquetas. El exportador PRESUR1 no lo consume.
    weight: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2),
        nullable=True,
    )

    weight_unit: Mapped[str | None] = mapped_column(
        String(2),
        nullable=True,
    )

    revision: Mapped[int] = mapped_column(
        Integer,
        default=1,
        server_default=text("1"),
        nullable=False,
    )

    label_version: Mapped[int] = mapped_column(
        Integer,
        default=1,
        server_default=text("1"),
        nullable=False,
    )

    printed_label_version: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    printed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # SOLUCIÓN ESPECÍFICA: el servidor controla esta marca temporal para que API,
    # importador y base compartan un único contrato llamado `last_updated`.
    last_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    @property
    def printed(self) -> bool:
        """Indica si la versión visible vigente ya fue confirmada como impresa."""
        return (
            self.printed_at is not None
            and self.printed_label_version == self.label_version
        )
