import re
from sqlalchemy import select, update, delete
from shopbot.models import Product, Stock, CartItem, Order, OrderItem

class ShopError(Exception): pass

async def cart(session, user_id):
    return (await session.execute(select(CartItem, Stock, Product).join(Stock, CartItem.stock_id == Stock.id).join(Product, Stock.product_id == Product.id).where(CartItem.user_id == user_id).order_by(CartItem.id))).all()

async def change_cart(session, user_id, stock_id, delta):
    stock = await session.get(Stock, stock_id)
    product = await session.get(Product, stock.product_id) if stock else None
    if not stock or not product or not product.active:
        raise ShopError('Товар недоступен.')
    item = await session.scalar(select(CartItem).where(CartItem.user_id == user_id, CartItem.stock_id == stock_id))
    qty = (item.quantity if item else 0) + delta
    if qty > stock.quantity: raise ShopError('Недостаточно товара на складе.')
    if qty <= 0:
        if item: await session.delete(item)
    elif item: item.quantity = qty
    else: session.add(CartItem(user_id=user_id, stock_id=stock_id, quantity=qty))
    await session.commit()

async def checkout(session, user_id, name, phone):
    name, phone = name.strip(), phone.strip()
    if len(name) < 2: raise ShopError('Укажите имя не короче двух символов.')
    if not re.fullmatch(r'[+0-9 ()-]{7,30}', phone) or sum(ch.isdigit() for ch in phone) < 7:
        raise ShopError('Укажите корректный телефон.')
    # Atomic stock updates prevent overselling even for simultaneous checkouts.
    try:
        rows = await cart(session, user_id)
        if not rows: raise ShopError('Корзина пуста.')
        # Claim exactly these cart entries before reserving stock. A simultaneous
        # checkout for the same cart must not create another order.
        for item, stock, product in rows:
            claimed = await session.execute(delete(CartItem).where(CartItem.id == item.id, CartItem.user_id == user_id, CartItem.quantity == item.quantity))
            if claimed.rowcount != 1: raise ShopError('Корзина изменилась. Проверьте её и попробуйте снова.')
        total = 0
        for item, stock, product in rows:
            if not product.active or item.quantity <= 0: raise ShopError('Товар недоступен.')
            result = await session.execute(update(Stock).where(Stock.id == stock.id, Stock.quantity >= item.quantity).values(quantity=Stock.quantity-item.quantity))
            if result.rowcount != 1: raise ShopError(f'Недостаточно остатка: {product.name}, {stock.size}.')
            total += product.price * item.quantity
        order = Order(user_id=user_id, name=name.strip()[:120], phone=phone.strip()[:40], total=total)
        session.add(order)
        await session.flush()
        for item, stock, product in rows:
            session.add(OrderItem(order_id=order.id, product_name=product.name, size=stock.size, price=product.price, quantity=item.quantity))
        await session.commit()
        return order
    except Exception:
        await session.rollback()
        raise

async def seed(session):
    if await session.scalar(select(Product.id).limit(1)): return
    items = [('Футболки','Футболка BASIC',1490,'Универсальная футболка для повседневных образов.'),('Рубашки','Рубашка CLASSIC',2990,'Лаконичная рубашка прямого кроя.'),('Брюки','Брюки CITY',3490,'Удобные брюки на каждый день.'),('Верхняя одежда','Куртка URBAN',5990,'Демисезонная куртка современного силуэта.')]
    for category,name,price,description in items:
        p=Product(category=category,name=name,price=price,description=description,photo='')
        session.add(p); await session.flush()
        for size in ('S','M','L','XL'): session.add(Stock(product_id=p.id,size=size,quantity=5))
    await session.commit()
