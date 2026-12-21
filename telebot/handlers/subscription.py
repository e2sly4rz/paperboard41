from datetime import datetime

from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import (
    ADMIN_ID,
    SINGLE_VISIT_PAYMENT_PHONE,
    SINGLE_VISIT_PAYMENT_BANK,
    SUBSCRIPTION_PRICE_PASSENGER,
    SUBSCRIPTION_PRICE_PROVODNIK,
    SUBSCRIPTION_TERMS,
)
from utils import is_admin, fmt_date, safe_edit, subscription_price

from database.queries import (
    get_user,
    get_subscription,
    get_pending_subscription_request,
    create_subscription_request,
    approve_subscription_request,
    reject_subscription_request,
    list_pending_subscription_requests,
)
from keyboards.menus import (
    main_menu,
    subscription_card,
    subscription_level_picker,
)

from notifications import (
    notify_subscription_request,
    notify_subscription_approved,
    notify_subscription_rejected,
)

router = Router()


LEVEL_BENEFITS = {
    "passenger": "Запись на платные игротеки.",
    "provodnik": (
        "Ранняя запись на платные игротеки, игры из «особого вагона», "
        "вишлист, участие в других мероприятиях."
    ),
}

LEVEL_LABEL = {
    "guest": "🎫 Гость",
    "passenger": "🎲 Пассажир",
    "provodnik": "🔒 Проводник",
    "host": "🎩 Хост",
}


@router.callback_query(F.data == "subscription")
async def show_subscription(call: CallbackQuery) -> None:
    sub = await get_subscription(call.from_user.id)
    if not sub:
        await call.answer("Пользователь не найден", show_alert=True)
        return

    level = sub["level"]
    until = sub["until"]
    days_left = sub["days_left"]

    pending = await get_pending_subscription_request(call.from_user.id)

    lines = ["👤 <b>Моя подписка</b>", ""]
    lines.append(f"Уровень: <b>{LEVEL_LABEL.get(level, level)}</b>")

    if until:
        try:
            dt = datetime.fromisoformat(until)
            until_str = dt.strftime("%d.%m.%Y")
        except (ValueError, TypeError):
            until_str = until
        if days_left is not None:
            lines.append(f"Действует до: {until_str} (осталось {days_left} дн.)")
        else:
            lines.append(f"Действует до: {until_str}")
    else:
        if level == "guest":
            lines.append("Подписка не оформлена.")
        elif level == "host":
            lines.append("Бессрочно (организатор).")
        else:
            lines.append("Бессрочно.")

    benefits = LEVEL_BENEFITS.get(level)
    if benefits:
        lines.append("")
        lines.append(f"<b>Преимущества:</b>\n• {benefits}")

    # цены
    lines.append("")
    lines.append("<b>Стоимость (30 дней):</b>")
    lines.append(f"• Пассажир — {SUBSCRIPTION_PRICE_PASSENGER} ₽")
    lines.append(f"• Проводник — {SUBSCRIPTION_PRICE_PROVODNIK} ₽")

    if pending:
        req_level = pending["requested_level"]
        req_label = LEVEL_LABEL.get(req_level, req_level)
        lines.append("")
        lines.append(f"⏳ Заявка на <b>{req_label}</b> на рассмотрении.")

    text = "\n".join(lines)

    is_host_user = (level == "host") or is_admin(call.from_user.id)
    is_provodnik = level in ("provodnik", "host")

    await safe_edit(
        call.message,
        text,
        parse_mode="HTML",
        reply_markup=subscription_card(level, until, days_left, bool(pending)),
    )
    await call.answer()


