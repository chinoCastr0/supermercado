"""Motor SQLAlchemy, sesiones por petición y validación del esquema.

Los controladores deciden cuándo confirmar la transacción; get_db sólo cierra
la sesión. initialize_database verifica la revisión y el esquema sin ejecutar DDL."""

from collections.abc import Generator

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_database_url

# Carga variables locales en desarrollo; producción puede inyectarlas sin `.env`.
load_dotenv()


DATABASE_URL = get_database_url()

engine = create_engine(DATABASE_URL, pool_pre_ping=True)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


class Base(DeclarativeBase):
    """Clase base compartida por todos los modelos SQLAlchemy."""

    pass


def initialize_database() -> None:
    """Compatibilidad del esquema, sólo lectura; las migraciones son explícitas."""
    from schema_migrations.schema import check_database
    check_database(engine)


def get_db() -> Generator[Session, None, None]:
    """Entrega una sesión por request y garantiza su cierre mediante `finally`."""

    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()
