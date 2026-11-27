"""Two similar tenants across every business router, with one Session per request."""
from datetime import date
from uuid import uuid4
import pytest
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.database import Base, get_db
from app.auth import AuthContext, get_auth_context
from app.models.product import Product
from app.models.member_role import MemberRole
from app.api import products, labels, offers, missing_products, sales, orders, cash_closures, members
from app.services import orders as order_service
from test_sales_closures import amounts


@pytest.fixture
def api(monkeypatch):
    engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
    @event.listens_for(engine,'connect')
    def foreign_keys(connection,record):
        connection.execute('PRAGMA foreign_keys=ON')
    Base.metadata.create_all(engine)
    app=FastAPI()
    for module in (products,labels,offers,missing_products,sales,orders,cash_closures,members):
        app.include_router(module.router)
    def session():
        with Session(engine) as db:
            yield db
    def auth(x_test_org: str=Header(default='a')):
        assert x_test_org in {'a','b'}
        return AuthContext('actor_'+x_test_org,x_test_org,'org:admin',frozenset())
    class Directory:
        def list_members(self,organization_id):
            return [members.ClerkMember('shared','org:member',organization_id+'@test',None,None)]
    app.dependency_overrides[get_db]=session
    app.dependency_overrides[get_auth_context]=auth
    app.dependency_overrides[members.get_membership_directory]=lambda:Directory()
    monkeypatch.setattr(order_service,'today',lambda:date(2026,11,7))
    ids={}
    with TestClient(app) as client:
        for org,value in [('a','10.00'),('b','20.00')]:
            h={'X-Test-Org':org}
            p=client.post('/products',headers=h,json={'barcode':'7790001000017','name':'Similar','price':value}).json()
            miss=client.post('/missing-products',headers=h,json={'product_id':p['id'],'name':'Similar'}).json()
            batch=client.post('/labels/generate',headers=h,json={'product_ids':[p['id']]}).headers['X-Print-Batch-Id']
            sale=client.post('/sales',headers=h,json={'client_id':'00000000-0000-4000-8000-000000000001','items':[{'kind':'product','product_id':p['id'],'price':value,'quantity':1}]}).json()
            closure=client.post('/cash-closures/'+sale['date']+'/confirm',headers=h,json=amounts(value)).json()
            order=client.post('/orders',headers=h,json={'client_id':'00000000-0000-4000-8000-000000000002',
                'supplier':'Similar','total':value,'order_date':'2026-11-06','expected_date':'2026-11-07','billing':'white'}).json()
            assert client.post(f"/orders/{order['id']}/pay",headers=h,json={'expected_revision':1}).status_code==200
            assert client.put('/members/shared/role',headers=h,json={'role':'org:encargado'}).status_code==200
            ids[org]={'product':p,'missing':miss,'batch':batch,'sale':sale,'closure':closure,'order':order,'value':value}
        yield client,engine,ids
    engine.dispose()


@pytest.mark.parametrize('org',['a','b'])
def test_every_read_group_is_scoped(api,org):
    c,engine,ids=api
    own=ids[org]; other=ids['b' if org=='a' else 'a']; h={'X-Test-Org':org}
    assert [p['id'] for p in c.get('/products',headers=h).json()]==[own['product']['id']]
    page=c.get('/products/page?page_size=50',headers=h).json()
    assert [p['id'] for p in page['items']]==[own['product']['id']] and page['summary']=={'total':1,'pending':1}
    assert c.get('/products/by-barcode?barcode=7790001000017',headers=h).json()['id']==own['product']['id']
    assert c.get(f"/products/{other['product']['id']}/price-history",headers=h).json()==[]
    assert c.get('/labels/pending-count',headers=h).json()=={'pending_count':1}
    assert [m['id'] for m in c.get('/missing-products',headers=h).json()]==[own['missing']['id']]
    history=c.get('/sales?date='+own['sale']['date'],headers=h).json()
    assert history['total']==own['value'] and history['count']==1 and len(history['sales'])==1
    assert history['sales'][0]['items'][0]['product_id']==own['product']['id']
    path='/cash-closures/'+own['sale']['date']
    assert c.get(path,headers=h).json()['total']==own['value']
    assert c.get(path+'/history',headers=h).json()[0]['actor_id']=='actor_'+org
    window='/orders?expected_from=2026-11-01&expected_to=2026-11-30'
    assert [o['id'] for o in c.get(window,headers=h).json()]==[own['order']['id']]
    report=c.get('/orders/reports?period=month&date=2026-11-07',headers=h).json()
    assert report['order_count']==1 and report['total']==own['value']
    period=c.get('/orders/period?start=2026-11-01&end=2026-11-30',headers=h).json()
    assert [o['id'] for o in period['items']]==[own['order']['id']] and period['total']==1
    assert c.get('/orders/reports?period=month&date=2026-10-01',headers=h).json()['order_count']==0
    assert c.get('/orders/suppliers',headers=h).json()==['Similar']
    assert c.get('/orders/cancelled',headers=h).json()['items']==[]
    summary=c.get('/orders/summary',headers=h).json()
    assert [o['id'] for o in summary['due']]==[own['order']['id']] and summary['cancelled_count']==0
    assert summary['overdue']=={'count':0,'cash':'0.00','mp':'0.00'}
    payments=c.get('/orders/payments?start=2020-01-01&end=2090-12-31',headers=h).json()
    assert payments['total']==own['value'] and payments['payments'][0]['order_id']==own['order']['id']
    events=c.get(f"/orders/{own['order']['id']}/history",headers=h).json()
    assert all(e['actor_id']=='actor_'+org for e in events)
    assert c.get('/members',headers=h).json()[0]['identifier']==org+'@test'
    assert c.get('/me/permissions',headers=h).json()['organization_id']==org


