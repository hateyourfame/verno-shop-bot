import re
from html import escape
from aiogram import Router, F, Bot
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery
from sqlalchemy import select
from shopbot.database import Session
from shopbot.models import Product, Stock, Order, OrderItem
from shopbot.services.shop import cart, change_cart, checkout, ShopError
from shopbot.keyboards import kb, menu
from shopbot.config import settings

router=Router()
STATUSES=['Новый','Подтверждён','Отправлен','Завершён','Отменён']
class Form(StatesGroup):
    name=State(); phone=State(); add=State(); edit=State(); stock=State(); photo=State()

async def home(message, user_id):
    await message.answer('VERNO SHOP ✦\nМужская одежда для каждого дня. Выберите раздел:', reply_markup=menu(user_id in settings.admins))

@router.message(Command('start','menu'))
async def start(message: Message, state: FSMContext):
    await state.clear(); await home(message,message.from_user.id)

@router.message(Command('cancel'))
async def cancel(message: Message, state: FSMContext):
    await state.clear(); await message.answer('Действие отменено.'); await home(message,message.from_user.id)

@router.callback_query(F.data == 'home')
async def go_home(q: CallbackQuery, state: FSMContext):
    await state.clear(); await q.answer(); await home(q.message,q.from_user.id)

@router.callback_query(F.data == 'catalog')
async def catalog(q: CallbackQuery):
    async with Session() as s:
        categories=(await s.scalars(select(Product.category).where(Product.active == True).distinct().order_by(Product.category))).all()
    await q.answer(); await q.message.answer('Выберите категорию:',reply_markup=kb([[(c,f'cat:{i}')] for i,c in enumerate(categories)]+[[('Главное меню','home')]]))
    # category index is stable while catalog is unchanged; category names are re-read when clicked

@router.callback_query(F.data.startswith('cat:'))
async def category(q: CallbackQuery):
    async with Session() as s:
        categories=(await s.scalars(select(Product.category).where(Product.active == True).distinct().order_by(Product.category))).all()
        index=int(q.data.split(':')[1])
        if index>=len(categories): await q.answer('Каталог изменился, откройте его снова.',show_alert=True); return
        products=(await s.scalars(select(Product).where(Product.category == categories[index],Product.active == True).order_by(Product.id))).all()
    await q.answer(); await q.message.answer(escape(categories[index]),reply_markup=kb([[(f'{p.name} · {p.price} ₽',f'product:{p.id}')] for p in products]+[[('Категории','catalog'),('Меню','home')]]))

@router.callback_query(F.data.startswith('product:'))
async def product(q: CallbackQuery):
    pid=int(q.data.split(':')[1])
    async with Session() as s:
        p=await s.get(Product,pid)
        stocks=(await s.scalars(select(Stock).where(Stock.product_id==pid,Stock.quantity>0).order_by(Stock.id))).all()
    if not p or not p.active: await q.answer('Товар недоступен.',show_alert=True); return
    await q.answer()
    text=f'<b>{escape(p.name)}</b>\n\n{escape(p.description)}\n\n<b>{p.price} ₽</b>\nВыберите размер:'
    buttons=kb([[(f'{x.size} · {x.quantity} шт.',f'add:{x.id}') for x in stocks]] + [[('Каталог','catalog'),('Корзина','cart')]]) if stocks else kb([[('Каталог','catalog'),('Корзина','cart')]])
    if p.photo:
        try: await q.message.answer_photo(p.photo,caption=text,reply_markup=buttons); return
        except Exception: pass
    await q.message.answer(text+('' if stocks else '\nНет в наличии.'),reply_markup=buttons)

@router.callback_query(F.data.startswith(('add:','plus:','minus:')))
async def change(q: CallbackQuery):
    action, sid=q.data.split(':'); delta=-1 if action=='minus' else 1
    try:
        async with Session() as s: await change_cart(s,q.from_user.id,int(sid),delta)
        await q.answer('Корзина обновлена')
    except ShopError as e: await q.answer(str(e),show_alert=True); return
    if action != 'add': await show_cart(q)

async def show_cart(q):
    async with Session() as s: rows=await cart(s,q.from_user.id)
    if not rows:
        await q.message.answer('Корзина пуста.',reply_markup=kb([[('Каталог','catalog'),('Меню','home')]])); return
    text='<b>🛒 Корзина</b>\n'+'\n'.join(f'{escape(p.name)} · {escape(st.size)} × {i.quantity} = {p.price*i.quantity} ₽' for i,st,p in rows)
    text+=f'\n\n<b>Итого: {sum(i.quantity*p.price for i,st,p in rows)} ₽</b>'
    rows_kb=[[('− '+p.name,f'minus:{st.id}'),('+ '+st.size,f'plus:{st.id}')] for i,st,p in rows]
    await q.message.answer(text,reply_markup=kb(rows_kb+[[('Оформить заказ','checkout')],[('Каталог','catalog'),('Меню','home')]]))

