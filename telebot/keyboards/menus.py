from datetime import datetime

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import (
    ADMIN_ID,
    SUBSCRIPTION_PRICE_PASSENGER,
    SUBSCRIPTION_PRICE_PROVODNIK,
    SUBSCRIPTION_TERMS,
)
from utils import subscription_price


def _fmt_date(iso_date: str) -> str:
    try:
        return datetime.strptime(iso_date, "%Y-%m-%d").strftime("%d.%m.%Y")
    except (ValueError, TypeError):
        return iso_date or "—"


def main_menu(is_host: bool, user_id: int | None = None,
              is_provodnik: bool = False) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="📅 Расписание", callback_data="schedule")
    kb.button(text="🎲 Мои записи", callback_data="my_games")
    kb.button(text="👤 Подписка", callback_data="subscription")
    if is_provodnik or is_host:
        kb.button(text="⭐ Вишлист", callback_data="wishlist")
    if is_host:
        kb.button(text="🎩 Меню организатора", callback_data="host_menu")
    if user_id is not None and user_id == ADMIN_ID:
        kb.button(text="❓ Справка по командам", callback_data="admin_help")
    kb.adjust(1)
    return kb.as_markup()


def admin_help_back() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ В главное меню", callback_data="back_main")
    kb.adjust(1)
    return kb.as_markup()


