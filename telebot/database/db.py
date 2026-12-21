import aiosqlite

from config import DB_PATH


class Database:
    """Единое долгоживущее соединение с SQLite."""

    def __init__(self, path: str):
        self.path = path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA foreign_keys = ON")

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database not connected")
        return self._conn


db = Database(DB_PATH)


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    telegram_id      INTEGER PRIMARY KEY,
    username         TEXT,
    first_name       TEXT,
    last_name        TEXT,
    subscriber_level TEXT DEFAULT 'guest',
    is_approved      INTEGER DEFAULT 0,
    created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS games (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    title              TEXT NOT NULL,
    genre              TEXT,
    min_players        INTEGER,
    max_players        INTEGER,
    owner              TEXT,
    owner_user_id      INTEGER,
    duration_min       INTEGER,
    duration_max       INTEGER,
    is_subscriber_only INTEGER DEFAULT 0,
    created_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (owner_user_id) REFERENCES users(telegram_id)
);

CREATE TABLE IF NOT EXISTS game_nights (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    date                   DATE NOT NULL,
    location               TEXT NOT NULL,
    host_telegram_id       INTEGER,
    is_free                INTEGER NOT NULL DEFAULT 0,
    registration_open      INTEGER NOT NULL DEFAULT 0,
    registration_opened_at TIMESTAMP,
    registration_opened_by INTEGER,
    passenger_notified_at  TIMESTAMP,
    created_at             TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (host_telegram_id) REFERENCES users(telegram_id)
);

CREATE TABLE IF NOT EXISTS game_sessions (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    game_night_id            INTEGER NOT NULL,
    game_id                  INTEGER NOT NULL,
    car_id                   INTEGER,
    time_start               TEXT NOT NULL,
    time_end                 TEXT,
    max_slots                INTEGER NOT NULL,
    slots_taken              INTEGER DEFAULT 0,
    created_by_user_id       INTEGER,
    registration_opens_at    TIMESTAMP,
    registration_min_level   TEXT NOT NULL DEFAULT 'passenger'
        CHECK (registration_min_level IN ('provodnik', 'passenger')),
    registration_approved    INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (game_night_id)      REFERENCES game_nights(id) ON DELETE CASCADE,
    FOREIGN KEY (game_id)            REFERENCES games(id),
    FOREIGN KEY (created_by_user_id) REFERENCES users(telegram_id)
);

CREATE TABLE IF NOT EXISTS registrations (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id       INTEGER NOT NULL,
    user_telegram_id INTEGER NOT NULL,
    registered_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (session_id)       REFERENCES game_sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (user_telegram_id) REFERENCES users(telegram_id)
);

CREATE TABLE IF NOT EXISTS notifications_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    date       DATE NOT NULL,
    kind       TEXT NOT NULL,
    sent_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(telegram_id)
);

CREATE TABLE IF NOT EXISTS availability_polls (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    game_night_id      INTEGER NOT NULL,
    created_by_user_id INTEGER NOT NULL,
    status             TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'closed')),
    closes_at          TIMESTAMP,
    created_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (game_night_id)      REFERENCES game_nights(id) ON DELETE CASCADE,
    FOREIGN KEY (created_by_user_id) REFERENCES users(telegram_id)
);

CREATE TABLE IF NOT EXISTS availability_responses (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    poll_id    INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    status     TEXT NOT NULL DEFAULT 'available'
        CHECK (status IN ('available', 'unavailable')),
    time_from  TEXT,
    time_to    TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (poll_id, user_id),
    FOREIGN KEY (poll_id) REFERENCES availability_polls(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(telegram_id)
);

CREATE TABLE IF NOT EXISTS wishlist_items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL,
    game_id        INTEGER NOT NULL,
    status         TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'fulfilled', 'removed')),
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    closed_at      TIMESTAMP,
    closed_by      INTEGER,
    close_reason   TEXT,
    FOREIGN KEY (user_id) REFERENCES users(telegram_id),
    FOREIGN KEY (game_id) REFERENCES games(id)
);