@router.callback_query(F.data=='cart')
async def show_cart_callback(q: CallbackQuery):
    await q.answer(); await show_cart(q)

@router.callback_query(F.data=='checkout')
async def checkout_start(q: CallbackQuery,state: FSMContext):
    async with Session() as s: rows=await cart(s,q.from_user.id)
    if not rows: await q.answer('Корзина пуста',show_alert=True); return
    await state.set_state(Form.name); await q.answer(); await q.message.answer('Как к вам обращаться? Для отмены — /cancel')

@router.message(Form.name)
async def get_name(message: Message,state: FSMContext):
    name=(message.text or '').strip()
    if not 2<=len(name)<=120: await message.answer('Введите имя от 2 до 120 символов.'); return
    await state.update_data(name=name); await state.set_state(Form.phone); await message.answer('Укажите телефон для связи:')

@router.message(Form.phone)
async def get_phone(message: Message,state: FSMContext,bot: Bot):
    phone=(message.text or '').strip()
    if not re.fullmatch(r'[+0-9 ()-]{7,30}',phone) or sum(ch.isdigit() for ch in phone) < 7: await message.answer('Введите телефон цифрами, например +7 999 123-45-67.'); return
    data=await state.get_data()
    try:
        async with Session() as s: order=await checkout(s,message.from_user.id,data['name'],phone)
    except ShopError as e: await state.clear(); await message.answer(str(e)); await home(message,message.from_user.id); return
    await state.clear()
    await message.answer(f'Заказ №{order.id} создан. Сумма: {order.total} ₽. Менеджер свяжется с вами для подтверждения. Оплата не подключена.',reply_markup=menu(message.from_user.id in settings.admins))
    for admin in settings.admins:
        try: await bot.send_message(admin,f'Новый заказ №{order.id}\n{escape(order.name)} · {escape(order.phone)}\nСумма: {order.total} ₽')
        except Exception: pass

@router.callback_query(F.data=='orders')
async def my_orders(q: CallbackQuery):
    async with Session() as s: orders=(await s.scalars(select(Order).where(Order.user_id==q.from_user.id).order_by(Order.id.desc()).limit(30))).all()
    await q.answer(); await q.message.answer('Ваши заказы:\n'+('\n'.join(f'№{o.id} · {o.status} · {o.total} ₽' for o in orders) if orders else 'Заказов пока нет.'),reply_markup=kb([[('Меню','home')]]))

def is_admin(q): return q.from_user.id in settings.admins

@router.callback_query(F.data=='admin')
async def admin(q: CallbackQuery):
    if not is_admin(q): await q.answer('Нет доступа',show_alert=True); return
    await q.answer(); await q.message.answer('Управление магазином:',reply_markup=kb([[('Товары','admin_products'),('Заказы','admin_orders')],[('Добавить товар','admin_add')],[('Меню','home')]]))

@router.callback_query(F.data=='admin_products')
async def admin_products(q: CallbackQuery):
    if not is_admin(q): await q.answer('Нет доступа',show_alert=True); return
    async with Session() as s: products=(await s.scalars(select(Product).order_by(Product.id))).all()
    await q.answer(); await q.message.answer('Выберите товар:',reply_markup=kb([[(f'#{p.id} {p.name}',f'admin_product:{p.id}')] for p in products]+[[('Назад','admin')]]))

@router.callback_query(F.data.startswith('admin_product:'))
async def admin_product(q: CallbackQuery):
    if not is_admin(q): await q.answer('Нет доступа',show_alert=True); return
    pid=int(q.data.split(':')[1])
    async with Session() as s:
        p=await s.get(Product,pid); stocks=(await s.scalars(select(Stock).where(Stock.product_id==pid))).all()
    if not p: await q.answer('Товар не найден',show_alert=True); return
    await q.answer(); await q.message.answer(f'<b>#{p.id} {escape(p.name)}</b>\n{escape(p.description)}\n{p.price} ₽\n'+', '.join(f'{escape(x.size)}: {x.quantity}' for x in stocks),reply_markup=kb([[('Изменить данные',f'edit:{pid}'),('Фото',f'photo:{pid}')],[('Размеры и остатки',f'stock:{pid}')],[('Назад','admin_products')]]))

@router.callback_query(F.data=='admin_add')
async def admin_add(q: CallbackQuery,state: FSMContext):
    if not is_admin(q): await q.answer('Нет доступа',show_alert=True); return
    await state.set_state(Form.add); await q.answer(); await q.message.answer('Введите через |: категория | название | цена в рублях | описание\nНапример: Рубашки | Рубашка | 2500 | Хлопковая рубашка\nОтмена: /cancel')

