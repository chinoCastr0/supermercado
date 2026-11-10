"""Negative coverage of the repository boundary and relational database guards."""
from datetime import date
from decimal import Decimal
from pathlib import Path
import ast
import pytest
from sqlalchemy import create_engine, event, select, text, update, literal_column, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.database import Base
import app.models
from app.models.product import Product
from app.models.sale import Sale, SaleItem
from app.models.print_batch import PrintBatch, PrintBatchItem
from app.models.member_role import MemberRole
from app.models.order import Order, OrderEvent, OrderPayment, OrderCreation
from app.models.cash_closure import CashClosure, CashClosureEvent
from app.tenancy import TenantStore, TenantViolation, for_org


@pytest.fixture
def database():
    engine = create_engine('sqlite:///:memory:')
    @event.listens_for(engine, 'connect')
    def foreign_keys(connection, record):
        connection.execute('PRAGMA foreign_keys=ON')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def product(org):
    return Product(organization_id=org, barcode='SAME', name='Similar', price=Decimal('10'))


def sale(org):
    return Sale(organization_id=org, client_id='same', cashier='user', date=date(2026,11,7),
                total=1, paid=1, change=0, items=[SaleItem(organization_id=org, kind='manual', name='Similar', barcode='', price=1, quantity=1, subtotal=1)])


def order(org):
    return Order(organization_id=org, supplier='Similar', supplier_key='similar', total=1,
        order_date=date(2026,11,7), expected_date=date(2026,11,7), original_expected_date=date(2026,11,7),
        cash_amount=1, mp_amount=0, billing='white')


def test_scope_required_and_unsafe_statements_rejected(database):
    for scope in (None, '', ' '):
        with pytest.raises(TenantViolation):
            TenantStore(database, scope)
    repo = for_org(database, 'a')
    with pytest.raises(TenantViolation):
        for_org(repo, 'b')
    for statement in (select(Product), text('SELECT * FROM products'), update(Product).values(name='x'),
        repo.select(Product.id, select(Product.name).scalar_subquery()),
        repo.select(Product.id, literal_column('(select name from products limit 1)')),
        repo.select(Product).where(text('1=1')),
        for_org(database, 'b').select(Product)):
        with pytest.raises(TenantViolation):
            repo.execute(statement)
    with pytest.raises(TenantViolation):
        repo.select(Product, MemberRole)


def test_unfiltered_queries_and_identity_map_cannot_escape(database):
    a, b = product('a'), product('b')
    database.add_all([a,b,MemberRole(organization_id='b',user_id='same',role='org:encargado',updated_by='u')])
    database.commit()
    assert database.get(Product,b.id) is b  # Deliberately preloaded foreign identity.
    repo = for_org(database, 'a')
    assert repo.get(Product,b.id) is None
    assert repo.get(MemberRole,('b','same')) is None
    assert repo.scalars(repo.select(Product)).all() == [a]
    assert repo.execute(repo.select(Product.__table__)).mappings().one()['organization_id'] == 'a'
    with pytest.raises(TenantViolation):
        repo.add(b)
    with pytest.raises(TenantViolation):
        repo.delete(b)
    a.organization_id='b'
    with pytest.raises(TenantViolation):
        repo.commit()
    repo.rollback()
    b.organization_id='a'
    with pytest.raises(TenantViolation):
        repo.commit()
    repo.rollback()
    repo.execute(repo.delete_where(Product))
    repo.commit()
    assert database.scalars(select(Product)).all() == [b]


def test_flush_and_autoflush_cannot_write_foreign_pending_rows(database):
    repo=for_org(database,'a')
    database.add(product('b'))
    for action in (repo.flush, repo.commit, lambda:repo.scalars(repo.select(Product))):
        with pytest.raises(TenantViolation):
            action()
    database.rollback()
    p=Product(barcode='SAME',name='New',price=1)
    repo.add(p); repo.commit()
    assert p.organization_id=='a'


