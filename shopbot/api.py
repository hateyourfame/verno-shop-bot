from contextlib import asynccontextmanager
from hmac import compare_digest
from fastapi import FastAPI, Header, HTTPException, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from shopbot.database import Session, init_db
from shopbot.models import Product, Stock, Order, OrderItem
from shopbot.config import settings
from shopbot.services.shop import change_cart, checkout, cart, ShopError

@asynccontextmanager
async def lifespan(app):
    await init_db(); yield

app=FastAPI(title='VERNO SHOP API',version='1.0',lifespan=lifespan)

def authorize(x_api_key: str = Header(default='')):
    if not settings.api_key or settings.api_key == 'replace_with_a_long_random_secret' or not compare_digest(x_api_key.encode(),settings.api_key.encode()):
        raise HTTPException(401,'Invalid API key')

class CartChange(BaseModel):
    user_id: int = Field(gt=0)
    stock_id: int = Field(gt=0)
    delta: int = Field(ge=-100,le=100)

class Checkout(BaseModel):
    user_id: int = Field(gt=0)
    name: str = Field(min_length=2,max_length=120)
    phone: str = Field(min_length=7,max_length=40)

@app.get('/products')
async def products():
    async with Session() as s:
        products=(await s.scalars(select(Product).where(Product.active==True).order_by(Product.id))).all()
        stocks=(await s.scalars(select(Stock))).all()
        return [{'id':p.id,'category':p.category,'name':p.name,'description':p.description,'price':p.price,'currency':'RUB','photo':p.photo,'sizes':[{'stock_id':x.id,'size':x.size,'quantity':x.quantity} for x in stocks if x.product_id==p.id]} for p in products]

@app.get('/cart/{user_id}',dependencies=[Depends(authorize)])
async def get_cart(user_id: int):
    async with Session() as s:
        rows=await cart(s,user_id)
        return [{'stock_id':st.id,'name':p.name,'size':st.size,'quantity':item.quantity,'price':p.price} for item,st,p in rows]

@app.post('/cart',dependencies=[Depends(authorize)])
async def update_cart(body: CartChange):
    if body.delta==0: raise HTTPException(422,'delta must be nonzero')
    try:
        async with Session() as s: await change_cart(s,body.user_id,body.stock_id,body.delta)
    except ShopError as e: raise HTTPException(409,str(e)) from e
    return {'ok':True}

@app.post('/orders',dependencies=[Depends(authorize)])
async def create_order(body: Checkout):
    try:
        async with Session() as s: order=await checkout(s,body.user_id,body.name,body.phone)
    except ShopError as e: raise HTTPException(409,str(e)) from e
    return {'id':order.id,'status':order.status,'total':order.total}

@app.get('/orders/{user_id}',dependencies=[Depends(authorize)])
async def get_orders(user_id: int):
    async with Session() as s:
        orders=(await s.scalars(select(Order).where(Order.user_id==user_id).order_by(Order.id.desc()))).all()
        result=[]
        for o in orders:
            items=(await s.scalars(select(OrderItem).where(OrderItem.order_id==o.id))).all()
            result.append({'id':o.id,'status':o.status,'total':o.total,'created_at':o.created_at,'items':[{'name':i.product_name,'size':i.size,'quantity':i.quantity,'price':i.price} for i in items]})
        return result
