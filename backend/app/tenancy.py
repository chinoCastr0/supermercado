"""Business data access requires an explicit, trusted organization scope.

No raw SQL, session.get identity-map shortcuts, unscoped builders or bulk inserts.
Migrations/fixtures alone use a plain Session; HTTP receives TenantStore.
"""
from sqlalchemy import select, delete, inspect, func
from sqlalchemy.orm import Session, with_loader_criteria
from sqlalchemy.sql import visitors
from sqlalchemy.sql.selectable import Select
from sqlalchemy.sql.dml import Delete
from sqlalchemy.sql.elements import TextClause, ColumnClause
from app.database import Base


class TenantViolation(RuntimeError):
    """Programming/integrity error, never a public existence oracle."""


class TenantStore:
    def __init__(self, session: Session, organization_id: str):
        if not isinstance(organization_id, str) or not organization_id.strip():
            raise TenantViolation('An organization context is required')
        self.__session = session
        self.__org = organization_id

    @property
    def organization_id(self):
        return self.__org

    def require_org(self, organization_id):
        if organization_id != self.__org:
            raise TenantViolation('Cannot change organization within a repository')
        return self

    def _predicate(self, table):
        if table.name not in Base.metadata.tables or Base.metadata.tables[table.name] is not table:
            raise TenantViolation('Unknown business table')
        if 'organization_id' in table.c:
            return table.c.organization_id == self.__org
        if table.name == 'print_batch_items':
            from app.models.print_batch import PrintBatch
            owner = select(PrintBatch.id).where(
                PrintBatch.organization_id == self.__org).execution_options(tenant_scope=self)
            return table.c.batch_id.in_(owner)
        raise TenantViolation('Missing ownership policy')

    def select(self, *entities):
        statement = select(*entities)
        tables = statement.get_final_froms()
        # Single business-table roots cover current endpoints. Join/subquery roots
        # must get an explicit reviewed policy rather than silently losing scope.
        if len(tables) != 1 or not hasattr(tables[0], 'name'):
            raise TenantViolation('Use one scoped business table per query')
        statement = statement.where(self._predicate(tables[0]))
        from app.models.sale import SaleItem
        statement = statement.options(with_loader_criteria(SaleItem,
            SaleItem.organization_id == self.__org, include_aliases=True))
        return statement.execution_options(tenant_scope=self)

    def delete_where(self, model):
        return delete(model).where(self._predicate(model.__table__)).execution_options(tenant_scope=self)

    def _checked(self, statement):
        if not isinstance(statement, (Select, Delete)):
            raise TenantViolation('Only scoped selects and deletes are supported')
        for node in visitors.iterate(statement):
            if isinstance(node, TextClause) or (isinstance(node, ColumnClause) and node.is_literal):
                raise TenantViolation('Raw SQL expressions are not supported')
            if isinstance(node, (Select, Delete)):
                if node.get_execution_options().get('tenant_scope') is not self:
                    raise TenantViolation('Unscoped statement or subquery')
                if isinstance(node, Select):
                    tables = node.get_final_froms()
                    if len(tables) != 1 or not hasattr(tables[0], 'name'):
                        raise TenantViolation('Unsupported query root')
                    self._predicate(tables[0])
        self._pending()
        return statement

    def execute(self, statement):
        with self.__session.no_autoflush:
            return self.__session.execute(self._checked(statement))

    def scalar(self, statement):
        with self.__session.no_autoflush:
            return self.__session.scalar(self._checked(statement))

    def scalars(self, statement):
        with self.__session.no_autoflush:
            return self.__session.scalars(self._checked(statement))

    def get(self, model, identity, *, lock=False):
        columns = inspect(model).primary_key
        values = identity if isinstance(identity, tuple) else (identity,)
        if len(columns) != len(values):
            raise TenantViolation('Invalid identity')
        statement = self.select(model).where(*(c == v for c, v in zip(columns, values)))
        if lock:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        return self.scalar(statement)

    def _owner(self, row):
        state = inspect(row)
        table = state.mapper.local_table
        self._predicate(table)  # Reject unregistered ownership rules.
        if 'organization_id' in table.c:
            org = row.organization_id
            if org is None and (state.transient or state.pending):
                row.organization_id = self.__org
            elif org != self.__org:
                raise TenantViolation('Row outside organization scope')
            if state.persistent and state.attrs.organization_id.history.has_changes():
                raise TenantViolation('Organization ownership is immutable')
        else:
            from app.models.print_batch import PrintBatch
            if state.persistent and state.attrs.batch_id.history.has_changes():
                raise TenantViolation('Inherited ownership is immutable')
            if not self._parent_exists(PrintBatch, row.batch_id):
                raise TenantViolation('Invalid parent reference')
        return state

    def _parent_exists(self, model, identity):
        for row in self.__session.new:
            if isinstance(row, model) and row.id == identity and row.organization_id == self.__org:
                return True
        with self.__session.no_autoflush:
            return self.__session.scalar(select(model.id).where(model.id == identity,
                model.organization_id == self.__org)) is not None

    def _references(self, row, state, references):
        from app.models.sale import Sale, SaleItem
        from app.models.product import Product
        from app.models.order import Order, OrderEvent, OrderPayment
        if isinstance(row, Sale):
            for item in row.items:
                self._owner(item)
        if isinstance(row, SaleItem) and row.sale_id is not None:
            if not self._parent_exists(Sale, row.sale_id):
                raise TenantViolation('Invalid parent reference')
        if isinstance(row, (OrderEvent, OrderPayment)) and not self._parent_exists(Order, row.order_id):
            raise TenantViolation('Invalid parent reference')
        # These references intentionally survive deletion. Reject links to a live
        # foreign owner without imposing a destructive FK on historical snapshots.
        for field, model in [('product_id', Product), ('order_id', Order)]:
            if not hasattr(row, field) or getattr(row, field) is None:
                continue
            if state.persistent and not state.attrs[field].history.has_changes():
                continue
            references.append((model, getattr(row, field)))

    def _check_references(self, references):
        """Una consulta por modelo y bloque (no una por fila) dentro de la transacción.

        Una instancia de la sesión con esta organización ya prueba la propiedad
        (organization_id es inmutable); cualquier otra se verifica en la base."""
        pending = {}
        for model, identity in references:
            key = inspect(model).identity_key_from_primary_key((identity,))
            cached = self.__session.identity_map.get(key)
            if cached is not None and cached.organization_id == self.__org:
                continue
            pending.setdefault(model, set()).add(identity)
        for model, identities in pending.items():
            ordered = sorted(identities)
            for start in range(0, len(ordered), 1000):
                chunk = ordered[start:start + 1000]
                with self.__session.no_autoflush:
                    owners = self.__session.scalars(select(model.organization_id).where(model.id.in_(chunk)))
                    if any(owner != self.__org for owner in owners):
                        raise TenantViolation('Invalid historical reference')

    def _pending(self):
        references = []
        for row in set(self.__session.new) | set(self.__session.dirty) | set(self.__session.deleted):
            state = self._owner(row)
            if row not in self.__session.deleted:
                self._references(row, state, references)
        self._check_references(references)

    def add(self, row):
        self._owner(row)
        self.__session.add(row)

    def add_all(self, rows):
        for row in rows:
            self.add(row)

    def delete(self, row):
        self._owner(row)
        self.__session.delete(row)

    def flush(self):
        self._pending()
        self.__session.flush()

    def commit(self):
        self._pending()
        self.__session.commit()

    def rollback(self):
        self.__session.rollback()

    def refresh(self, row):
        self._owner(row)
        self.__session.refresh(row)
        self._owner(row)

    @property
    def no_autoflush(self):
        return self.__session.no_autoflush

    def read_snapshot(self):
        """Lecturas de varias sentencias (página + total + indicadores) sobre una
        única foto: REPEATABLE READ READ ONLY en PostgreSQL, sin bloqueos. Sólo
        para GET: descarta una transacción de lectura previa (p. ej. la del rol
        local) y exige no tener cambios pendientes. PostgreSQL rechaza cualquier
        escritura posterior en la misma transacción. Las características se
        restablecen al devolver la conexión al pool. En otros motores no hace nada."""
        session = self.__session
        if session.new or session.dirty or session.deleted:
            raise TenantViolation('read_snapshot requires a clean read-only session')
        if session.get_bind().dialect.name != 'postgresql':
            return self
        if session.in_transaction():
            session.rollback()
        session.connection(execution_options={
            'isolation_level': 'REPEATABLE READ', 'postgresql_readonly': True})
        return self

    def server_now(self):
        self._pending()
        with self.__session.no_autoflush:
            return self.__session.scalar(select(func.now()))


def for_org(db, organization_id):
    """Only trusted server context; never a payload/path organization."""
    if isinstance(db, TenantStore):
        return db.require_org(organization_id)
    return TenantStore(db, organization_id)


def get_owned(db, model, record_id, organization_id, *, lock=False):
    return for_org(db, organization_id).get(model, record_id, lock=lock)
