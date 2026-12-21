from datetime import UTC, datetime, timedelta

from config import ADMIN_ID
from database.db import db
from time_utils import club_now, session_datetime

# ---------- Пользователи ----------

async def ensure_user(telegram_id: int, username: str | None,
                      first_name: str | None, last_name: str | None) -> None:
    await db.conn.execute(
        """INSERT INTO users (telegram_id, username, first_name, last_name, is_approved)
           VALUES (?, ?, ?, ?, 0)
           ON CONFLICT(telegram_id) DO UPDATE SET
               username   = excluded.username,
               first_name = excluded.first_name,
               last_name  = excluded.last_name""",
        (telegram_id, username, first_name, last_name),
    )
    await db.conn.commit()


async def get_user(telegram_id: int) -> dict | None:
    async with db.conn.execute(
        "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
    ) as cur:
        row = await cur.fetchone()
    if not row:
        return None
    user = dict(row)

    # NEW: авто-снижение при истечении
    until = user.get("subscriber_until")
    if (until and user["subscriber_level"] in ("provodnik", "passenger")):
        try:
            dt = datetime.fromisoformat(until)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            if dt < club_now():
                await db.conn.execute(
                    "UPDATE users SET subscriber_level = 'guest', "
                    "subscriber_until = NULL WHERE telegram_id = ?",
                    (telegram_id,),
                )
                await db.conn.commit()
                user["subscriber_level"] = "guest"
                user["subscriber_until"] = None
        except (ValueError, TypeError):
            pass

    return user


async def set_user_level(telegram_id: int, level: str) -> None:
    if level not in ("host", "provodnik", "passenger", "guest"):
        raise ValueError(f"Недопустимый уровень: {level}")
    await db.conn.execute(
        "UPDATE users SET subscriber_level = ? WHERE telegram_id = ?",
        (level, telegram_id),
    )
    await db.conn.commit()


async def approve_user(telegram_id: int) -> bool:
    cur = await db.conn.execute(
        "UPDATE users SET is_approved = 1 WHERE telegram_id = ?",
        (telegram_id,),
    )
    await db.conn.commit()
    return cur.rowcount > 0


async def revoke_user(telegram_id: int) -> bool:
    cur = await db.conn.execute(
        "UPDATE users SET is_approved = 0 WHERE telegram_id = ?",
        (telegram_id,),
    )
    await db.conn.commit()
    return cur.rowcount > 0