def nights_list(nights: list[dict]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for n in nights:
        lock = "🔒 " if not n.get("registration_open") else ""
        free_marker = "🆓" if n.get("is_free") else "💰"
        kb.button(
            text=f"{lock}{free_marker} {_fmt_date(n['date'])} • {n['location']} "
                 f"(игр: {n['sessions_count']})",
            callback_data=f"night:{n['id']}",
        )
    kb.button(text="⬅️ Назад", callback_data="back_main")
    kb.adjust(1)
    return kb.as_markup()


def session_card(session_id: int, night_id: int,
                 can_register: bool,
                 show_cancel: bool = False) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if can_register:
        kb.button(text="✅ Записаться", callback_data=f"reg:{session_id}")
    if show_cancel:
        kb.button(text="❌ Отменить запись",
                  callback_data=f"cancel_session:{session_id}")
    kb.button(text="⬅️ Назад", callback_data=f"night:{night_id}")
    kb.adjust(1)
    return kb.as_markup()


# ---------- Меню организатора ----------

def host_menu_with_nights(nights: list[dict],
                          own_ids: set[int] | None = None) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Создать игротеку", callback_data="host_create")
    kb.button(text="📚 Добавить игру в каталог", callback_data="host_add_game")
    kb.button(text="⭐ Вишлисты проводников", callback_data="host_wishlists")
    kb.button(text="🚃 Вагоны (столы)", callback_data="host_cars")

    for n in nights:
        is_own = own_ids is None or n["id"] in own_ids
        prefix = "🎩" if is_own else "👀"
        free_marker = "🆓" if n.get("is_free") else "💰"
        kb.button(
            text=f"{free_marker}{prefix} {_fmt_date(n['date'])} • {n['location']} "
                 f"(игр: {n['sessions_count']}, записей: {n['total_taken']})",
            callback_data=f"hn:{n['id']}",
        )

    kb.button(text="⬅️ Назад", callback_data="back_main")
    kb.adjust(1)
    return kb.as_markup()


def host_menu_empty() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Создать игротеку", callback_data="host_create")
    kb.button(text="📚 Добавить игру в каталог", callback_data="host_add_game")
    kb.button(text="⭐ Вишлисты проводников", callback_data="host_wishlists")
    kb.button(text="🚃 Вагоны (столы)", callback_data="host_cars")
    kb.button(text="⬅️ Назад", callback_data="back_main")
    kb.adjust(1)
    return kb.as_markup()


# ---------- Клавиатуры хоста ----------

def host_night_card(night_id: int, is_owner: bool = True) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Добавить игру", callback_data=f"hn_add:{night_id}")
    kb.button(text="🎲 Управление играми", callback_data=f"hn_sessions:{night_id}")
    if is_owner:
        kb.button(text="📅 Изменить дату", callback_data=f"hn_date:{night_id}")
        kb.button(text="📍 Изменить место", callback_data=f"hn_loc:{night_id}")
        kb.button(text="🗑 Удалить игротеку", callback_data=f"hn_del:{night_id}")
    kb.button(text="⬅️ К списку", callback_data="host_menu")
    kb.adjust(1)
    return kb.as_markup()


def host_night_card_with_poll(night_id: int, is_owner: bool = True,
                              has_active_poll: bool = False,
                              has_any_poll: bool = False,
                              registration_open: bool = False) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Добавить игру", callback_data=f"hn_add:{night_id}")
    kb.button(text="🎲 Управление играми", callback_data=f"hn_sessions:{night_id}")

    if is_owner and not registration_open:
        kb.button(text="🔓 Открыть запись",
                  callback_data=f"night_open:{night_id}")

    if has_active_poll:
        kb.button(text="📊 Результаты опроса",
                  callback_data=f"poll_results:{night_id}")
        kb.button(text="🔒 Закрыть опрос",
                  callback_data=f"poll_close:{night_id}")
    elif has_any_poll:
        kb.button(text="📊 Результаты опроса",
                  callback_data=f"poll_results:{night_id}")
        kb.button(text="📊 Создать новый опрос",
                  callback_data=f"poll_create:{night_id}")
    else:
        kb.button(text="📊 Создать опрос о времени",
                  callback_data=f"poll_create:{night_id}")

    if is_owner:
        kb.button(text="📅 Изменить дату", callback_data=f"hn_date:{night_id}")
        kb.button(text="📍 Изменить место", callback_data=f"hn_loc:{night_id}")
        kb.button(text="🗑 Удалить игротеку", callback_data=f"hn_del:{night_id}")
    kb.button(text="⬅️ К списку", callback_data="host_menu")
    kb.adjust(1)
    return kb.as_markup()


def host_sessions_list(night_id: int, sessions: list[dict],
                       can_delete_all: bool = False,
                       user_id: int | None = None) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for s in sessions:
        can_edit = (
            can_delete_all
            or (user_id is not None and s.get("created_by_user_id") == user_id)
        )
        prefix = "✏️" if can_edit else "•"
        callback = f"hs_edit:{s['id']}" if can_edit else "noop"
        kb.button(
            text=f"{prefix} {s['time_start']} — {s['game_title']} "
                 f"({s['slots_taken']}/{s['max_slots']})",
            callback_data=callback,
        )
    kb.button(text="➕ Добавить игру", callback_data=f"hn_add:{night_id}")
    kb.button(text="⬅️ К игротеке", callback_data=f"hn:{night_id}")
    kb.adjust(1)
    return kb.as_markup()


def confirm_delete_night(night_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🗑 Да, удалить", callback_data=f"hn_del_yes:{night_id}")
    kb.button(text="⬅️ Отмена", callback_data=f"hn:{night_id}")
    kb.adjust(1)
    return kb.as_markup()


def confirm_delete_session(session_id: int, night_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🗑 Да, удалить", callback_data=f"hs_del_yes:{session_id}")
    kb.button(text="⬅️ Отмена", callback_data=f"hn_sessions:{night_id}")
    kb.adjust(1)
    return kb.as_markup()


def cancel_edit(night_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="❌ Отмена", callback_data=f"hn:{night_id}")
    kb.adjust(1)
    return kb.as_markup()


# ---------- Поиск игр ----------

def games_search_results(night_id: int,
                         games: list[dict],
                         prefix: str = "addgame") -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for g in games:
        kb.button(
            text=g["title"],
            callback_data=f"{prefix}:{g['id']}",
        )
    kb.button(text="🔍 Искать снова", callback_data=f"hn_add:{night_id}")
    kb.button(text="❌ Отмена", callback_data=f"hn_sessions:{night_id}")
    kb.adjust(1)
    return kb.as_markup()


def games_search_create(games: list[dict]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for g in games:
        kb.button(
            text=g["title"],
            callback_data=f"pickgame:{g['id']}",
        )
    kb.button(text="🔍 Искать снова", callback_data="host_create_search_again")
    kb.button(text="❌ Отмена", callback_data="host_cancel")
    kb.adjust(1)
    return kb.as_markup()


def search_prompt_keyboard(cancel_callback: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="❌ Отмена", callback_data=cancel_callback)
    kb.adjust(1)
    return kb.as_markup()


# ---------- Ввод времени и мест ----------

def time_start_picker() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for hour in range(10, 24):
        t = f"{hour:02d}:00"
        kb.button(text=t, callback_data=f"pickstart:{t}")
    kb.button(text="✏️ Ввести вручную", callback_data="pickstart:manual")
    kb.adjust(4)
    return kb.as_markup()


def duration_picker(game: dict) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    dmin = game.get("duration_min") or 0
    dmax = game.get("duration_max") or 999

    for hours in range(1, 7):
        minutes = hours * 60
        label = f"{hours} ч"
        if dmin <= minutes <= dmax:
            label += " ✓"
        kb.button(text=label, callback_data=f"pickdur:{minutes}")

    kb.button(text="✏️ Ввести вручную", callback_data="pickdur:manual")
    kb.adjust(3)
    return kb.as_markup()


def slots_picker_autofill(game: dict,
                          default_slots: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()

    kb.button(
        text=f"✅ Поставить {default_slots} мест",
        callback_data=f"pickslots:{default_slots}",
    )

    min_p = game.get("min_players") or 1
    max_p = game.get("max_players") or default_slots
    for n in range(min_p, max_p + 1):
        if n == default_slots:
            continue
        kb.button(text=f"{n} мест", callback_data=f"pickslots:{n}")

    kb.button(text="✏️ Ввести вручную", callback_data="pickslots:manual")
    kb.adjust(1)
    return kb.as_markup()


# ---------- Опрос о времени ----------

def poll_time_grid(prefix: str, start_hour: int = 10,
                   end_hour: int = 23) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for hour in range(start_hour, end_hour + 1):
        t = f"{hour:02d}:00"
        kb.button(text=t, callback_data=f"{prefix}:{t}")
    kb.button(text="❌ Не смогу прийти", callback_data="poll_unavailable")
    kb.button(text="⬅️ Отмена", callback_data="back_main")
    kb.adjust(4)
    return kb.as_markup()


def poll_time_grid_after(prefix: str, after: str,
                         start_hour: int = 10,
                         end_hour: int = 23) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    after_h = int(after.split(":")[0])
    for hour in range(max(start_hour, after_h + 1), end_hour + 1):
        t = f"{hour:02d}:00"
        kb.button(text=t, callback_data=f"{prefix}:{t}")
    kb.button(text="❌ Отмена", callback_data="back_main")
    kb.adjust(4)
    return kb.as_markup()


# ---------- Вишлист ----------

def wishlist_view(items: list[dict], is_full: bool,
                  show_summary: bool = True) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if not is_full:
        kb.button(text="➕ Добавить игру", callback_data="wishlist_add")
    for item in items:
        kb.button(
            text=f"🗑 {item['title']}",
            callback_data=f"wishlist_remove:{item['id']}",
        )
    if show_summary:
        kb.button(text="📊 Сводка", callback_data="wishlist_summary")
    kb.button(text="⬅️ Назад", callback_data="back_main")
    kb.adjust(1)
    return kb.as_markup()


def wishlist_search_results(games: list[dict]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for g in games:
        kb.button(
            text=g["title"],
            callback_data=f"wishlist_pick:{g['id']}",
        )
    kb.button(text="🔍 Искать снова", callback_data="wishlist_add")
    kb.button(text="❌ Отмена", callback_data="wishlist")
    kb.adjust(1)
    return kb.as_markup()


def host_wishlists(items: list[dict]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for item in items:
        name = item["first_name"] or "Без имени"
        kb.button(
            text=f"🗑 {name}: {item['title']}",
            callback_data=f"host_wishlist_close:{item['id']}",
        )
    kb.button(text="⬅️ Назад", callback_data="host_menu")
    kb.adjust(1)
    return kb.as_markup()


def close_reason_picker(item_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Поиграл",
              callback_data=f"wishlist_close:{item_id}:played")
    kb.button(text="🚫 Неактуально",
              callback_data=f"wishlist_close:{item_id}:irrelevant")
    kb.button(text="⬅️ Отмена", callback_data="host_wishlists")
    kb.adjust(1)
    return kb.as_markup()


# ---------- Вагоны (столы) ----------

def host_cars_menu(cars: list[dict], night_id: int | None = None) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if night_id is not None:
        kb.button(text="➕ Создать вагон",
                  callback_data=f"host_car_create:{night_id}")
    for car in cars:
        kb.button(
            text=f"🚃 {car['title']}",
            callback_data=f"host_car:{car['id']}",
        )
    kb.button(text="⬅️ Назад", callback_data="host_menu")
    kb.adjust(1)
    return kb.as_markup()


def host_car_card(car_id: int, has_sessions: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Привязать игру",
              callback_data=f"host_car_attach:{car_id}")
    if has_sessions:
        kb.button(text="🔓 Отвязать все игры",
                  callback_data=f"host_car_detach_all:{car_id}")
    kb.button(text="🗑 Удалить вагон",
              callback_data=f"host_car_del:{car_id}")
    kb.button(text="⬅️ К вагонам", callback_data="host_cars")
    kb.adjust(1)
    return kb.as_markup()


def confirm_delete_car(car_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🗑 Да, удалить", callback_data=f"host_car_del_yes:{car_id}")
    kb.button(text="⬅️ Отмена", callback_data=f"host_car:{car_id}")
    kb.adjust(1)
    return kb.as_markup()


def car_sessions_picker(car_id: int, sessions: list[dict]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for s in sessions:
        kb.button(
            text=f"{s['time_start']} — {s['game_title']}",
            callback_data=f"host_car_pick_session:{car_id}:{s['id']}",
        )
    kb.button(text="⬅️ Отмена", callback_data=f"host_car:{car_id}")
    kb.adjust(1)
    return kb.as_markup()

def my_games_with_actions(groups: list[dict]) -> InlineKeyboardMarkup:
    """groups: [{"night_id": ..., "date": ..., "location": ...,
                 "items": [{"reg_id": ..., "time_start": ...,
                            "time_end": ..., "title": ...}, ...]}, ...]"""
    kb = InlineKeyboardBuilder()
    for g in groups:
        kb.button(
            text=f"🗑 Снять все: {_fmt_date(g['date'])} • {g['location']}",
            callback_data=f"cancel_night:{g['night_id']}",
        )
        for r in g["items"]:
            kb.button(
                text=f"❌ {r['time_start']} — {r['title']}",
                callback_data=f"cancel_reg:{r['reg_id']}",
            )
    kb.button(text="⬅️ Назад", callback_data="back_main")
    kb.adjust(1)
    return kb.as_markup()


def confirm_cancel_night(night_id: int, count: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(
        text=f"✅ Да, снять все ({count})",
        callback_data=f"cancel_night_yes:{night_id}",
    )
    kb.button(text="❌ Нет", callback_data="my_games")
    kb.adjust(1)
    return kb.as_markup()

# ---------- Подписка ----------


def subscription_card(level: str, until: str | None,
                      days_left: int | None,
                      has_pending: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()

    if has_pending:
        kb.button(text="⏳ Заявка на рассмотрении", callback_data="noop")
    else:
        # кнопки сроков (для всех уровней — 1/3/6/12)
        for months, discount in SUBSCRIPTION_TERMS:
            label = f"{months} мес"
            if discount > 0:
                label += f" (−{int(discount * 100)}%)"
            kb.button(
                text=label,
                callback_data=f"sub_term:{months}",
            )

    kb.button(text="⬅️ Назад", callback_data="back_main")
    kb.adjust(1)
    return kb.as_markup()

def subscription_level_picker(months: int, level: str) -> InlineKeyboardMarkup:
    """Выбор уровня после выбора срока (с ценами)."""
    kb = InlineKeyboardBuilder()

    if level == "guest":
        price_p = subscription_price("passenger", months)
        price_v = subscription_price("provodnik", months)
        kb.button(
            text=f"Оформить «Пассажир» — {price_p} ₽",
            callback_data=f"sub_request:passenger:{months}",
        )
        kb.button(
            text=f"Оформить «Проводник» — {price_v} ₽",
            callback_data=f"sub_request:provodnik:{months}",
        )
    elif level == "passenger":
        price_p = subscription_price("passenger", months)
        price_v = subscription_price("provodnik", months)
        kb.button(
            text=f"🔄 Продлить «Пассажир» — {price_p} ₽",
            callback_data=f"sub_request:passenger:{months}",
        )
        kb.button(
            text=f"⬆️ Повысить до «Проводник» — {price_v} ₽",
            callback_data=f"sub_request:provodnik:{months}",
        )
    elif level == "provodnik":
        price_v = subscription_price("provodnik", months)
        kb.button(
            text=f"🔄 Продлить «Проводник» — {price_v} ₽",
            callback_data=f"sub_request:provodnik:{months}",
        )

    kb.button(text="⬅️ Назад", callback_data="subscription")
    kb.adjust(1)
    return kb.as_markup()