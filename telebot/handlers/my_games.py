from aiogram import Router, F
from aiogram.types import CallbackQuery

from database.db import db
from database.queries import (
    get_user_registrations_with_players,
    cancel_registration,
    cancel_all_user_registrations_for_night,
    delete_user_response_for_night,
    get_user,
)
from keyboards.menus import (
    main_menu,
    my_games_with_actions,
    confirm_cancel_night,
)
from utils import is_host_or_admin, fmt_date, safe_edit
from notifications import (
    notify_game_author_cancellation,
    notify_night_cancellations,
)

router = Router()


def _group_by_night(regs: list[dict]) -> list[dict]:
    """[{"night_id", "date", "location", "items": [...]}, ...]"""
    groups: dict[int, dict] = {}
    for r in regs:
        nid = r["night_id"]
        if nid not in groups:
            groups[nid] = {
                "night_id": nid,
                "date": r["date"],
                "location": r["location"],
                "items": [],
            }
        groups[nid]["items"].append(r)
    return list(groups.values())


def _players_block(r: dict, current_user_id: int) -> str:
    players = r.get("players", [])
    if not players:
        return "👥 Записаны: —"
    lines = []
    for p in players:
        name = p.get("first_name") or "Без имени"
        username = f" (@{p['username']})" if p.get("username") else ""
        if p.get("telegram_id") == current_user_id:
            lines.append("  • Вы")
        else:
            lines.append(f"  • {name}{username}")
    return "👥 Записаны:\n" + "\n".join(lines)


async def _render_my_games(call: CallbackQuery) -> None:
    regs = await get_user_registrations_with_players(call.from_user.id)
    is_host_user = await is_host_or_admin(call.from_user.id)
    user = await get_user(call.from_user.id)
    is_provodnik = bool(user and user["subscriber_level"] in ("provodnik", "host"))

    if not regs:
        await safe_edit(
            call.message,
            "У вас пока нет активных записей.",
            reply_markup=main_menu(is_host_user, call.from_user.id,
                                   is_provodnik=is_provodnik),
        )
        return

    groups = _group_by_night(regs)

    lines = ["🎲 <b>Мои записи</b>"]
    for g in groups:
        lines.append("")
        lines.append(f"📅 <b>{fmt_date(g['date'])}</b> · 📍 {g['location']}")
        for r in g["items"]:
            time_range = f"{r['time_start']}–{r['time_end'] or '?'}"
            lines.append(f"\n🕐 {time_range} · {r['title']}")
            lines.append(_players_block(r, call.from_user.id))

    text = "\n".join(lines).strip()
    if len(text) > 3900:
        text = text[:3890] + "\n\n<i>…список обрезан</i>"

    await safe_edit(
        call.message,
        text,
        parse_mode="HTML",
        reply_markup=my_games_with_actions(groups),
    )


@router.callback_query(F.data == "my_games")
async def show_my_games(call: CallbackQuery) -> None:
    await _render_my_games(call)
    await call.answer()


@router.callback_query(F.data.startswith("cancel_reg:"))
async def cancel_reg(call: CallbackQuery) -> None:
    reg_id = int(call.data.split(":")[1])

    cancelled = await cancel_registration(reg_id, call.from_user.id)
    if not cancelled:
        await call.answer("Не удалось снять запись", show_alert=True)
        return

    await call.answer("❌ Запись снята")

    user = await get_user(call.from_user.id)
    player_name = "Без имени"
    if user:
        name_parts = [user["first_name"] or "", user["last_name"] or ""]
        player_name = " ".join(p for p in name_parts if p).strip() or "Без имени"
        if user.get("username"):
            player_name += f" (@{user['username']})"

    await notify_game_author_cancellation(
        call.bot,
        cancelled["session_id"],
        call.from_user.id,
        game_title=cancelled["game_title"],
        date_str=cancelled["date"],
        location=cancelled["location"],
        time_start=cancelled["time_start"],
        time_end=cancelled["time_end"],
        slots_taken=cancelled["slots_taken"],
        max_slots=cancelled["max_slots"],
        player_name=player_name,
    )

    await _render_my_games(call)


@router.callback_query(F.data.startswith("cancel_night:"))
async def cancel_night_confirm(call: CallbackQuery) -> None:
    night_id = int(call.data.split(":")[1])
    regs = await get_user_registrations_with_players(call.from_user.id)
    count = sum(1 for r in regs if r["night_id"] == night_id)

    if count == 0:
        await call.answer("Нет записей на эту игротеку", show_alert=True)
        return

    await safe_edit(
        call.message,
        f"Снять все записи на этой игротеке?\n\n"
        f"Записей: <b>{count}</b>.\n\n"
        f"<i>Ответ на опрос этой игротеки тоже будет удалён.</i>",
        parse_mode="HTML",
        reply_markup=confirm_cancel_night(night_id, count),
    )
    await call.answer()


@router.callback_query(F.data.startswith("cancel_night_yes:"))
async def cancel_night_yes(call: CallbackQuery) -> None:
    night_id = int(call.data.split(":")[1])

    cancelled_list = await cancel_all_user_registrations_for_night(
        call.from_user.id, night_id
    )
    if not cancelled_list:
        await call.answer("Нет записей на эту игротеку", show_alert=True)
        return

    # NEW: удалить ответ на опрос (только при «снять все»)
    await delete_user_response_for_night(call.from_user.id, night_id)

    await call.answer(f"❌ Снято записей: {len(cancelled_list)}")

    user = await get_user(call.from_user.id)
    player_name = "Без имени"
    if user:
        name_parts = [user["first_name"] or "", user["last_name"] or ""]
        player_name = " ".join(p for p in name_parts if p).strip() or "Без имени"
        if user.get("username"):
            player_name += f" (@{user['username']})"

    # группировка по автору
    games_by_author: dict[int, list[dict]] = {}
    for c in cancelled_list:
        author_id = c.get("created_by_user_id") or 0
        games_by_author.setdefault(author_id, []).append({
            "game_title": c["game_title"],
            "time_start": c["time_start"],
            "time_end": c["time_end"],
        })

    await notify_night_cancellations(
        call.bot,
        call.from_user.id,
        date_str=cancelled_list[0]["date"],
        location=cancelled_list[0]["location"],
        games_by_author=games_by_author,
        player_name=player_name,
    )

    await _render_my_games(call)