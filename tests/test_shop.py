import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from shopbot.models import Base, Product, Stock, Order
from shopbot.services.shop import change_cart, checkout, cart, ShopError

@pytest.mark.asyncio
async def test_checkout_and_insufficient_stock(tmp_path):
    engine=create_async_engine(f'sqlite+aiosqlite:///{tmp_path}/test.db')
    async with engine.begin() as conn: await conn.run_sync(Base.metadata.create_all)
    Session=async_sessionmaker(engine,expire_on_commit=False)
    async with Session() as s:
        p=Product(category='Test',name='Shirt',description='Demo',price=500,photo=''); s.add(p); await s.flush()
        st=Stock(product_id=p.id,size='M',quantity=1); s.add(st); await s.commit(); sid=st.id
    async with Session() as s: await change_cart(s,1,sid,1)
    async with Session() as s: await change_cart(s,2,sid,1)
    async with Session() as s:
        o=await checkout(s,1,'Ivan','+79991234567'); assert o.total==500
        assert not await cart(s,1)
    async with Session() as s:
        with pytest.raises(ShopError): await checkout(s,2,'Petr','+79991234568')
        assert len(await cart(s,2))==1
        assert (await s.get(Stock,sid)).quantity==0
        assert len((await s.scalars(select(Order))).all())==1
    await engine.dispose()

@pytest.mark.asyncio
async def test_cart_limits_and_removal(tmp_path):
    engine=create_async_engine(f'sqlite+aiosqlite:///{tmp_path}/test.db')
    async with engine.begin() as conn: await conn.run_sync(Base.metadata.create_all)
    Session=async_sessionmaker(engine,expire_on_commit=False)
    async with Session() as s:
        p=Product(category='Test',name='Shirt',description='Demo',price=100,photo=''); s.add(p); await s.flush()
        st=Stock(product_id=p.id,size='L',quantity=1); s.add(st); await s.commit(); sid=st.id
        await change_cart(s,1,sid,1)
        with pytest.raises(ShopError): await change_cart(s,1,sid,1)
        await change_cart(s,1,sid,-1)
        assert not await cart(s,1)
    await engine.dispose()

@pytest.mark.asyncio
async def test_checkout_rejects_bad_contacts_without_losing_cart(tmp_path):
    engine=create_async_engine(f'sqlite+aiosqlite:///{tmp_path}/invalid.db')
    async with engine.begin() as conn: await conn.run_sync(Base.metadata.create_all)
    Session=async_sessionmaker(engine,expire_on_commit=False)
    async with Session() as s:
        p=Product(category='Test',name='Shirt',description='Demo',price=500,photo=''); s.add(p); await s.flush()
        st=Stock(product_id=p.id,size='M',quantity=1); s.add(st); await s.commit(); sid=st.id
        await change_cart(s,1,sid,1)
    for name,phone in [('Ivan','abcdefg'),('Ivan','+-------'),(' ','+79991234567')]:
        async with Session() as s:
            with pytest.raises(ShopError): await checkout(s,1,name,phone)
            assert len(await cart(s,1))==1
            assert (await s.get(Stock,sid)).quantity==1
    await engine.dispose()

@pytest.mark.asyncio
async def test_http_catalog_cart_and_order(tmp_path, monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from shopbot import api
    engine=create_async_engine(f'sqlite+aiosqlite:///{tmp_path}/http.db')
    async with engine.begin() as conn: await conn.run_sync(Base.metadata.create_all)
    Session=async_sessionmaker(engine,expire_on_commit=False)
    async with Session() as s:
        p=Product(category='Test',name='Shirt',description='Demo',price=500,photo=''); s.add(p); await s.flush()
        s.add(Stock(product_id=p.id,size='M',quantity=1)); await s.commit()
    monkeypatch.setattr(api,'Session',Session)
    monkeypatch.setattr(api.settings,'api_key','test-api-key')
    async with AsyncClient(transport=ASGITransport(app=api.app),base_url='http://test') as client:
        product=(await client.get('/products')).json()[0]
        sid=product['sizes'][0]['stock_id']
        assert (await client.post('/cart',json={'user_id':1,'stock_id':sid,'delta':1})).status_code==401
        headers={'X-API-Key':'test-api-key'}
        assert (await client.post('/cart',headers=headers,json={'user_id':1,'stock_id':sid,'delta':1})).status_code==200
        assert (await client.post('/orders',headers=headers,json={'user_id':1,'name':'Ivan','phone':'abcdefg'})).status_code==409
        response=await client.post('/orders',headers=headers,json={'user_id':1,'name':'Ivan','phone':'+79991234567'})
        assert response.status_code==200 and response.json()['total']==500
        assert (await client.get('/cart/1',headers=headers)).json()==[]
        assert len((await client.get('/orders/1',headers=headers)).json())==1
        assert (await client.get('/products')).json()[0]['sizes'][0]['quantity']==0
    await engine.dispose()