-- NEW: заявки на подписку
CREATE TABLE IF NOT EXISTS subscription_requests (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    requested_level TEXT NOT NULL
        CHECK (requested_level IN ('provodnik', 'passenger')),
    status          TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    approved_at     TIMESTAMP,
    approved_by     INTEGER,
    FOREIGN KEY (user_id) REFERENCES users(telegram_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_sub_req_pending
    ON subscription_requests(user_id) WHERE status = 'pending';

-- NEW: вагоны (столы)
CREATE TABLE IF NOT EXISTS night_cars (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    game_night_id  INTEGER NOT NULL,
    title          TEXT NOT NULL,
    kind           TEXT NOT NULL DEFAULT 'newbie'
        CHECK (kind IN ('newbie', 'host', 'genre', 'custom')),
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (game_night_id) REFERENCES game_nights(id) ON DELETE CASCADE
);

-- NEW: разовые посещения
CREATE TABLE IF NOT EXISTS single_visits (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL,
    game_night_id  INTEGER NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    approved_at    TIMESTAMP,
    approved_by    INTEGER,
    UNIQUE (user_id, game_night_id),
    FOREIGN KEY (user_id) REFERENCES users(telegram_id),
    FOREIGN KEY (game_night_id) REFERENCES game_nights(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS subscription_requests (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    requested_level TEXT NOT NULL
        CHECK (requested_level IN ('provodnik', 'passenger')),
    months          INTEGER NOT NULL DEFAULT 1,
    status          TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    approved_at     TIMESTAMP,
    approved_by     INTEGER,
    FOREIGN KEY (user_id) REFERENCES users(telegram_id)
);

CREATE INDEX IF NOT EXISTS idx_single_visits_night
    ON single_visits(game_night_id, status);

CREATE INDEX IF NOT EXISTS idx_single_visits_user
    ON single_visits(user_id, status);

CREATE UNIQUE INDEX IF NOT EXISTS idx_session_user
    ON registrations(session_id, user_telegram_id);

CREATE INDEX IF NOT EXISTS idx_sessions_night
    ON game_sessions(game_night_id);

CREATE INDEX IF NOT EXISTS idx_games_owner
    ON games(owner_user_id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_notif_unique
    ON notifications_log(user_id, date, kind);

CREATE INDEX IF NOT EXISTS idx_avail_poll
    ON availability_responses(poll_id);

CREATE INDEX IF NOT EXISTS idx_wishlist_user
    ON wishlist_items(user_id, status);

CREATE INDEX IF NOT EXISTS idx_wishlist_game
    ON wishlist_items(game_id, status);

-- NEW: индекс вагонов
CREATE INDEX IF NOT EXISTS idx_night_cars_night
    ON night_cars(game_night_id);
"""


async def _column_exists(table: str, column: str) -> bool:
    async with db.conn.execute(f"PRAGMA table_info({table})") as cur:
        columns = [row[1] for row in await cur.fetchall()]
    return column in columns


async def _migrate_availability_responses_status() -> None:
    async with db.conn.execute("PRAGMA table_info(availability_responses)") as cur:
        columns = [row[1] for row in await cur.fetchall()]

    if "status" in columns:
        return

    await db.conn.execute("""
        CREATE TABLE availability_responses_new (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            poll_id    INTEGER NOT NULL,
            user_id    INTEGER NOT NULL,
            status     TEXT NOT NULL DEFAULT 'available'
                CHECK (status IN ('available', 'unavailable')),
            time_from  TEXT,
            time_to    TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (poll_id, user_id),
            FOREIGN KEY (poll_id) REFERENCES availability_polls(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(telegram_id)
        )
    """)

    await db.conn.execute("""
        INSERT INTO availability_responses_new
            (id, poll_id, user_id, status, time_from, time_to, created_at)
        SELECT id, poll_id, user_id, 'available', time_from, time_to, created_at
        FROM availability_responses
    """)

    await db.conn.execute("DROP TABLE availability_responses")
    await db.conn.execute(
        "ALTER TABLE availability_responses_new RENAME TO availability_responses"
    )
    await db.conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_avail_poll "
        "ON availability_responses(poll_id)"
    )
    await db.conn.commit()


async def _run_migrations() -> None:
    if not await _column_exists("users", "is_approved"):
        await db.conn.execute(
            "ALTER TABLE users ADD COLUMN is_approved INTEGER DEFAULT 0"
        )

    if not await _column_exists("games", "owner_user_id"):
        await db.conn.execute(
            "ALTER TABLE games ADD COLUMN owner_user_id INTEGER"
        )

    if not await _column_exists("game_sessions", "created_by_user_id"):
        await db.conn.execute(
            "ALTER TABLE game_sessions ADD COLUMN created_by_user_id INTEGER"
        )

    if not await _column_exists("game_sessions", "registration_opens_at"):
        await db.conn.execute(
            "ALTER TABLE game_sessions ADD COLUMN registration_opens_at TIMESTAMP"
        )

    if not await _column_exists("game_sessions", "registration_min_level"):
        await db.conn.execute(
            "ALTER TABLE game_sessions ADD COLUMN registration_min_level "
            "TEXT NOT NULL DEFAULT 'passenger'"
        )

    if not await _column_exists("game_sessions", "registration_approved"):
        await db.conn.execute(
            "ALTER TABLE game_sessions ADD COLUMN registration_approved "
            "INTEGER NOT NULL DEFAULT 1"
        )

    if not await _column_exists("game_nights", "registration_open"):
        await db.conn.execute(
            "ALTER TABLE game_nights ADD COLUMN registration_open "
            "INTEGER NOT NULL DEFAULT 0"
        )

    if not await _column_exists("game_nights", "registration_opened_at"):
        await db.conn.execute(
            "ALTER TABLE game_nights ADD COLUMN registration_opened_at TIMESTAMP"
        )

    if not await _column_exists("game_nights", "registration_opened_by"):
        await db.conn.execute(
            "ALTER TABLE game_nights ADD COLUMN registration_opened_by INTEGER"
        )

    if not await _column_exists("game_nights", "passenger_notified_at"):
        await db.conn.execute(
            "ALTER TABLE game_nights ADD COLUMN passenger_notified_at TIMESTAMP"
        )

    if not await _column_exists("game_nights", "is_free"):
        await db.conn.execute(
            "ALTER TABLE game_nights ADD COLUMN is_free "
            "INTEGER NOT NULL DEFAULT 0"
        )

    # NEW: вагоны — колонка car_id в game_sessions
    if not await _column_exists("game_sessions", "car_id"):
        await db.conn.execute(
            "ALTER TABLE game_sessions ADD COLUMN car_id INTEGER"
        )

    await db.conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sessions_created_by "
        "ON game_sessions(created_by_user_id)"
    )

    # NEW: подписки
    if not await _column_exists("users", "subscriber_until"):
        await db.conn.execute(
            "ALTER TABLE users ADD COLUMN subscriber_until TIMESTAMP"
        )

    # NEW: срок подписки в заявке
    if not await _column_exists("subscription_requests", "months"):
        await db.conn.execute(
            "ALTER TABLE subscription_requests "
            "ADD COLUMN months INTEGER NOT NULL DEFAULT 1"
        )

    await db.conn.commit()

    await _migrate_availability_responses_status()


async def init_db() -> None:
    await db.conn.executescript(SCHEMA)
    await db.conn.commit()
    await _run_migrations()