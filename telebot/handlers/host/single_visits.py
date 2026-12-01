from aiogram import Router, F
from aiogram.types import CallbackQuery

from config import ADMIN_ID
from database.queries import (
    get_single_visit_by_id,
    approve_single_visit,
    reject_single_visit,
    list_single_visits_for_night,
)
from utils import is_admin, is_host_or_admin, fmt_date, safe_edit
from notifications import (
    notify_single_visit_approved,
    notify_single_visit_rejected,
)

router = Router()


async def _can_manage_visit(user_id: int, visit: dict) -> bool:
    if is_admin(user_id):
        return True
    from database.queries import get_night
    night = await get_night(visit["game_night_id"])
    return bool(night and night["host_telegram_id"] == user_id)


@router.callback_query(F.data.startswith("sv_approve:"))
async def sv_approve(call: CallbackQuery) -> None:
    visit_id = int(call.data.split(":")[1])
    visit = await get_single_visit_by_id(visit_id)
    if not visit:
        await call.answer("Заявка не найдена", show_alert=True)
        return
    if not await _can_manage_visit(call.from_user.id, visit):
        await call.answer("Нет доступа", show_alert=True)
        return

    result = await approve_single_visit(visit_id, call.from_user.id)
    if not result:
        await call.answer("Заявка уже обработана", show_alert=True)
        return

    await call.answer("✅ Подтверждено")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await notify_single_visit_approved(
        call.bot,
        result["user_id"],
        night_date=result["date"],
        night_location=result["location"],
    )


@router.callback_query(F.data.startswith("sv_reject:"))
async def sv_reject(call: CallbackQuery) -> None:
    visit_id = int(call.data.split(":")[1])
    visit = await get_single_visit_by_id(visit_id)
    if not visit:
        await call.answer("Заявка не найдена", show_alert=True)
        return
    if not await _can_manage_visit(call.from_user.id, visit):
        await call.answer("Нет доступа", show_alert=True)
        return

    result = await reject_single_visit(visit_id, call.from_user.id)
    if not result:
        await call.answer("Заявка уже обработана", show_alert=True)
        return

    await call.answer("❌ Отклонено")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    await notify_single_visit_rejected(
        call.bot,
        result["user_id"],
        night_date=result["date"],
        night_location=result["location"],
    )