@router.callback_query(F.data.startswith(('edit:','stock:','photo:')))
async def admin_action(q: CallbackQuery,state: FSMContext):
    if not is_admin(q): await q.answer('Нет доступа',show_alert=True); return
    action,pid=q.data.split(':'); await state.update_data(pid=int(pid)); await state.set_state({'edit':Form.edit,'stock':Form.stock,'photo':Form.photo}[action]); await q.answer()
    await q.message.answer({'edit':'Введите через |: название | цена в рублях | описание','stock':'Введите размер и остаток через |, например: M | 10. Ноль означает отсутствие.','photo':'Отправьте фотографию товара или прямую HTTPS-ссылку на изображение.'}[action]+'\nОтмена: /cancel')

@router.message(StateFilter(Form.add,Form.edit,Form.stock,Form.photo))
async def admin_input(message: Message,state: FSMContext):
    if message.from_user.id not in settings.admins: await state.clear(); await message.answer('Нет доступа.'); return
    current=await state.get_state(); data=await state.get_data(); parts=[x.strip() for x in (message.text or '').split('|')]
    async with Session() as s:
        try:
            if current==Form.add.state:
                if len(parts)!=4 or not all(parts) or len(parts[0])>80 or len(parts[1])>120 or not 0<int(parts[2])<=100000000: raise ValueError()
                p=Product(category=parts[0],name=parts[1],price=int(parts[2]),description=parts[3],photo=''); s.add(p); await s.commit(); msg=f'Товар №{p.id} создан. Добавьте размеры и остатки через карточку товара.'
            else:
                p=await s.get(Product,data['pid'])
                if not p: raise ValueError()
                if current==Form.edit.state:
                    if len(parts)!=3 or not all(parts) or len(parts[0])>120 or not 0<int(parts[1])<=100000000: raise ValueError()
                    p.name,p.price,p.description=parts[0],int(parts[1]),parts[2]
                elif current==Form.stock.state:
                    if len(parts)!=2 or not parts[0] or len(parts[0])>30 or not 0<=int(parts[1])<=1000000: raise ValueError()
                    st=await s.scalar(select(Stock).where(Stock.product_id==p.id,Stock.size==parts[0]))
                    if st: st.quantity=int(parts[1])
                    else: s.add(Stock(product_id=p.id,size=parts[0],quantity=int(parts[1])))
                else:
                    photo=message.photo[-1].file_id if message.photo else (message.text or '').strip()
                    if not photo or (not message.photo and not photo.startswith('https://')): raise ValueError()
                    p.photo=photo
                await s.commit(); msg='Изменения сохранены.'
        except (ValueError,TypeError): await message.answer('Не удалось распознать данные. Проверьте формат и попробуйте снова или отправьте /cancel.'); return
    await state.clear(); await message.answer(msg,reply_markup=kb([[('Администрирование','admin'),('Меню','home')]]))

@router.callback_query(F.data=='admin_orders')
async def admin_orders(q: CallbackQuery):
    if not is_admin(q): await q.answer('Нет доступа',show_alert=True); return
    async with Session() as s: orders=(await s.scalars(select(Order).order_by(Order.id.desc()).limit(50))).all()
    await q.answer(); await q.message.answer('Последние заказы:',reply_markup=kb([[(f'№{o.id} · {o.status} · {o.total} ₽',f'order:{o.id}')] for o in orders]+[[('Назад','admin')]]))

@router.callback_query(F.data.startswith('order:'))
async def admin_order(q: CallbackQuery):
    if not is_admin(q): await q.answer('Нет доступа',show_alert=True); return
    oid=int(q.data.split(':')[1])
    async with Session() as s:
        order=await s.get(Order,oid); items=(await s.scalars(select(OrderItem).where(OrderItem.order_id==oid))).all()
    if not order: await q.answer('Заказ не найден',show_alert=True); return
    text=f'<b>Заказ №{oid}</b> · {escape(order.status)}\n{escape(order.name)} · {escape(order.phone)}\n'+'\n'.join(f'{escape(i.product_name)} · {escape(i.size)} × {i.quantity} · {i.price} ₽' for i in items)+f'\nИтого: {order.total} ₽'
    await q.answer(); await q.message.answer(text,reply_markup=kb([[(status,f'status:{oid}:{i}')] for i,status in enumerate(STATUSES)]+[[('Заказы','admin_orders')]]))

@router.callback_query(F.data.startswith('status:'))
async def admin_status(q: CallbackQuery,bot: Bot):
    if not is_admin(q): await q.answer('Нет доступа',show_alert=True); return
    _,oid,idx=q.data.split(':'); idx=int(idx)
    if idx not in range(len(STATUSES)): await q.answer('Неизвестный статус'); return
    async with Session() as s:
        order=await s.get(Order,int(oid))
        if not order: await q.answer('Заказ не найден'); return
        order.status=STATUSES[idx]; await s.commit(); uid=order.user_id
    await q.answer('Статус изменён')
    try: await bot.send_message(uid,f'Статус заказа №{oid}: {STATUSES[idx]}')
    except Exception: pass
    await q.message.answer(f'Заказ №{oid}: {STATUSES[idx]}',reply_markup=kb([[('Заказы','admin_orders')]]))