def test_parent_scope_and_relationship_loading(database):
    a,b=sale('a'),sale('b')
    database.add_all([a,b]); database.commit()
    own_id, foreign_item_id = a.id, b.items[0].id
    database.expunge_all()
    repo=for_org(database,'a')
    row=repo.scalars(repo.select(Sale)).one()
    assert row.id==own_id and all(item.organization_id=='a' for item in row.items)
    foreign=database.get(SaleItem,foreign_item_id)
    row.items.append(foreign)
    with pytest.raises(TenantViolation):
        repo.commit()
    repo.rollback()
    batch_a=PrintBatch(id='a',organization_id='a')
    batch_b=PrintBatch(id='b',organization_id='b')
    database.add_all([batch_a,batch_b]); database.commit()
    database.add_all([PrintBatchItem(batch_id='a',product_id=1,label_version=1),PrintBatchItem(batch_id='b',product_id=2,label_version=1)])
    database.commit()
    assert [r.batch_id for r in repo.scalars(repo.select(PrintBatchItem))]==['a']
    assert repo.get(PrintBatchItem,('b',2)) is None
    with pytest.raises(TenantViolation):
        repo.add(PrintBatchItem(batch_id='b',product_id=3,label_version=1))
    own=repo.get(PrintBatchItem,('a',1)); own.batch_id='b'
    with pytest.raises(TenantViolation):
        repo.commit()
    repo.rollback()


def test_foreign_historical_reference_rejected_but_deleted_reference_survives(database):
    p=product('b'); database.add(p); database.commit()
    repo=for_org(database,'a')
    from app.models.missing_product import MissingProduct
    row=MissingProduct(name='Similar',product_id=p.id)
    repo.add(row)
    with pytest.raises(TenantViolation):
        repo.commit()
    repo.rollback()
    row=MissingProduct(name='Historical',product_id=9999)
    repo.add(row); repo.commit()
    assert row.product_id==9999


@pytest.mark.parametrize('kind',['sale_item','order_event','order_payment','closure_event'])
def test_database_rejects_cross_organization_parent_even_without_repository(database,kind):
    s=sale('b'); o=order('b')
    c=CashClosure(organization_id='b',date=date(2026,11,7),amounts={},total=0,sales_total=0)
    database.add_all([s,o,c]); database.commit()
    rows={
        'sale_item': lambda:SaleItem(organization_id='a',sale_id=s.id,kind='manual',name='X',barcode='',price=1,quantity=1,subtotal=1),
        'order_event':lambda:OrderEvent(organization_id='a',order_id=o.id,sequence=1,kind='created',changes=[],after={}),
        'order_payment':lambda:OrderPayment(organization_id='a',order_id=o.id,actor_id='u',total=1,cash_amount=1,mp_amount=0,payment_method='cash'),
        'closure_event':lambda:CashClosureEvent(organization_id='a',date=c.date,revision=1,kind='confirmed',actor_id='u',snapshot={}),
    }
    database.add(rows[kind]())
    with pytest.raises(IntegrityError):
        database.commit()
    database.rollback()


def test_new_endpoints_cannot_import_raw_session_or_unscoped_query_builders():
    root=Path(__file__).resolve().parents[1]/'app'
    for path in list((root/'api').glob('*.py'))+list((root/'services').glob('*.py')):
        tree=ast.parse(path.read_text(encoding='utf-8-sig'))
        for node in ast.walk(tree):
            if isinstance(node,ast.ImportFrom):
                assert not (node.module=='app.database' and any(x.name in {'engine','get_db','SessionLocal'} for x in node.names)),path
                assert not (node.module=='sqlalchemy.orm' and any(x.name=='Session' for x in node.names)),path
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Name):
                assert node.func.id not in {'select','delete','update','insert','text','Session'},path
        for fn in tree.body:
            if not isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef)) or not fn.decorator_list:
                continue
            args=fn.args.args
            if any(a.arg=='db' for a in args):
                defaults=dict(zip([a.arg for a in args[-len(fn.args.defaults):]],fn.args.defaults))
                assert ast.unparse(defaults['db'])=='Depends(get_tenant_db)',path