async def list_pending_users() -> list[dict]:
    async with db.conn.execute(
        """SELECT telegram_id, username, first_name, last_name, created_at
           FROM users
           WHERE is_approved = 0
           ORDER BY created_at"""
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


# ---------- Каталог игр ----------

async def list_games() -> list[dict]:
    async with db.conn.execute(
        """SELECT g.*,
                  u.username    AS owner_username,
                  u.first_name  AS owner_first_name,
                  u.last_name   AS owner_last_name
           FROM games g
           LEFT JOIN users u ON u.telegram_id = g.owner_user_id
           ORDER BY g.title"""
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def get_game(game_id: int) -> dict | None:
    async with db.conn.execute(
        """SELECT g.*,
                  u.username    AS owner_username,
                  u.first_name  AS owner_first_name,
                  u.last_name   AS owner_last_name
           FROM games g
           LEFT JOIN users u ON u.telegram_id = g.owner_user_id
           WHERE g.id = ?""",
        (game_id,),
    ) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


async def search_games(query: str, limit: int = 10) -> list[dict]:
    q = query.strip().lower()
    if not q:
        return []

    async with db.conn.execute(
        """SELECT g.*,
                  u.username    AS owner_username,
                  u.first_name  AS owner_first_name,
                  u.last_name   AS owner_last_name
           FROM games g
           LEFT JOIN users u ON u.telegram_id = g.owner_user_id
           ORDER BY g.title"""
    ) as cur:
        games = [dict(r) for r in await cur.fetchall()]

    words = [w for w in q.split() if w]
    scored: list[tuple[int, int, dict]] = []
    for g in games:
        title = (g["title"] or "").lower()
        if not all(w in title for w in words):
            continue
        if title == q:
            rank = 0
        elif title.startswith(q):
            rank = 1
        elif any(w in title.split() for w in words):
            rank = 2
        else:
            rank = 3
        scored.append((rank, len(title), g))

    scored.sort(key=lambda x: (x[0], x[1], x[2]["title"]))
    return [g for _, _, g in scored[:limit]]


async def create_game(
    title: str,
    genre: str | None,
    min_players: int,
    max_players: int,
    duration_min: int,
    duration_max: int,
    is_subscriber_only: int,
    owner_user_id: int | None,
    owner_label: str,
) -> int:
    cur = await db.conn.execute(
        """INSERT INTO games
           (title, genre, min_players, max_players,
            duration_min, duration_max, is_subscriber_only,
            owner_user_id, owner)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (title, genre, min_players, max_players,
         duration_min, duration_max, is_subscriber_only,
         owner_user_id, owner_label),
    )
    await db.conn.commit()
    return cur.lastrowid


async def game_title_exists(title: str) -> bool:
    async with db.conn.execute(
        "SELECT 1 FROM games WHERE LOWER(title) = LOWER(?) LIMIT 1",
        (title,),
    ) as cur:
        return await cur.fetchone() is not None


# ---------- Игротеки и сессии ----------

async def create_game_night(date: str, location: str,
                            host_telegram_id: int,
                            is_free: int = 0) -> int:
    cur = await db.conn.execute(
        """INSERT INTO game_nights (date, location, host_telegram_id, is_free)
           VALUES (?, ?, ?, ?)""",
        (date, location, host_telegram_id, is_free),
    )
    await db.conn.commit()
    return cur.lastrowid


async def add_session(
    game_night_id: int,
    game_id: int,
    time_start: str,
    time_end: str | None,
    max_slots: int,
    created_by_user_id: int | None = None,
    registration_opens_at: str | None = None,
    registration_min_level: str = "passenger",
    registration_approved: int = 1,
    car_id: int | None = None,
) -> int:
    cur = await db.conn.execute(
        """INSERT INTO game_sessions
           (game_night_id, game_id, time_start, time_end, max_slots,
            created_by_user_id, registration_opens_at,
            registration_min_level, registration_approved, car_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (game_night_id, game_id, time_start, time_end, max_slots,
         created_by_user_id, registration_opens_at,
         registration_min_level, registration_approved, car_id),
    )
    await db.conn.commit()
    return cur.lastrowid


async def list_upcoming_nights() -> list[dict]:
    async with db.conn.execute(
        """SELECT gn.id, gn.date, gn.location,
                  gn.is_free,
                  gn.registration_open,
                  COUNT(gs.id) AS sessions_count
           FROM game_nights gn
           LEFT JOIN game_sessions gs ON gs.game_night_id = gn.id
           WHERE gn.date >= date('now')
           GROUP BY gn.id
           ORDER BY gn.date"""
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def list_all_upcoming_nights() -> list[dict]:
    async with db.conn.execute(
        """SELECT gn.id, gn.date, gn.location,
                  gn.host_telegram_id,
                  gn.is_free,
                  gn.registration_open,
                  COUNT(gs.id) AS sessions_count,
                  COALESCE(SUM(gs.slots_taken), 0) AS total_taken
           FROM game_nights gn
           LEFT JOIN game_sessions gs ON gs.game_night_id = gn.id
           WHERE gn.date >= date('now')
           GROUP BY gn.id
           ORDER BY gn.date"""
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def get_night_sessions(night_id: int) -> list[dict]:
    async with db.conn.execute(
        """SELECT gs.id, gs.time_start, gs.time_end, gs.max_slots,
                  gs.slots_taken,
                  (gs.max_slots - gs.slots_taken) AS free_slots,
                  gs.registration_opens_at,
                  gs.registration_min_level,
                  gs.registration_approved,
                  gs.car_id,
                  g.title, g.genre, g.min_players, g.max_players,
                  g.duration_min, g.duration_max, g.is_subscriber_only
           FROM game_sessions gs
           JOIN games g ON g.id = gs.game_id
           WHERE gs.game_night_id = ?
           ORDER BY (gs.car_id IS NULL) DESC, gs.car_id, gs.time_start""",
        (night_id,),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def get_night_sessions_with_conflicts(
    night_id: int, user_id: int
) -> list[dict]:
    async with db.conn.execute(
        """SELECT gs.id, gs.time_start, gs.time_end,
                  gs.max_slots, gs.slots_taken,
                  (gs.max_slots - gs.slots_taken) AS free_slots,
                  gs.registration_opens_at,
                  gs.registration_min_level,
                  gs.registration_approved,
                  gs.car_id,
                  gs.created_by_user_id,
                  ua.first_name AS author_first_name,
                  ua.username   AS author_username,
                  g.title, g.genre, g.min_players, g.max_players,
                  g.duration_min, g.duration_max, g.is_subscriber_only,
                  gn.date,
                  gn.host_telegram_id,
                  CASE WHEN EXISTS (
                      SELECT 1
                      FROM registrations r2
                      JOIN game_sessions gs2 ON gs2.id = r2.session_id
                      JOIN game_nights  gn2  ON gn2.id = gs2.game_night_id
                      WHERE r2.user_telegram_id = ?
                        AND gn2.date = gn.date
                        AND gs2.id != gs.id
                        AND gs2.time_start < COALESCE(gs.time_end, gs.time_start)
                        AND gs.time_start < COALESCE(gs2.time_end, gs2.time_start)
                  ) THEN 1 ELSE 0 END AS conflict
           FROM game_sessions gs
           JOIN games g        ON g.id  = gs.game_id
           JOIN game_nights gn ON gn.id = gs.game_night_id
           LEFT JOIN users ua  ON ua.telegram_id = gs.created_by_user_id
           WHERE gs.game_night_id = ?
           ORDER BY (gs.car_id IS NULL) DESC, gs.car_id, gs.time_start""",
        (user_id, night_id),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def get_session(session_id: int) -> dict | None:
    async with db.conn.execute(
        """SELECT gs.*, g.title, g.genre, g.owner,
                  g.min_players, g.max_players,
                  g.is_subscriber_only,
                  gn.id AS night_id,
                  gn.date, gn.location,
                  gn.is_free,
                  gn.registration_open,
                  (gs.max_slots - gs.slots_taken) AS free_slots
           FROM game_sessions gs
           JOIN games g       ON g.id  = gs.game_id
           JOIN game_nights gn ON gn.id = gs.game_night_id
           WHERE gs.id = ?""",
        (session_id,),
    ) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_session_author(session_id: int) -> int | None:
    async with db.conn.execute(
        "SELECT created_by_user_id FROM game_sessions WHERE id = ?",
        (session_id,),
    ) as cur:
        row = await cur.fetchone()
        return row[0] if row else None


async def get_session_registrations_full(session_id: int) -> list[dict]:
    async with db.conn.execute(
        """SELECT u.telegram_id, u.first_name, u.last_name, u.username
           FROM registrations r
           JOIN users u ON u.telegram_id = r.user_telegram_id
           WHERE r.session_id = ?""",
        (session_id,),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def find_host_conflict(
    host_id: int,
    date: str,
    time_start: str,
    time_end: str | None,
    exclude_session_id: int | None = None,
) -> dict | None:
    end = time_end or time_start

    query = """
        SELECT gs.id, gs.time_start, gs.time_end,
               g.title AS game_title,
               gn.date, gn.location
        FROM game_sessions gs
        JOIN games g       ON g.id  = gs.game_id
        JOIN game_nights gn ON gn.id = gs.game_night_id
        WHERE gs.created_by_user_id = ?
          AND gn.date = ?
          AND gs.time_start < ?
          AND ? < COALESCE(gs.time_end, gs.time_start)
    """
    params: list = [host_id, date, end, time_start]

    if exclude_session_id is not None:
        query += " AND gs.id != ?"
        params.append(exclude_session_id)

    query += " LIMIT 1"

    async with db.conn.execute(query, params) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


async def find_session_conflict_for_user(
    session_id: int, user_id: int
) -> dict | None:
    async with db.conn.execute(
        """SELECT gs2.time_start, gs2.time_end,
                  g2.title AS game_title,
                  gn2.location
           FROM game_sessions gs1
           JOIN game_sessions gs2 ON gs2.game_night_id = gs1.game_night_id
           JOIN games g2        ON g2.id = gs2.game_id
           JOIN game_nights gn2 ON gn2.id = gs2.game_night_id
           JOIN registrations r ON r.session_id = gs2.id
           WHERE gs1.id = ?
             AND r.user_telegram_id = ?
             AND gs2.id != gs1.id
             AND gs2.time_start < COALESCE(gs1.time_end, gs1.time_start)
             AND gs1.time_start < COALESCE(gs2.time_end, gs2.time_start)
           LIMIT 1""",
        (session_id, user_id),
    ) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


# ---------- Окна открытия записи ----------

async def open_night_registration(night_id: int, opened_by: int) -> bool:
    async with db.conn.execute(
        "SELECT registration_open FROM game_nights WHERE id = ?",
        (night_id,),
    ) as cur:
        row = await cur.fetchone()

    if not row:
        return False
    if row["registration_open"]:
        return False

    await db.conn.execute(
        """UPDATE game_nights
           SET registration_open = 1,
               registration_opened_at = CURRENT_TIMESTAMP,
               registration_opened_by = ?
           WHERE id = ?""",
        (opened_by, night_id),
    )
    await db.conn.commit()
    return True


async def can_register_for_night(
    night_id: int, user_id: int
) -> tuple[bool, str]:
    night = await get_night(night_id)
    if not night:
        return False, "Игротека не найдена."

    user = await get_user(user_id)
    if not user:
        return False, "Пользователь не найден."

    level = user["subscriber_level"]

    if user_id == ADMIN_ID or level == "host":
        return True, ""

    if night["is_free"]:
        if not night["registration_open"]:
            return False, "Запись на эту игротеку ещё не открыта."
        return True, ""

    if level == "guest":
        if await has_approved_single_visit(user_id, night_id):
            # разовое посещение — как пассажир
            pass
        else:
            return (
                False,
                "Эта игротека платная — запись только для участников клуба "
                "(Пассажир и выше).",
            )

    if not night["registration_open"]:
        return False, "Запись на эту игротеку ещё не открыта."

    sessions = await get_night_sessions(night_id)
    if not sessions:
        return False, "В игротеке пока нет игр."

    earliest_time = min(s["time_start"] for s in sessions)
    session_dt = session_datetime(night["date"], earliest_time)
    if session_dt is None:
        return False, "Не удалось определить время игры."

    now = club_now()
    delta = session_dt - now

    if delta < timedelta(0):
        return False, "Игра уже началась."

    if level == "provodnik":
        return True, ""

    if delta <= timedelta(hours=8):
        return True, ""

    if await can_passengers_register_early(night_id):
        return True, ""

    return (
        False,
        f"Запись для пассажиров откроется за 8 часов до начала игры "
        f"({session_dt.strftime('%d.%m.%Y %H:%M')}) "
        f"или когда Проводники закончат записываться."
    )


async def get_users_for_registration_notification_by_levels(
    night_id: int, levels: list[str],
    exclude_unavailable_poll_id: int | None = None,
) -> list[dict]:
    night = await get_night(night_id)
    if not night:
        return []

    host_id = night["host_telegram_id"] or 0
    placeholders = ",".join("?" * len(levels))

    sql = f"""SELECT u.telegram_id, u.first_name, u.username, u.subscriber_level
              FROM users u
              WHERE u.is_approved = 1
                AND u.subscriber_level IN ({placeholders})
                AND u.telegram_id != ?
                AND u.telegram_id NOT IN (
                    SELECT r.user_telegram_id
                    FROM registrations r
                    JOIN game_sessions gs ON gs.id = r.session_id
                    WHERE gs.game_night_id = ?
                )"""
    params: list = [*levels, host_id, night_id]

    if exclude_unavailable_poll_id is not None:
        sql += """ AND u.telegram_id NOT IN (
                      SELECT user_id FROM availability_responses
                      WHERE poll_id = ? AND status = 'unavailable'
                  )"""
        params.append(exclude_unavailable_poll_id)

    sql += " ORDER BY u.subscriber_level, u.first_name"

    async with db.conn.execute(sql, params) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def get_last_provodnik_registration_time(night_id: int) -> datetime | None:
    async with db.conn.execute(
        """SELECT MAX(r.registered_at) AS last_at
           FROM registrations r
           JOIN game_sessions gs ON gs.id = r.session_id
           JOIN users u ON u.telegram_id = r.user_telegram_id
           WHERE gs.game_night_id = ?
             AND u.subscriber_level IN ('provodnik', 'host')""",
        (night_id,),
    ) as cur:
        row = await cur.fetchone()

    if not row or not row["last_at"]:
        return None

    try:
        dt = datetime.fromisoformat(row["last_at"])
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    except (ValueError, TypeError):
        return None


async def can_passengers_register_early(night_id: int) -> bool:
    night = await get_night(night_id)
    if not night or not night["registration_open"]:
        return False

    sessions = await get_night_sessions(night_id)
    if not sessions:
        return False

    if all(s["free_slots"] <= 0 for s in sessions):
        return False

    async with db.conn.execute(
        """SELECT u.telegram_id
           FROM users u
           WHERE u.subscriber_level = 'provodnik'
             AND u.is_approved = 1
             AND u.telegram_id NOT IN (
                 SELECT r.user_telegram_id
                 FROM registrations r
                 JOIN game_sessions gs ON gs.id = r.session_id
                 WHERE gs.game_night_id = ?
             )""",
        (night_id,),
    ) as cur:
        available_provodniks = [row["telegram_id"] for row in await cur.fetchall()]

    poll = await get_last_poll_for_night(night_id)
    responses_by_user: dict[int, dict] = {}
    if poll:
        async with db.conn.execute(
            """SELECT user_id, status, time_from, time_to
               FROM availability_responses WHERE poll_id = ?""",
            (poll["id"],),
        ) as cur:
            for row in await cur.fetchall():
                responses_by_user[row["user_id"]] = dict(row)

    available_provodniks = [
        uid for uid in available_provodniks
        if responses_by_user.get(uid, {}).get("status") != "unavailable"
    ]

    if available_provodniks:
        for s in sessions:
            if s["free_slots"] <= 0:
                continue

            game_start_h = int(s["time_start"].split(":")[0])
            game_end_h = int((s["time_end"] or s["time_start"]).split(":")[0])

            for uid in available_provodniks:
                response = responses_by_user.get(uid)
                if response and response.get("status") == "available":
                    resp_from = int(response["time_from"].split(":")[0])
                    resp_to = int(response["time_to"].split(":")[0])
                    if not (resp_from <= game_start_h and game_end_h <= resp_to):
                        continue

                # NEW: доступный проводник = не записан в этой ночи →
                # конфликтов в этой ночи нет. Если он не исключён ответом
                # "available с неподходящим окном" — значит, "может" → блокирует.
                return False

    last_at = await get_last_provodnik_registration_time(night_id)
    if last_at is None:
        return False

    if club_now() - last_at < timedelta(minutes=15):
        return False

    return True


async def get_nights_for_passenger_notification() -> list[dict]:
    async with db.conn.execute(
        """SELECT gn.id, gn.date, gn.location, gn.is_free
           FROM game_nights gn
           WHERE gn.registration_open = 1
             AND gn.passenger_notified_at IS NULL
             AND gn.date >= date('now')"""
    ) as cur:
        nights = [dict(r) for r in await cur.fetchall()]

    result = []
    now = club_now()

    for n in nights:
        if n["is_free"]:
            result.append({**n, "early": True})
            continue

        sessions = await get_night_sessions(n["id"])
        if not sessions:
            continue

        earliest_time = min(s["time_start"] for s in sessions)
        session_dt = session_datetime(n["date"], earliest_time)
        if session_dt is None:
            continue

        delta = session_dt - now

        if timedelta(0) <= delta <= timedelta(hours=8):
            result.append({**n, "early": False})
            continue

        if await can_passengers_register_early(n["id"]):
            result.append({**n, "early": True})

    return result


async def mark_passenger_notified(night_id: int) -> None:
    await db.conn.execute(
        "UPDATE game_nights SET passenger_notified_at = CURRENT_TIMESTAMP "
        "WHERE id = ?",
        (night_id,),
    )
    await db.conn.commit()


# ---------- Записи на игры ----------

async def register_for_session(session_id: int, user_id: int) -> tuple[bool, str]:
    try:
        await db.conn.execute("BEGIN")

        async with db.conn.execute(
            """SELECT gs.max_slots, gs.slots_taken,
                      gs.time_start, gs.time_end,
                      gs.game_night_id,
                      gs.registration_opens_at,
                      gs.registration_min_level,
                      gs.registration_approved,
                      gn.date,
                      gn.is_free,
                      g.is_subscriber_only,
                      u.subscriber_level
               FROM game_sessions gs
               JOIN games g       ON g.id  = gs.game_id
               JOIN game_nights gn ON gn.id = gs.game_night_id
               JOIN users u       ON u.telegram_id = ?
               WHERE gs.id = ?""",
            (user_id, session_id),
        ) as cur:
            row = await cur.fetchone()

        if row is None:
            await db.conn.rollback()
            return False, "Сессия не найдена или пользователь не зарегистрирован."

        can, reason = await can_register_for_night(row["game_night_id"], user_id)
        if not can:
            await db.conn.rollback()
            return False, reason

        if row["is_subscriber_only"] and row["subscriber_level"] not in ("provodnik", "host"):
            await db.conn.rollback()
            return False, "Эта игра доступна только подписчикам уровня «Проводник»."

        if (not row["is_free"]
                and row["registration_min_level"] == "provodnik"
                and row["subscriber_level"] == "passenger"):
            await db.conn.rollback()
            return False, "Запись на эту игру доступна только с уровня «Проводник»."

        if row["slots_taken"] >= row["max_slots"]:
            await db.conn.rollback()
            return False, "Свободных мест больше нет."

        async with db.conn.execute(
            "SELECT 1 FROM registrations WHERE session_id = ? AND user_telegram_id = ?",
            (session_id, user_id),
        ) as cur:
            exists = await cur.fetchone()

        if exists:
            await db.conn.rollback()
            return False, "Вы уже записаны на эту игру."

        async with db.conn.execute(
            """SELECT gs.time_start, gs.time_end,
                      g.title AS game_title,
                      gn.location
               FROM registrations r
               JOIN game_sessions gs ON gs.id = r.session_id
               JOIN games g       ON g.id  = gs.game_id
               JOIN game_nights gn ON gn.id = gs.game_night_id
               WHERE r.user_telegram_id = ?
                 AND gn.date = ?
                 AND gs.id != ?
                 AND gs.time_start < ?
                 AND ? < COALESCE(gs.time_end, gs.time_start)
               LIMIT 1""",
            (user_id, row["date"], session_id,
             row["time_end"] or row["time_start"], row["time_start"]),
        ) as cur:
            conflict = await cur.fetchone()

        if conflict:
            await db.conn.rollback()
            c_start = conflict["time_start"]
            c_end = conflict["time_end"] or "?"
            return (
                False,
                f"⏰ Конфликт по времени: вы уже записаны на "
                f"«{conflict['game_title']}» "
                f"({c_start}–{c_end}, {conflict['location']}). "
                f"Сначала отмените ту запись."
            )

        await db.conn.execute(
            "INSERT INTO registrations (session_id, user_telegram_id) VALUES (?, ?)",
            (session_id, user_id),
        )
        await db.conn.execute(
            "UPDATE game_sessions SET slots_taken = slots_taken + 1 WHERE id = ?",
            (session_id,),
        )
        await db.conn.commit()
        return True, "Вы успешно записаны!"
    except Exception as e:
        await db.conn.rollback()
        return False, f"Ошибка записи: {e}"


async def list_user_registrations(user_id: int) -> list[dict]:
    async with db.conn.execute(
        """SELECT r.id AS reg_id, gs.id AS session_id,
                  gs.time_start, gs.time_end,
                  gn.date, gn.location,
                  g.title, g.genre
           FROM registrations r
           JOIN game_sessions gs ON gs.id = r.session_id
           JOIN game_nights  gn ON gn.id = gs.game_night_id
           JOIN games        g  ON g.id  = gs.game_id
           WHERE r.user_telegram_id = ?
             AND gn.date >= date('now')
           ORDER BY gn.date, gs.time_start""",
        (user_id,),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def cancel_registration(reg_id: int, user_id: int) -> dict | None:
    async with db.conn.execute(
        """SELECT r.session_id,
                  gs.time_start, gs.time_end,
                  gs.max_slots,
                  g.title AS game_title,
                  gn.date, gn.location
           FROM registrations r
           JOIN game_sessions gs ON gs.id = r.session_id
           JOIN games g        ON g.id  = gs.game_id
           JOIN game_nights gn ON gn.id = gs.game_night_id
           WHERE r.id = ? AND r.user_telegram_id = ?""",
        (reg_id, user_id),
    ) as cur:
        row = await cur.fetchone()

    if not row:
        return None

    session_id = row["session_id"]

    await db.conn.execute("DELETE FROM registrations WHERE id = ?", (reg_id,))
    await db.conn.execute(
        "UPDATE game_sessions SET slots_taken = slots_taken - 1 WHERE id = ?",
        (session_id,),
    )
    await db.conn.commit()

    async with db.conn.execute(
        "SELECT slots_taken FROM game_sessions WHERE id = ?",
        (session_id,),
    ) as cur:
        row2 = await cur.fetchone()

    return {
        "session_id": session_id,
        "game_title": row["game_title"],
        "date": row["date"],
        "location": row["location"],
        "time_start": row["time_start"],
        "time_end": row["time_end"],
        "slots_taken": row2["slots_taken"] if row2 else 0,
        "max_slots": row["max_slots"],
    }


# ---------- Управление игротеками ----------

async def get_night(night_id: int) -> dict | None:
    async with db.conn.execute(
        """SELECT gn.id, gn.date, gn.location, gn.host_telegram_id,
                  gn.is_free,
                  gn.registration_open,
                  gn.registration_opened_at,
                  gn.registration_opened_by,
                  gn.passenger_notified_at,
                  COUNT(gs.id) AS sessions_count,
                  COALESCE(SUM(gs.slots_taken), 0) AS total_taken
           FROM game_nights gn
           LEFT JOIN game_sessions gs ON gs.game_night_id = gn.id
           WHERE gn.id = ?
           GROUP BY gn.id""",
        (night_id,),
    ) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_night_sessions_for_edit(night_id: int) -> list[dict]:
    async with db.conn.execute(
        """SELECT gs.id, gs.time_start, gs.time_end,
                  gs.max_slots, gs.slots_taken,
                  gs.created_by_user_id,
                  gs.car_id,
                  g.title AS game_title
           FROM game_sessions gs
           JOIN games g ON g.id = gs.game_id
           WHERE gs.game_night_id = ?
           ORDER BY gs.time_start""",
        (night_id,),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def update_night_date(night_id: int, new_date: str) -> None:
    await db.conn.execute(
        "UPDATE game_nights SET date = ? WHERE id = ?",
        (new_date, night_id),
    )
    await db.conn.commit()


async def update_night_location(night_id: int, new_location: str) -> None:
    await db.conn.execute(
        "UPDATE game_nights SET location = ? WHERE id = ?",
        (new_location, night_id),
    )
    await db.conn.commit()


async def delete_night(night_id: int) -> None:
    await db.conn.execute("DELETE FROM game_nights WHERE id = ?", (night_id,))
    await db.conn.commit()


async def delete_session(session_id: int) -> None:
    await db.conn.execute("DELETE FROM game_sessions WHERE id = ?", (session_id,))
    await db.conn.commit()

async def update_session_max_slots(session_id: int, max_slots: int) -> tuple[bool, str]:
    """Обновляет max_slots. Возвращает (ok, reason).

    Проверки:
    - сессия существует;
    - max_slots >= slots_taken;
    - max_slots <= games.max_players (если задан).
    """
    async with db.conn.execute(
        """SELECT gs.slots_taken, g.max_players
           FROM game_sessions gs
           JOIN games g ON g.id = gs.game_id
           WHERE gs.id = ?""",
        (session_id,),
    ) as cur:
        row = await cur.fetchone()
    if not row:
        return False, "Сессия не найдена."

    slots_taken = row["slots_taken"] or 0
    max_players = row["max_players"]

    if max_slots < slots_taken:
        return False, f"Уже записано {slots_taken} чел. — нельзя меньше."

    if max_players and max_slots > max_players:
        return False, f"По правилам игры — не больше {max_players}."

    await db.conn.execute(
        "UPDATE game_sessions SET max_slots = ? WHERE id = ?",
        (max_slots, session_id),
    )
    await db.conn.commit()
    return True, ""


async def count_registrations_for_night(night_id: int) -> int:
    async with db.conn.execute(
        """SELECT COUNT(*) FROM registrations r
           JOIN game_sessions gs ON gs.id = r.session_id
           WHERE gs.game_night_id = ?""",
        (night_id,),
    ) as cur:
        row = await cur.fetchone()
        return row[0] if row else 0


async def get_all_night_registrations(night_id: int) -> list[dict]:
    async with db.conn.execute(
        """SELECT gs.id AS session_id,
                  gs.time_start, gs.time_end,
                  gs.max_slots, gs.slots_taken,
                  g.title AS game_title, g.genre,
                  u.telegram_id, u.username,
                  u.first_name, u.last_name,
                  r.registered_at
           FROM game_sessions gs
           JOIN games g ON g.id = gs.game_id
           LEFT JOIN registrations r ON r.session_id = gs.id
           LEFT JOIN users u ON u.telegram_id = r.user_telegram_id
           WHERE gs.game_night_id = ?
           ORDER BY gs.time_start, r.registered_at""",
        (night_id,),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


# ---------- Напоминания ----------

async def get_user_day_registrations(
    date_from: str, date_to: str
) -> list[dict]:
    async with db.conn.execute(
        """SELECT u.telegram_id,
                  u.first_name,
                  u.username,
                  gn.date,
                  gn.location,
                  gs.id           AS session_id,
                  gs.time_start,
                  gs.time_end,
                  g.title          AS game_title
           FROM registrations r
           JOIN game_sessions gs ON gs.id = r.session_id
           JOIN game_nights  gn ON gn.id = gs.game_night_id
           JOIN games        g  ON g.id  = gs.game_id
           JOIN users        u  ON u.telegram_id = r.user_telegram_id
           WHERE gn.date >= ?
             AND gn.date <= ?
           ORDER BY u.telegram_id, gn.date, gs.time_start""",
        (date_from, date_to),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def was_day_notification_sent(user_id: int, date: str,
                                    kind: str) -> bool:
    async with db.conn.execute(
        """SELECT 1 FROM notifications_log
           WHERE user_id = ? AND date = ? AND kind = ?""",
        (user_id, date, kind),
    ) as cur:
        return await cur.fetchone() is not None


async def log_day_notification(user_id: int, date: str, kind: str) -> None:
    try:
        await db.conn.execute(
            """INSERT INTO notifications_log (user_id, date, kind)
               VALUES (?, ?, ?)""",
            (user_id, date, kind),
        )
        await db.conn.commit()
    except Exception:
        pass


# ---------- Опросы доступности ----------

async def create_availability_poll(game_night_id: int,
                                   created_by_user_id: int,
                                   closes_at: str | None = None) -> int:
    cur = await db.conn.execute(
        """INSERT INTO availability_polls
           (game_night_id, created_by_user_id, closes_at)
           VALUES (?, ?, ?)""",
        (game_night_id, created_by_user_id, closes_at),
    )
    await db.conn.commit()
    return cur.lastrowid


async def get_active_poll_for_night(night_id: int) -> dict | None:
    async with db.conn.execute(
        """SELECT * FROM availability_polls
           WHERE game_night_id = ? AND status = 'open'
           ORDER BY id DESC LIMIT 1""",
        (night_id,),
    ) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_last_poll_for_night(night_id: int) -> dict | None:
    async with db.conn.execute(
        """SELECT * FROM availability_polls
           WHERE game_night_id = ?
           ORDER BY id DESC LIMIT 1""",
        (night_id,),
    ) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


async def upsert_availability_response(poll_id: int, user_id: int,
                                       time_from: str, time_to: str) -> None:
    await db.conn.execute(
        """INSERT INTO availability_responses
           (poll_id, user_id, status, time_from, time_to)
           VALUES (?, ?, 'available', ?, ?)
           ON CONFLICT(poll_id, user_id) DO UPDATE SET
               status    = 'available',
               time_from = excluded.time_from,
               time_to   = excluded.time_to,
               created_at = CURRENT_TIMESTAMP""",
        (poll_id, user_id, time_from, time_to),
    )
    await db.conn.commit()


async def mark_availability_unavailable(poll_id: int, user_id: int) -> None:
    await db.conn.execute(
        """INSERT INTO availability_responses
           (poll_id, user_id, status, time_from, time_to)
           VALUES (?, ?, 'unavailable', NULL, NULL)
           ON CONFLICT(poll_id, user_id) DO UPDATE SET
               status    = 'unavailable',
               time_from = NULL,
               time_to   = NULL,
               created_at = CURRENT_TIMESTAMP""",
        (poll_id, user_id),
    )
    await db.conn.commit()


async def list_availability_responses(poll_id: int) -> list[dict]:
    async with db.conn.execute(
        """SELECT r.user_id, r.status, r.time_from, r.time_to, r.created_at,
                  u.username, u.first_name, u.last_name
           FROM availability_responses r
           JOIN users u ON u.telegram_id = r.user_id
           WHERE r.poll_id = ?
           ORDER BY r.status, r.time_from""",
        (poll_id,),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def close_availability_poll(poll_id: int) -> None:
    await db.conn.execute(
        "UPDATE availability_polls SET status = 'closed' WHERE id = ?",
        (poll_id,),
    )
    await db.conn.commit()


async def get_night_participants(night_id: int) -> list[dict]:
    async with db.conn.execute(
        """SELECT DISTINCT u.telegram_id, u.first_name, u.username
           FROM registrations r
           JOIN game_sessions gs ON gs.id = r.session_id
           JOIN users u ON u.telegram_id = r.user_telegram_id
           WHERE gs.game_night_id = ?""",
        (night_id,),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def get_users_for_poll_notification(night_id: int) -> list[dict]:
    night = await get_night(night_id)
    if not night:
        return []

    host_id = night["host_telegram_id"] or 0

    if night["is_free"]:
        query = """SELECT u.telegram_id, u.first_name, u.username, u.subscriber_level
                   FROM users u
                   WHERE u.is_approved = 1
                     AND u.telegram_id != ?
                   ORDER BY u.subscriber_level, u.first_name"""
        params = (host_id,)
    else:
        query = """SELECT u.telegram_id, u.first_name, u.username, u.subscriber_level
                   FROM users u
                   WHERE u.is_approved = 1
                     AND u.telegram_id != ?
                     AND u.subscriber_level != 'guest'
                   ORDER BY u.subscriber_level, u.first_name"""
        params = (host_id,)

    async with db.conn.execute(query, params) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def list_all_users_grouped() -> dict:
    async with db.conn.execute(
        """SELECT telegram_id, username, first_name, last_name,
                  subscriber_level, is_approved
           FROM users
           ORDER BY subscriber_level, first_name, username"""
    ) as cur:
        rows = [dict(r) for r in await cur.fetchall()]

    groups = {
        "host": [],
        "provodnik": [],
        "passenger": [],
        "guest": [],
        "pending": [],
    }
    for r in rows:
        if not r["is_approved"]:
            groups["pending"].append(r)
        else:
            level = r["subscriber_level"]
            if level in groups:
                groups[level].append(r)
    return groups


# ---------- Вишлист ----------

WISHLIST_LIMIT = 5


async def count_active_wishlist(user_id: int) -> int:
    async with db.conn.execute(
        "SELECT COUNT(*) FROM wishlist_items "
        "WHERE user_id = ? AND status = 'active'",
        (user_id,),
    ) as cur:
        row = await cur.fetchone()
        return row[0] if row else 0


async def wishlist_has_game(user_id: int, game_id: int) -> bool:
    async with db.conn.execute(
        "SELECT 1 FROM wishlist_items "
        "WHERE user_id = ? AND game_id = ? AND status = 'active' LIMIT 1",
        (user_id, game_id),
    ) as cur:
        return await cur.fetchone() is not None


async def add_wishlist_item(user_id: int, game_id: int) -> int | None:
    if await count_active_wishlist(user_id) >= WISHLIST_LIMIT:
        return None
    if await wishlist_has_game(user_id, game_id):
        return None
    cur = await db.conn.execute(
        "INSERT INTO wishlist_items (user_id, game_id, status) "
        "VALUES (?, ?, 'active')",
        (user_id, game_id),
    )
    await db.conn.commit()
    return cur.lastrowid


async def list_user_wishlist(user_id: int, status: str = "active") -> list[dict]:
    async with db.conn.execute(
        """SELECT w.id, w.game_id, w.status, w.created_at,
                  g.title, g.genre, g.min_players, g.max_players
           FROM wishlist_items w
           JOIN games g ON g.id = w.game_id
           WHERE w.user_id = ? AND w.status = ?
           ORDER BY w.created_at DESC""",
        (user_id, status),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def remove_wishlist_item(item_id: int, user_id: int) -> bool:
    cur = await db.conn.execute(
        """UPDATE wishlist_items
           SET status = 'removed', closed_at = CURRENT_TIMESTAMP,
               closed_by = ?, close_reason = 'self'
           WHERE id = ? AND user_id = ? AND status = 'active'""",
        (user_id, item_id, user_id),
    )
    await db.conn.commit()
    return cur.rowcount > 0


async def close_wishlist_item(item_id: int, closed_by: int,
                              reason: str) -> dict | None:
    async with db.conn.execute(
        """SELECT w.user_id, w.game_id, g.title
           FROM wishlist_items w
           JOIN games g ON g.id = w.game_id
           WHERE w.id = ? AND w.status = 'active'""",
        (item_id,),
    ) as cur:
        row = await cur.fetchone()
    if not row:
        return None

    new_status = "fulfilled" if reason == "played" else "removed"
    await db.conn.execute(
        """UPDATE wishlist_items
           SET status = ?, closed_at = CURRENT_TIMESTAMP,
               closed_by = ?, close_reason = ?
           WHERE id = ?""",
        (new_status, closed_by, reason, item_id),
    )
    await db.conn.commit()
    return {
        "user_id": row["user_id"],
        "game_id": row["game_id"],
        "game_title": row["title"],
        "reason": reason,
    }


async def list_all_wishlists() -> list[dict]:
    async with db.conn.execute(
        """SELECT w.id, w.user_id, w.game_id,
                  g.title, g.genre,
                  u.first_name, u.last_name, u.username,
                  u.subscriber_level
           FROM wishlist_items w
           JOIN games g ON g.id = w.game_id
           JOIN users u ON u.telegram_id = w.user_id
           WHERE w.status = 'active'
           ORDER BY u.first_name, g.title"""
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def wishlist_summary() -> list[dict]:
    async with db.conn.execute(
        """SELECT w.game_id, g.title,
                  COUNT(*) AS cnt,
                  GROUP_CONCAT(u.first_name, ', ') AS names
           FROM wishlist_items w
           JOIN games g ON g.id = w.game_id
           JOIN users u ON u.telegram_id = w.user_id
           WHERE w.status = 'active'
           GROUP BY w.game_id
           ORDER BY cnt DESC, g.title"""
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


# ---------- Вагоны (столы) ----------

async def create_car(game_night_id: int, title: str,
                     kind: str = "newbie") -> int:
    cur = await db.conn.execute(
        """INSERT INTO night_cars (game_night_id, title, kind)
           VALUES (?, ?, ?)""",
        (game_night_id, title, kind),
    )
    await db.conn.commit()
    return cur.lastrowid


async def list_cars(night_id: int) -> list[dict]:
    async with db.conn.execute(
        """SELECT id, game_night_id, title, kind, created_at
           FROM night_cars
           WHERE game_night_id = ?
           ORDER BY id""",
        (night_id,),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def get_car(car_id: int) -> dict | None:
    async with db.conn.execute(
        "SELECT * FROM night_cars WHERE id = ?", (car_id,)
    ) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


async def delete_car(car_id: int) -> None:
    await db.conn.execute(
        "UPDATE game_sessions SET car_id = NULL WHERE car_id = ?",
        (car_id,),
    )
    await db.conn.execute("DELETE FROM night_cars WHERE id = ?", (car_id,))
    await db.conn.commit()


async def assign_session_to_car(session_id: int, car_id: int | None) -> None:
    await db.conn.execute(
        "UPDATE game_sessions SET car_id = ? WHERE id = ?",
        (car_id, session_id),
    )
    await db.conn.commit()


async def count_sessions_in_car(car_id: int) -> int:
    async with db.conn.execute(
        "SELECT COUNT(*) FROM game_sessions WHERE car_id = ?",
        (car_id,),
    ) as cur:
        row = await cur.fetchone()
        return row[0] if row else 0


async def list_sessions_without_car(night_id: int) -> list[dict]:
    async with db.conn.execute(
        """SELECT gs.id, gs.time_start, gs.time_end,
                  gs.max_slots, gs.slots_taken,
                  g.title AS game_title
           FROM game_sessions gs
           JOIN games g ON g.id = gs.game_id
           WHERE gs.game_night_id = ? AND gs.car_id IS NULL
           ORDER BY gs.time_start""",
        (night_id,),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def list_sessions_in_car(car_id: int) -> list[dict]:
    async with db.conn.execute(
        """SELECT gs.id, gs.time_start, gs.time_end,
                  g.title AS game_title
           FROM game_sessions gs
           JOIN games g ON g.id = gs.game_id
           WHERE gs.car_id = ?
           ORDER BY gs.time_start""",
        (car_id,),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]

async def get_session_with_registrations(session_id: int) -> dict | None:
    """Сессия + автор + записанные (для карточки)."""
    async with db.conn.execute(
        """SELECT gs.*, g.title, g.genre, g.owner,
                  g.min_players, g.max_players,
                  g.is_subscriber_only,
                  gn.id AS night_id,
                  gn.date, gn.location,
                  gn.is_free,
                  gn.registration_open,
                  gn.host_telegram_id,
                  ua.first_name AS author_first_name,
                  ua.username   AS author_username,
                  (gs.max_slots - gs.slots_taken) AS free_slots
           FROM game_sessions gs
           JOIN games g        ON g.id  = gs.game_id
           JOIN game_nights gn ON gn.id = gs.game_night_id
           LEFT JOIN users ua  ON ua.telegram_id = gs.created_by_user_id
           WHERE gs.id = ?""",
        (session_id,),
    ) as cur:
        row = await cur.fetchone()
        if not row:
            return None
        session = dict(row)

    async with db.conn.execute(
        """SELECT u.telegram_id, u.first_name, u.last_name, u.username
           FROM registrations r
           JOIN users u ON u.telegram_id = r.user_telegram_id
           WHERE r.session_id = ?
           ORDER BY r.registered_at""",
        (session_id,),
    ) as cur:
        session["registrations"] = [dict(r) for r in await cur.fetchall()]

    return session

async def get_user_registrations_with_players(user_id: int) -> list[dict]:
    """Записи пользователя + все игроки на те же сессии.

    Возвращает: [
        {"reg_id": ..., "session_id": ...,
         "date": ..., "location": ...,
         "time_start": ..., "time_end": ...,
         "title": ..., "genre": ...,
         "players": [{"telegram_id": ..., "first_name": ..., "username": ...}, ...]},
        ...
    ]
    """
    async with db.conn.execute(
        """SELECT r.id AS reg_id,
                  gs.id AS session_id,
                  gn.id AS night_id,
                  gs.time_start, gs.time_end,
                  gn.date, gn.location,
                  g.title, g.genre
           FROM registrations r
           JOIN game_sessions gs ON gs.id = r.session_id
           JOIN game_nights  gn ON gn.id = gs.game_night_id
           JOIN games        g  ON g.id  = gs.game_id
           WHERE r.user_telegram_id = ?
             AND gn.date >= date('now')
           ORDER BY gn.date, gs.time_start""",
        (user_id,),
    ) as cur:
        regs = [dict(r) for r in await cur.fetchall()]

    if not regs:
        return []

    session_ids = [r["session_id"] for r in regs]
    placeholders = ",".join("?" * len(session_ids))

    async with db.conn.execute(
        f"""SELECT r.session_id,
                   u.telegram_id, u.first_name, u.last_name, u.username
            FROM registrations r
            JOIN users u ON u.telegram_id = r.user_telegram_id
            WHERE r.session_id IN ({placeholders})
            ORDER BY r.registered_at""",
        session_ids,
    ) as cur:
        players_rows = [dict(r) for r in await cur.fetchall()]

    players_by_session: dict[int, list[dict]] = {}
    for p in players_rows:
        players_by_session.setdefault(p["session_id"], []).append({
            "telegram_id": p["telegram_id"],
            "first_name": p["first_name"],
            "last_name": p["last_name"],
            "username": p["username"],
        })

    for r in regs:
        r["players"] = players_by_session.get(r["session_id"], [])

    return regs

# ---------- Разовые посещения ----------

async def create_single_visit(user_id: int, night_id: int) -> int | None:
    """Создаёт заявку (pending). None — если уже есть заявка/доступ."""
    async with db.conn.execute(
        "SELECT 1 FROM single_visits WHERE user_id = ? AND game_night_id = ?",
        (user_id, night_id),
    ) as cur:
        if await cur.fetchone() is not None:
            return None
    cur = await db.conn.execute(
        """INSERT INTO single_visits (user_id, game_night_id, status)
           VALUES (?, ?, 'pending')""",
        (user_id, night_id),
    )
    await db.conn.commit()
    return cur.lastrowid


async def get_single_visit(user_id: int, night_id: int) -> dict | None:
    async with db.conn.execute(
        """SELECT * FROM single_visits
           WHERE user_id = ? AND game_night_id = ?""",
        (user_id, night_id),
    ) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_single_visit_by_id(visit_id: int) -> dict | None:
    async with db.conn.execute(
        "SELECT * FROM single_visits WHERE id = ?", (visit_id,)
    ) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


async def approve_single_visit(visit_id: int, approved_by: int) -> dict | None:
    """Подтверждает заявку. Возвращает данные для уведомления."""
    async with db.conn.execute(
        """SELECT sv.user_id, sv.game_night_id,
                  gn.date, gn.location
           FROM single_visits sv
           JOIN game_nights gn ON gn.id = sv.game_night_id
           WHERE sv.id = ? AND sv.status = 'pending'""",
        (visit_id,),
    ) as cur:
        row = await cur.fetchone()
    if not row:
        return None

    await db.conn.execute(
        """UPDATE single_visits
           SET status = 'approved',
               approved_at = CURRENT_TIMESTAMP,
               approved_by = ?
           WHERE id = ?""",
        (approved_by, visit_id),
    )
    await db.conn.commit()
    return {
        "user_id": row["user_id"],
        "game_night_id": row["game_night_id"],
        "date": row["date"],
        "location": row["location"],
    }


async def reject_single_visit(visit_id: int, rejected_by: int) -> dict | None:
    async with db.conn.execute(
        """SELECT sv.user_id, sv.game_night_id,
                  gn.date, gn.location
           FROM single_visits sv
           JOIN game_nights gn ON gn.id = sv.game_night_id
           WHERE sv.id = ? AND sv.status = 'pending'""",
        (visit_id,),
    ) as cur:
        row = await cur.fetchone()
    if not row:
        return None

    await db.conn.execute(
        """UPDATE single_visits
           SET status = 'rejected',
               approved_at = CURRENT_TIMESTAMP,
               approved_by = ?
           WHERE id = ?""",
        (rejected_by, visit_id),
    )
    await db.conn.commit()
    return {
        "user_id": row["user_id"],
        "game_night_id": row["game_night_id"],
        "date": row["date"],
        "location": row["location"],
    }


async def list_single_visits_for_night(night_id: int,
                                       status: str = "pending") -> list[dict]:
    async with db.conn.execute(
        """SELECT sv.id, sv.user_id, sv.status, sv.created_at,
                  u.first_name, u.username
           FROM single_visits sv
           JOIN users u ON u.telegram_id = sv.user_id
           WHERE sv.game_night_id = ? AND sv.status = ?
           ORDER BY sv.created_at""",
        (night_id, status),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def list_pending_single_visits() -> list[dict]:
    """Все pending-заявки (для админа)."""
    async with db.conn.execute(
        """SELECT sv.id, sv.user_id, sv.game_night_id,
                  sv.created_at,
                  u.first_name, u.username,
                  gn.date, gn.location
           FROM single_visits sv
           JOIN users u ON u.telegram_id = sv.user_id
           JOIN game_nights gn ON gn.id = sv.game_night_id
           WHERE sv.status = 'pending'
           ORDER BY sv.created_at"""
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def has_approved_single_visit(user_id: int, night_id: int) -> bool:
    """Есть ли у пользователя подтверждённое разовое посещение на ночь."""
    async with db.conn.execute(
        """SELECT 1 FROM single_visits
           WHERE user_id = ? AND game_night_id = ?
             AND status = 'approved'""",
        (user_id, night_id),
    ) as cur:
        return await cur.fetchone() is not None

async def list_guests_with_single_visits() -> list[dict]:
    """Гости с подтверждённым разовым посещением на предстоящие ночи."""
    async with db.conn.execute(
        """SELECT DISTINCT
                  u.telegram_id, u.username, u.first_name, u.last_name,
                  sv.game_night_id,
                  gn.date, gn.location
           FROM single_visits sv
           JOIN users u ON u.telegram_id = sv.user_id
           JOIN game_nights gn ON gn.id = sv.game_night_id
           WHERE sv.status = 'approved'
             AND gn.date >= date('now')
             AND u.subscriber_level = 'guest'
           ORDER BY gn.date, u.first_name"""
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]

async def delete_availability_response(poll_id: int, user_id: int) -> bool:
    """Удаляет ответ пользователя на опрос. True — если удалён."""
    cur = await db.conn.execute(
        "DELETE FROM availability_responses WHERE poll_id = ? AND user_id = ?",
        (poll_id, user_id),
    )
    await db.conn.commit()
    return cur.rowcount > 0


async def get_availability_response(poll_id: int, user_id: int) -> dict | None:
    """Ответ пользователя на опрос (для проверки перед удалением)."""
    async with db.conn.execute(
        """SELECT r.id, r.poll_id, r.user_id,
                  r.status, r.time_from, r.time_to,
                  u.first_name, u.username
           FROM availability_responses r
           JOIN users u ON u.telegram_id = r.user_id
           WHERE r.poll_id = ? AND r.user_id = ?""",
        (poll_id, user_id),
    ) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None

async def list_recent_polls(limit: int = 10) -> list[dict]:
    """Последние опросы (для админа: найти poll_id)."""
    async with db.conn.execute(
        """SELECT p.id, p.game_night_id, p.status, p.created_at,
                  gn.date, gn.location
           FROM availability_polls p
           JOIN game_nights gn ON gn.id = p.game_night_id
           ORDER BY p.id DESC
           LIMIT ?""",
        (limit,),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]

async def cancel_all_user_registrations_for_night(
    user_id: int, night_id: int
) -> list[dict]:
    """Снимает все записи пользователя на ночь.

    Возвращает список cancelled (как cancel_registration).
    """
    async with db.conn.execute(
        """SELECT r.id AS reg_id, r.session_id,
                  gs.time_start, gs.time_end,
                  gs.max_slots,
                  gs.created_by_user_id,
                  g.title AS game_title,
                  gn.date, gn.location
           FROM registrations r
           JOIN game_sessions gs ON gs.id = r.session_id
           JOIN games g        ON g.id  = gs.game_id
           JOIN game_nights gn ON gn.id = gs.game_night_id
           WHERE r.user_telegram_id = ? AND gs.game_night_id = ?""",
        (user_id, night_id),
    ) as cur:
        rows = [dict(r) for r in await cur.fetchall()]

    result = []
    for row in rows:
        session_id = row["session_id"]
        await db.conn.execute(
            "DELETE FROM registrations WHERE id = ?", (row["reg_id"],)
        )
        await db.conn.execute(
            "UPDATE game_sessions SET slots_taken = slots_taken - 1 WHERE id = ?",
            (session_id,),
        )
        async with db.conn.execute(
            "SELECT slots_taken FROM game_sessions WHERE id = ?",
            (session_id,),
        ) as cur:
            r2 = await cur.fetchone()
        result.append({
            "session_id": session_id,
            "game_title": row["game_title"],
            "date": row["date"],
            "location": row["location"],
            "time_start": row["time_start"],
            "time_end": row["time_end"],
            "slots_taken": r2["slots_taken"] if r2 else 0,
            "max_slots": row["max_slots"],
            "created_by_user_id": row["created_by_user_id"],
        })

    await db.conn.commit()
    return result

async def delete_user_response_for_night(user_id: int, night_id: int) -> bool:
    """Удаляет ответ пользователя на последний опрос ночи."""
    poll = await get_last_poll_for_night(night_id)
    if not poll:
        return False
    cur = await db.conn.execute(
        "DELETE FROM availability_responses WHERE poll_id = ? AND user_id = ?",
        (poll["id"], user_id),
    )
    await db.conn.commit()
    return cur.rowcount > 0

# ---------- Подписки ----------

SUBSCRIPTION_DAYS = 30


async def set_subscription(user_id: int, level: str,
                           until: str | None) -> None:
    """Устанавливает уровень и дату окончания подписки."""
    await db.conn.execute(
        "UPDATE users SET subscriber_level = ?, subscriber_until = ? "
        "WHERE telegram_id = ?",
        (level, until, user_id),
    )
    await db.conn.commit()


async def get_subscription(user_id: int) -> dict | None:
    """Уровень + дата окончания + дней осталось."""
    user = await get_user(user_id)
    if not user:
        return None
    until = user.get("subscriber_until")
    days_left = None
    if until:
        try:
            dt = datetime.fromisoformat(until)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            delta = dt - club_now()
            days_left = max(0, delta.days)
        except (ValueError, TypeError):
            pass
    return {
        "level": user["subscriber_level"],
        "until": until,
        "days_left": days_left,
    }


async def expire_user_subscription(user_id: int) -> bool:
    """Если подписка истекла — снижает до guest. True — если снизил."""
    user = await get_user(user_id)
    if not user:
        return False
    until = user.get("subscriber_until")
    if not until:
        return False
    if user["subscriber_level"] not in ("provodnik", "passenger"):
        return False
    try:
        dt = datetime.fromisoformat(until)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
    except (ValueError, TypeError):
        return False
    if dt >= club_now():
        return False

    await db.conn.execute(
        "UPDATE users SET subscriber_level = 'guest', subscriber_until = NULL "
        "WHERE telegram_id = ?",
        (user_id,),
    )
    await db.conn.commit()
    return True


async def expire_all_subscriptions() -> list[int]:
    """Снижает всех истёкших до guest. Возвращает список user_id."""
    async with db.conn.execute(
        """SELECT telegram_id FROM users
           WHERE subscriber_level IN ('provodnik', 'passenger')
             AND subscriber_until IS NOT NULL
             AND subscriber_until < CURRENT_TIMESTAMP"""
    ) as cur:
        rows = [dict(r) for r in await cur.fetchall()]

    ids = [r["telegram_id"] for r in rows]
    if not ids:
        return []

    placeholders = ",".join("?" * len(ids))
    await db.conn.execute(
        f"UPDATE users SET subscriber_level = 'guest', subscriber_until = NULL "
        f"WHERE telegram_id IN ({placeholders})",
        ids,
    )
    await db.conn.commit()
    return ids


async def list_expiring_subscriptions(days: int) -> list[dict]:
    """Пользователи с подпиской, истекающей через N дней."""
    async with db.conn.execute(
        """SELECT telegram_id, first_name, username,
                  subscriber_level, subscriber_until
           FROM users
           WHERE subscriber_level IN ('provodnik', 'passenger')
             AND subscriber_until IS NOT NULL
             AND date(subscriber_until) = date('now', ?)""",
        (f"+{days} days",),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def create_subscription_request(
    user_id: int, level: str, months: int = 1
) -> int | None:
    """Создаёт заявку. None — если уже есть pending."""
    if level not in ("provodnik", "passenger"):
        return None
    if months not in (1, 3, 6, 12):
        return None
    async with db.conn.execute(
        "SELECT 1 FROM subscription_requests "
        "WHERE user_id = ? AND status = 'pending'",
        (user_id,),
    ) as cur:
        if await cur.fetchone() is not None:
            return None
    cur = await db.conn.execute(
        """INSERT INTO subscription_requests
           (user_id, requested_level, months, status)
           VALUES (?, ?, ?, 'pending')""",
        (user_id, level, months),
    )
    await db.conn.commit()
    return cur.lastrowid


async def get_pending_subscription_request(user_id: int) -> dict | None:
    async with db.conn.execute(
        """SELECT * FROM subscription_requests
           WHERE user_id = ? AND status = 'pending'
           ORDER BY id DESC LIMIT 1""",
        (user_id,),
    ) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


async def approve_subscription_request(req_id: int,
                                       approved_by: int) -> dict | None:
    """Одобряет заявку. Возвращает данные для уведомления."""
    async with db.conn.execute(
        """SELECT sr.user_id, sr.requested_level, sr.months,
                  u.subscriber_level AS current_level,
                  u.subscriber_until AS current_until
           FROM subscription_requests sr
           JOIN users u ON u.telegram_id = sr.user_id
           WHERE sr.id = ? AND sr.status = 'pending'""",
        (req_id,),
    ) as cur:
        row = await cur.fetchone()
    if not row:
        return None

    user_id = row["user_id"]
    requested = row["requested_level"]
    months = row["months"] or 1
    current = row["current_level"]
    current_until = row["current_until"]

    days = SUBSCRIPTION_DAYS * months
    now = club_now()
    new_until = now + timedelta(days=days)

    if requested == current and current_until:
        # продление — от текущей даты
        try:
            dt = datetime.fromisoformat(current_until)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            new_until = dt + timedelta(days=days)
        except (ValueError, TypeError):
            new_until = now + timedelta(days=days)
    # иначе (новая/повышение/понижение) — now + days

    await db.conn.execute(
        "UPDATE users SET subscriber_level = ?, subscriber_until = ? "
        "WHERE telegram_id = ?",
        (requested, new_until.isoformat(), user_id),
    )
    await db.conn.execute(
        """UPDATE subscription_requests
           SET status = 'approved',
               approved_at = CURRENT_TIMESTAMP,
               approved_by = ?
           WHERE id = ?""",
        (approved_by, req_id),
    )
    await db.conn.commit()

    return {
        "user_id": user_id,
        "level": requested,
        "months": months,
        "until": new_until.isoformat(),
    }


async def reject_subscription_request(req_id: int,
                                      rejected_by: int) -> dict | None:
    async with db.conn.execute(
        """SELECT user_id FROM subscription_requests
           WHERE id = ? AND status = 'pending'""",
        (req_id,),
    ) as cur:
        row = await cur.fetchone()
    if not row:
        return None

    await db.conn.execute(
        """UPDATE subscription_requests
           SET status = 'rejected',
               approved_at = CURRENT_TIMESTAMP,
               approved_by = ?
           WHERE id = ?""",
        (rejected_by, req_id),
    )
    await db.conn.commit()
    return {"user_id": row["user_id"]}


async def list_pending_subscription_requests() -> list[dict]:
    async with db.conn.execute(
        """SELECT sr.id, sr.user_id, sr.requested_level, sr.months,
                  sr.created_at,
                  u.first_name, u.username, u.subscriber_level,
                  u.subscriber_until
           FROM subscription_requests sr
           JOIN users u ON u.telegram_id = sr.user_id
           WHERE sr.status = 'pending'
           ORDER BY sr.created_at"""
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]