def test_foreign_ids_are_indistinguishable_from_missing(api):
    c,_,ids=api
    p=ids['b']['product']['id']; o=ids['b']['order']['id']; m=ids['b']['missing']['id']; b=ids['b']['batch']
    cases=[
        ('GET','/products/{}',p,None),('PUT','/products/{}',p,{'expected_revision':1,'name':'Changed'}),
        ('DELETE','/products/{}',p,None),('PUT','/missing-products/{}',m,{'status':'resolved'}),
        ('DELETE','/missing-products/{}',m,None),('GET','/labels/batches/{}/pdf',b,None),
        ('POST','/labels/batches/{}/confirm',b,None),('GET','/orders/{}/history',o,None),
        ('PATCH','/orders/{}/delivery',o,{'expected_revision':2,'delivered':True}),
        ('POST','/orders/{}/pay',o,{'expected_revision':2}),('POST','/orders/{}/cancel',o,{'expected_revision':2}),
        ('DELETE','/orders/{}?expected_revision=2',o,None),
        ('PUT','/orders/{}',o,{'expected_revision':2,'supplier':'Similar','total':'20.00','order_date':'2026-11-06','expected_date':'2026-11-07','billing':'white','payment_status':'paid'}),
    ]
    for method,path,foreign,body in cases:
        actual=c.request(method,path.format(foreign),json=body)
        missing=c.request(method,path.format(999999),json=body)
        assert actual.status_code==missing.status_code==404,(path,actual.text)
        assert actual.json()==missing.json(),path
    assert c.put('/members/foreign/role',json={'role':'org:encargado'}).status_code==404
    for id in (p,999999):
        assert c.post('/offers/tickets',json={'items':[{'product_id':id,'promo_text':'2x1'}]}).status_code==404
        assert c.post('/missing-products',json={'name':'Similar','product_id':id}).status_code==422
        assert c.post('/sales',json={'client_id':str(uuid4()),'items':[{'kind':'product','product_id':id,'quantity':1,'price':'1.00'}]}).status_code==422


def test_mixed_bulk_selections_are_atomic_and_import_is_scoped(api):
    c,engine,ids=api
    a=ids['a']['product']; b=ids['b']['product']
    selected=[{'id':p['id'],'expected_revision':p['revision']} for p in (a,b)]
    assert c.put('/products/bulk-price',json={'products':selected,'price':'99.00'}).status_code==404
    assert c.request('DELETE','/products/bulk',json={'product_ids':[a['id'],b['id']]}).status_code==404
    assert c.put('/labels/status',json={'products':[{'id':p['id'],'expected_label_version':p['label_version']} for p in (a,b)],'printed':True}).status_code==404
    assert c.post('/labels/generate',json={'product_ids':[a['id'],b['id']]}).status_code==404
    assert c.get(f"/products/{a['id']}").json()['price']=='10.00'
    csv=b'codigo,descripcion,precio\n7790001000017,Similar,30\nA-ONLY,Solo A,5\n'
    assert c.post('/products/import',files={'file':('p.csv',csv,'text/csv')}).status_code==200
    with Session(engine) as db:
        assert db.get(Product,b['id']).price==20
        assert db.get(Product,b['id']).printed_at is None
        assert db.get(MemberRole,('b','shared')).role=='org:encargado'
    exported=c.get('/products/export/register',headers={'X-Test-Org':'b'}).content
    assert b'A-ONLY' not in exported
    assert c.get('/labels/batches/'+ids['a']['batch']+'/pdf').content.startswith(b'%PDF')
    assert c.post('/labels/batches/'+ids['a']['batch']+'/confirm').status_code==200
    # Historical snapshots stay owned after the product is deleted.
    assert c.delete(f"/products/{a['id']}").status_code==204
    assert c.get('/labels/batches/'+ids['a']['batch']+'/pdf').status_code==200
    assert c.get('/labels/batches/'+ids['a']['batch']+'/pdf',headers={'X-Test-Org':'b'}).status_code==404
    with Session(engine) as db:
        db.add(MemberRole(organization_id='b',user_id='absent',role='org:encargado',updated_by='b'))
        db.commit()
    assert c.get('/members').status_code==200
    assert c.put('/members/shared/role',json={'role':'org:member'}).status_code==200
    with Session(engine) as db:
        assert db.get(MemberRole,('a','shared')) is None
        assert db.get(MemberRole,('b','shared')).role=='org:encargado'
        assert db.get(MemberRole,('b','absent')) is not None
