import asyncio
import logging
from datetime import datetime

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database.db import db
from database.queries import get_night, get_game
from utils import fmt_date


async def _safe_send(bot: Bot, user_id: int, text: str,
                     reply_markup: InlineKeyboardMarkup | None = None) -> bool:
    try:
        await bot.send_message(user_id, text, reply_markup=reply_markup)
        return True
    except TelegramForbiddenError:
        logging.warning(
            "Уведомление не доставлено: user=%s заблокировал бота", user_id
        )
        return False
    except TelegramRetryAfter as e:
        logging.warning("Flood control, retry_after=%s", e.retry_after)
        return False
    except Exception as e:
        logging.exception("Ошибка отправки уведомления user=%s: %s", user_id, e)
        return False


async def _send_with_delay(
    bot: Bot,
    user_ids: list[int],
    build_text,
    delay_seconds: float = 1.0,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> int:
    sent = 0
    for user_id in user_ids:
        text = build_text(user_id)
        if text is None:
            continue
        ok = await _safe_send(bot, user_id, text, reply_markup)
        if ok:
            sent += 1
        await asyncio.sleep(delay_seconds)
    return sent


async def notify_session_deleted(
    bot: Bot,
    session_id: int,
    initiator_id: int,
    *,
    night_id: int,
    game_title: str,
    time_start: str,
    time_end: str | None,
) -> None:
    night = await get_night(night_id)
    if not night:
        return

    host_id = night["host_telegram_id"]
    if host_id and host_id != initiator_id:
        text = (
            f"🔔 <b>Из вашей игротеки удалена игра</b>\n\n"
            f"🎲 {game_title}\n"
            f"📅 {fmt_date(night['date'])} • {time_start}–{time_end or '?'}\n"
            f"📍 {night['location']}"
        )
        await _safe_send(bot, host_id, text)


async def notify_registrants_deleted(
    bot: Bot,
    registrants: list[dict],
    initiator_id: int,
    *,
    game_title: str,
    date_str: str,
    location: str,
    time_start: str,
    time_end: str | None,
) -> None:
    for r in registrants:
        user_id = r["telegram_id"]
        if user_id == initiator_id:
            continue
        text = (
            f"❌ <b>Игра отменена</b>\n\n"
            f"🎲 {game_title}\n"
            f"📅 {fmt_date(date_str)} • {time_start}–{time_end or '?'}\n"
            f"📍 {location}\n\n"
            f"Запись удалена. Приносим извинения за неудобства."
        )
        await _safe_send(bot, user_id, text)


async def notify_game_owner_deleted(
    bot: Bot,
    game_id: int,
    initiator_id: int,
    *,
    game_title: str,
    date_str: str,
    location: str,
    time_start: str,
    time_end: str | None,
) -> None:
    game = await get_game(game_id)
    if not game:
        return
    owner_id = game.get("owner_user_id")
    if not owner_id or owner_id == initiator_id:
        return

    text = (
        f"🔔 <b>Ваша игра удалена из игротеки</b>\n\n"
        f"🎲 {game_title}\n"
        f"📅 {fmt_date(date_str)} • {time_start}–{time_end or '?'}\n"
        f"📍 {location}"
    )
    await _safe_send(bot, owner_id, text)


async def notify_night_deleted(
    bot: Bot,
    registrants: list[dict],
    initiator_id: int,
    *,
    night_date: str,
    night_location: str,
    games_by_user: dict[int, list[dict]],
) -> None:
    """Уведомляет записанных на игры удаляемой игротеки.

    registrants — строки (по одной на пользователя, уже сгруппированные
    в handlers/host/delete.py), в каждой есть telegram_id.
    games_by_user — {telegram_id: [{game_title, time_start, time_end}, ...]}.
    """
    for r in registrants:
        user_id = r.get("telegram_id")
        if not user_id or user_id == initiator_id:
            continue

        games = games_by_user.get(user_id, [])
        if not games:
            continue

        lines = [
            "❌ <b>Игротека отменена</b>",
            "",
            f"📅 {fmt_date(night_date)} • {night_location}",
            "",
            "Вы были записаны на:",
        ]
        for g in games:
            time_range = f"{g['time_start']}–{g['time_end'] or '?'}"
            lines.append(f"🎲 {g['game_title']} — {time_range}")

        text = "\n".join(lines)
        await _safe_send(bot, user_id, text)


async def notify_poll_created(
    bot: Bot,
    users: list[dict],
    initiator_id: int,
    *,
    night_date: str,
    night_location: str,
    night_id: int,
) -> int:
    """Уведомляет игроков, что хост собирает удобное время.

    В сообщении — две кнопки: указать удобное время или отметить,
    что не сможете прийти. Отправка с задержкой 1 сек.
    Возвращает количество успешно отправленных.
    """
    user_ids = [
        u["telegram_id"] for u in users
        if u["telegram_id"] != initiator_id
    ]

    if not user_ids:
        return 0

    kb = InlineKeyboardBuilder()
    kb.button(
        text="⏰ Указать удобное время",
        callback_data=f"poll_answer:{night_id}",
    )
    kb.button(
        text="❌ Не смогу прийти",
        callback_data=f"poll_unavailable_notify:{night_id}",
    )
    kb.adjust(1)
    reply_markup = kb.as_markup()

    def build_text(uid: int) -> str:
        return (
            f"📊 <b>Хост собирает удобное время</b>\n\n"
            f"📅 {fmt_date(night_date)} • {night_location}\n\n"
            f"Укажите, когда вы готовы играть — хост подберёт игры "
            f"и время так, чтобы всем хватило места.\n\n"
            f"Если не планируете приходить — отметьте это, "
            f"чтобы хост учитывал только реальные ответы."
        )

    return await _send_with_delay(
        bot, user_ids, build_text,
        delay_seconds=1.0,
        reply_markup=reply_markup,
    )


async def notify_game_author_registration(
    bot: Bot,
    session_id: int,
    initiator_id: int,
    *,
    game_title: str,
    date_str: str,
    location: str,
    time_start: str,
    time_end: str | None,
    slots_taken: int,
    max_slots: int,
    player_name: str,
) -> None:
    async with db.conn.execute(
        "SELECT created_by_user_id FROM game_sessions WHERE id = ?",
        (session_id,),
    ) as cur:
        row = await cur.fetchone()

    if not row:
        return

    author_id = row["created_by_user_id"]
    if not author_id or author_id == initiator_id:
        return

    text = (
        f"<b>Новая запись на вашу игру</b>\n\n"
        f"🎲 {game_title}\n"
        f"📅 {fmt_date(date_str)} • {time_start}–{time_end or '?'}\n"
        f"📍 {location}\n\n"
        f"Записался: {player_name}\n"
        f"Занято: {slots_taken} из {max_slots}"
    )
    await _safe_send(bot, author_id, text)


async def notify_game_author_cancellation(
    bot: Bot,
    session_id: int,
    initiator_id: int,
    *,
    game_title: str,
    date_str: str,
    location: str,
    time_start: str,
    time_end: str | None,
    slots_taken: int,
    max_slots: int,
    player_name: str,
) -> None:
    async with db.conn.execute(
        "SELECT created_by_user_id FROM game_sessions WHERE id = ?",
        (session_id,),
    ) as cur:
        row = await cur.fetchone()

    if not row:
        return

    author_id = row["created_by_user_id"]
    if not author_id or author_id == initiator_id:
        return

    text = (
        f"<b>Игрок отменил запись</b>\n\n"
        f"🎲 {game_title}\n"
        f"📅 {fmt_date(date_str)} • {time_start}–{time_end or '?'}\n"
        f"📍 {location}\n\n"
        f"Отменился: {player_name}\n"
        f"Занято: {slots_taken} из {max_slots}"
    )
    await _safe_send(bot, author_id, text)


async def notify_night_cancellations(
    bot: Bot,
    initiator_id: int,
    *,
    date_str: str,
    location: str,
    games_by_author: dict[int, list[dict]],
    player_name: str,
) -> None:
    """Одно уведомление автору: игрок снял все записи на игротеке.

    games_by_author: {author_id: [{game_title, time_start, time_end}, ...]}.
    """
    for author_id, games in games_by_author.items():
        if not author_id or author_id == initiator_id:
            continue
        lines = [
            "<b>Игрок снял все записи на игротеке</b>",
            "",
            f"📅 {fmt_date(date_str)} • {location}",
            "",
            f"Отменился: {player_name}",
            "",
            "Снятые игры:",
        ]
        for g in games:
            time_range = f"{g['time_start']}–{g['time_end'] or '?'}"
            lines.append(f"🎲 {g['game_title']} — {time_range}")
        await _safe_send(bot, author_id, "\n".join(lines))


async def notify_registration_opened(
    bot: Bot,
    users: list[dict],
    initiator_id: int,
    *,
    night_date: str,
    night_location: str,
    night_id: int,
    target_level: str,
    early: bool = False,
    is_free: bool = False,
) -> int:
    free_line = "🆓 Бесплатная игротека\n" if is_free else "💰 Платная игротека\n"

    if target_level == "provodnik":
        header = "🔓 <b>Запись открыта</b>"
        body = "Откройте «📅 Расписание» → эту игротеку и запишитесь на игры."
    else:
        if early:
            header = "🔓 <b>Запись открыта для всех</b>"
        else:
            header = "🔓 <b>Запись открыта для пассажиров</b>"
        body = "Откройте «📅 Расписание» → эту игротеку и запишитесь."

    kb = InlineKeyboardBuilder()
    kb.button(text="📅 Открыть расписание", callback_data="schedule")
    kb.adjust(1)
    reply_markup = kb.as_markup()

    user_ids = [
        u["telegram_id"] for u in users
        if u["telegram_id"] != initiator_id
    ]

    def build_text(uid: int) -> str:
        return (
            f"{header}\n\n"
            f"📅 {fmt_date(night_date)} • {night_location}\n"
            f"{free_line}\n"
            f"{body}"
        )

    return await _send_with_delay(
        bot, user_ids, build_text,
        delay_seconds=1.0,
        reply_markup=reply_markup,
    )


# ---------- Вишлист ----------

async def notify_wishlist_closed(
    bot: Bot,
    user_id: int,
    *,
    game_title: str,
    reason: str,
) -> None:
    """Уведомляет проводника, что хост закрыл пункт вишлиста."""
    reason_text = {
        "played": "поиграл",
        "irrelevant": "неактуально",
    }.get(reason, reason)

    text = (
        f"⭐ <b>Вишлист обновлён</b>\n\n"
        f"Хост закрыл пункт «{game_title}»: {reason_text}."
    )
    await _safe_send(bot, user_id, text)


# ---------- Разовые посещения ----------

async def notify_single_visit_request(
    bot: Bot,
    host_id: int,
    admin_id: int,
    *,
    visit_id: int,
    user_name: str,
    user_username: str | None,
    night_date: str,
    night_location: str,
    price: int,
) -> None:
    """Уведомляет хоста и админа о заявке на разовое посещение."""
    username = f" (@{user_username})" if user_username else ""
    text = (
        f"💳 <b>Заявка на разовое посещение</b>\n\n"
        f"👤 {user_name}{username}\n"
        f"📅 {fmt_date(night_date)} • {night_location}\n"
        f"💰 {price} ₽\n\n"
        f"Подтвердите оплату:"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Подтвердить",
              callback_data=f"sv_approve:{visit_id}")
    kb.button(text="❌ Отклонить",
              callback_data=f"sv_reject:{visit_id}")
    kb.adjust(1)
    reply_markup = kb.as_markup()

    for uid in {host_id, admin_id}:
        if uid:
            await _safe_send(bot, uid, text, reply_markup)


async def notify_single_visit_approved(
    bot: Bot,
    user_id: int,
    *,
    night_date: str,
    night_location: str,
) -> None:
    text = (
        f"✅ <b>Разовое посещение подтверждено</b>\n\n"
        f"📅 {fmt_date(night_date)} • {night_location}\n\n"
        f"Теперь вы можете записываться на игры этой игротеки."
    )
    await _safe_send(bot, user_id, text)


async def notify_single_visit_rejected(
    bot: Bot,
    user_id: int,
    *,
    night_date: str,
    night_location: str,
) -> None:
    text = (
        f"❌ <b>Заявка на разовое посещение отклонена</b>\n\n"
        f"📅 {fmt_date(night_date)} • {night_location}\n\n"
        f"Если это ошибка — напишите организатору."
    )
    await _safe_send(bot, user_id, text)


# ---------- Подписки ----------

async def notify_subscription_request(
    bot: Bot,
    admin_id: int,
    *,
    req_id: int,
    user_name: str,
    user_username: str | None,
    requested_level: str,
    current_level: str,
    current_until: str | None,
    price: int,
    months: int = 1,
) -> None:
    username = f" (@{user_username})" if user_username else ""
    level_ru = "Проводник" if requested_level == "provodnik" else "Пассажир"
    cur_ru = {
        "host": "Хост", "provodnik": "Проводник",
        "passenger": "Пассажир", "guest": "Гость",
    }.get(current_level, current_level)

    until_str = ""
    if current_until:
        try:
            dt = datetime.fromisoformat(current_until)
            until_str = f" (до {dt.strftime('%d.%m.%Y')})"
        except (ValueError, TypeError):
            pass

    text = (
        f"👤 <b>Заявка на подписку</b>\n\n"
        f"Пользователь: {user_name}{username}\n"
        f"Сейчас: {cur_ru}{until_str}\n"
        f"Запрашивает: <b>{level_ru}</b> ({months} мес)\n"
        f"💰 Сумма: <b>{price} ₽</b>\n\n"
        f"Подтвердите:"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Подтвердить",
              callback_data=f"sub_approve:{req_id}")
    kb.button(text="❌ Отклонить",
              callback_data=f"sub_reject:{req_id}")
    kb.adjust(1)
    await _safe_send(bot, admin_id, text, kb.as_markup())

async def notify_subscription_approved(
    bot: Bot,
    user_id: int,
    *,
    level: str,
    until: str,
) -> None:
    level_ru = "Проводник" if level == "provodnik" else "Пассажир"
    try:
        dt = datetime.fromisoformat(until)
        until_str = dt.strftime("%d.%m.%Y")
    except (ValueError, TypeError):
        until_str = until
    text = (
        f"✅ <b>Подписка оформлена</b>\n\n"
        f"Уровень: <b>{level_ru}</b>\n"
        f"Действует до: {until_str}"
    )
    await _safe_send(bot, user_id, text)


async def notify_subscription_rejected(bot: Bot, user_id: int) -> None:
    text = (
        f"❌ <b>Заявка на подписку отклонена</b>\n\n"
        f"Если это ошибка — напишите организатору."
    )
    await _safe_send(bot, user_id, text)


async def notify_subscription_expiring(
    bot: Bot,
    user_id: int,
    *,
    level: str,
    until: str,
    days_left: int,
) -> None:
    level_ru = "Проводник" if level == "provodnik" else "Пассажир"
    try:
        dt = datetime.fromisoformat(until)
        until_str = dt.strftime("%d.%m.%Y")
    except (ValueError, TypeError):
        until_str = until
    text = (
        f"⏳ <b>Подписка истекает</b>\n\n"
        f"Уровень: {level_ru}\n"
        f"Действует до: {until_str} "
        f"(осталось {days_left} дн.)\n\n"
        f"Продлить: «👤 Подписка» в главном меню."
    )
    await _safe_send(bot, user_id, text)


async def notify_subscription_expired(bot: Bot, user_id: int) -> None:
    text = (
        f"❌ <b>Подписка истекла</b>\n\n"
        f"Уровень снижен до Гостя.\n\n"
        f"Оформить новую: «👤 Подписка» в главном меню."
    )
    await _safe_send(bot, user_id, text)