@router.callback_query(F.data.startswith("sub_request:"))
async def subscription_request(call: CallbackQuery) -> None:
    parts = call.data.split(":")
    if len(parts) != 3:
        await call.answer("Ошибка", show_alert=True)
        return
    level = parts[1]
    months = int(parts[2])
    if level not in ("provodnik", "passenger") or months not in (1, 3, 6, 12):
        await call.answer("Неверный уровень/срок", show_alert=True)
        return

    req_id = await create_subscription_request(call.from_user.id, level, months)
    if req_id is None:
        await call.answer("Заявка уже создана", show_alert=True)
        return

    await call.answer("📨 Заявка отправлена")

    user = await get_user(call.from_user.id)
    user_name = f"{user['first_name'] or ''} {user['last_name'] or ''}".strip() or "Без имени"
    user_username = user.get("username")

    level_ru = "Проводник" if level == "provodnik" else "Пассажир"
    price = subscription_price(level, months)

    # реквизиты
    await call.bot.send_message(
        call.from_user.id,
        f"💳 <b>Реквизиты для оплаты</b>\n\n"
        f"Уровень: <b>{level_ru}</b> ({months} мес)\n"
        f"💰 Сумма: <b>{price} ₽</b>\n\n"
        f"📱 Перевод по номеру: <code>{SINGLE_VISIT_PAYMENT_PHONE}</code>\n"
        f"🏦 Банк: {SINGLE_VISIT_PAYMENT_BANK}\n\n"
        f"После оплаты админ проверит платёж и подтвердит подписку.\n\n"
        f"<i>Заявка #{req_id}</i>",
        parse_mode="HTML",
    )

    await notify_subscription_request(
        call.bot,
        ADMIN_ID,
        req_id=req_id,
        user_name=user_name,
        user_username=user_username,
        requested_level=level,
        current_level=user["subscriber_level"],
        current_until=user.get("subscriber_until"),
        price=price,
        months=months,
    )

    await show_subscription(call)


# ---------- Админ: подтверждение ----------

@router.callback_query(F.data.startswith("sub_approve:"))
async def sub_approve(call: CallbackQuery) -> None:
    if not is_admin(call.from_user.id):
        await call.answer("Только для администратора", show_alert=True)
        return

    req_id = int(call.data.split(":")[1])
    result = await approve_subscription_request(req_id, call.from_user.id)
    if not result:
        await call.answer("Заявка уже обработана", show_alert=True)
        return

    await call.answer("✅ Подтверждено")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await notify_subscription_approved(
        call.bot,
        result["user_id"],
        level=result["level"],
        until=result["until"],
    )


@router.callback_query(F.data.startswith("sub_reject:"))
async def sub_reject(call: CallbackQuery) -> None:
    if not is_admin(call.from_user.id):
        await call.answer("Только для администратора", show_alert=True)
        return

    req_id = int(call.data.split(":")[1])
    result = await reject_subscription_request(req_id, call.from_user.id)
    if not result:
        await call.answer("Заявка уже обработана", show_alert=True)
        return

    await call.answer("❌ Отклонено")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await notify_subscription_rejected(call.bot, result["user_id"])


# ---------- Админ: список заявок ----------

@router.message(F.text == "/pending_subs")
async def cmd_pending_subs(message) -> None:
    if not is_admin(message.from_user.id):
        return
    reqs = await list_pending_subscription_requests()
    if not reqs:
        await message.answer("Заявок на подписку нет.")
        return

    lines = ["👤 <b>Заявки на подписку:</b>\n"]
    kb = InlineKeyboardBuilder()
    for r in reqs:
        name = r["first_name"] or "Без имени"
        months = r.get("months", 1)
        price = subscription_price(r["requested_level"], months)
        username = f" (@{r['username']})" if r["username"] else ""
        req_label = "Проводник" if r["requested_level"] == "provodnik" else "Пассажир"
        cur_label = LEVEL_LABEL.get(r["subscriber_level"], r["subscriber_level"])
        lines.append(
            f"• <b>#{r['id']}</b> — {name}{username}\n"
            f"  Сейчас: {cur_label}, просит: <b>{req_label}</b> ({months} мес, {price} ₽)"
        )
        kb.button(text=f"✅ #{r['id']} — {name}",
                  callback_data=f"sub_approve:{r['id']}")
        kb.button(text=f"❌ #{r['id']} — {name}",
                  callback_data=f"sub_reject:{r['id']}")
    kb.adjust(1)

    await message.answer("\n".join(lines), parse_mode="HTML",
                         reply_markup=kb.as_markup())

@router.callback_query(F.data.startswith("sub_term:"))
async def sub_term(call: CallbackQuery) -> None:
    months = int(call.data.split(":")[1])
    if months not in (1, 3, 6, 12):
        await call.answer("Неверный срок", show_alert=True)
        return

    user = await get_user(call.from_user.id)
    if not user:
        await call.answer("Пользователь не найден", show_alert=True)
        return

    level = user["subscriber_level"]
    await safe_edit(
        call.message,
        f"📅 <b>Срок: {months} мес</b>\n\n"
        f"Выберите уровень:",
        parse_mode="HTML",
        reply_markup=subscription_level_picker(months, level),
    )
    await call.answer()