"""Persistent, transactional additions to the existing Toque economy."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import sqlite3
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    UY = ZoneInfo("America/Montevideo")
except ZoneInfoNotFoundError:
    # Minimal Windows installations may not ship IANA data. Installed tzdata takes precedence.
    UY = timezone(timedelta(hours=-3), "America/Montevideo")
MONTH_GOAL = 7
EPOCH = date(2026, 1, 1)

SCHEMA = """
CREATE TABLE IF NOT EXISTS aat_hub_daily (
    user_id INTEGER NOT NULL, day TEXT NOT NULL, outcome TEXT NOT NULL, score INTEGER NOT NULL,
    toque INTEGER NOT NULL, blisters INTEGER NOT NULL, PRIMARY KEY(user_id, day)
);
CREATE TABLE IF NOT EXISTS aat_hub_monthly (
    user_id INTEGER NOT NULL, month TEXT NOT NULL, PRIMARY KEY(user_id, month)
);
CREATE TABLE IF NOT EXISTS aat_hub_starter (user_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS aat_hub_prefs (
    guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, reminder INTEGER NOT NULL DEFAULT 0,
    cards_paused INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS aat_hub_notices (
    guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, day TEXT NOT NULL,
    PRIMARY KEY(guild_id, user_id, day)
);
CREATE TABLE IF NOT EXISTS aat_hub_card_play (
    request_id INTEGER PRIMARY KEY, guild_id INTEGER NOT NULL, sender INTEGER NOT NULL,
    receiver INTEGER, card_id INTEGER NOT NULL, ts INTEGER NOT NULL, state TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS aat_hub_card_receiver ON aat_hub_card_play(guild_id, receiver, ts);
"""


def _int(val, default=0):
    try:
        return int(val)
    except (ValueError, TypeError, OverflowError):
        return default


def today() -> date:
    return datetime.now(UY).date()


def parse_round(row: dict) -> tuple[int, date, str, int]:
    if not isinstance(row, dict):
        raise ValueError("Partida no válida")
    user = str(row.get("discord_id", ""))
    day = str(row.get("day", ""))
    outcome = row.get("outcome")
    score = row.get("points")
    if not 1 <= len(user) <= 19 or not user.isascii() or not user.isdecimal() or user[0] == "0" or not 0 < int(user) < (1 << 63):
        raise ValueError("Cuenta no válida")
    if outcome not in ("won", "lost") or type(score) is not int or not 0 <= score <= 30:
        raise ValueError("Resultado no válido")
    if outcome == "lost" and score != 0:
        raise ValueError("Puntaje no válido")
    played = date.fromisoformat(day)
    if played.isoformat() != day:
        raise ValueError("Fecha no válida")
    return int(user), played, outcome, score


class HubStore:
    def __init__(self, economy):
        self.economy = economy
        with self.tx() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def tx(self, *, write=True):
        conn = sqlite3.connect(self.economy.db_path, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _blisters(conn, user, kind, count):
        if count > 0:
            conn.execute(
                "INSERT INTO inventario_blisters(user_id,blister_tipo,cantidad) VALUES (?,?,?) "
                "ON CONFLICT(user_id,blister_tipo) DO UPDATE SET cantidad=cantidad+excluded.cantidad",
                (user, kind, count),
            )

    @staticmethod
    def _cards(conn, user, card, count):
        conn.execute(
            "INSERT INTO inventario_cartas(user_id,carta_id,cantidad) VALUES (?,?,?) "
            "ON CONFLICT(user_id,carta_id) DO UPDATE SET cantidad=cantidad+excluded.cantidad",
            (user, card, count),
        )

    def settle_daily(self, round_data, rewards, *, reference: date, starter: bool):
        """A row and its balance/missions change commit together. Retries don't pay again."""
        user, day, outcome, score = parse_round(round_data)
        if not 0 <= (reference - day).days <= 1:
            return None
        key = day.isoformat()
        self.economy.ensure_user_exists(user)
        with self.tx() as conn:
            if conn.execute(
                "SELECT 1 FROM aat_hub_daily WHERE user_id=? AND day=?", (user, key)
            ).fetchone():
                return None
            conn.execute("INSERT OR IGNORE INTO tareas_diarias(user_id,fecha) VALUES (?,?)", (user, key))
            claimed = conn.execute(
                "SELECT completado_diaria_ahorcado FROM tareas_diarias WHERE user_id=? AND fecha=?", (user, key)
            ).fetchone()[0]
            pts = 0 if claimed else max(0, _int(rewards.get("diaria_ahorcado")))
            packs = 0 if claimed else max(0, _int(rewards.get("diaria_ahorcado_blisters")))
            if starter and day == reference:
                packs += conn.execute("INSERT OR IGNORE INTO aat_hub_starter(user_id) VALUES (?)", (user,)).rowcount
            conn.execute(
                "INSERT INTO aat_hub_daily(user_id,day,outcome,score,toque,blisters) VALUES (?,?,?,?,?,?)",
                (user, key, outcome, score, pts, packs),
            )
            conn.execute(
                "UPDATE tareas_diarias SET dia_ahorcado=1,dia_ahorcado_id=?,completado_diaria_ahorcado=1 "
                "WHERE user_id=? AND fecha=?",
                ((day - EPOCH).days + 1, user, key),
            )
            week = day.strftime("%Y-%U")
            conn.execute("INSERT OR IGNORE INTO tareas_semanales(user_id,semana) VALUES (?,?)", (user, week))
            conn.execute("UPDATE tareas_semanales SET mg_ahorcado=1 WHERE user_id=? AND semana=?", (user, week))
            if pts:
                conn.execute(
                    "UPDATE economia_usuarios SET puntos_actuales=puntos_actuales+?,"
                    "puntos_conseguidos=puntos_conseguidos+? WHERE user_id=?",
                    (pts, pts, user),
                )
            self._blisters(conn, user, "trampa", packs)
        return pts, packs

    def daily(self, user, day):
        with self.tx(write=False) as conn:
            result = conn.execute(
                "SELECT outcome,score,toque,blisters FROM aat_hub_daily WHERE user_id=? AND day=?",
                (user, day.isoformat()),
            ).fetchone()
        return dict(result) if result else None

    def month_claimed(self, user, month):
        with self.tx(write=False) as conn:
            return bool(conn.execute(
                "SELECT 1 FROM aat_hub_monthly WHERE user_id=? AND month=?", (user, month)
            ).fetchone())

    def claim_month(self, user, month, verified_days, *, reference):
        if month != reference.strftime("%Y-%m") or _int(verified_days) < MONTH_GOAL:
            return False
        self.economy.ensure_user_exists(user)
        with self.tx() as conn:
            paid = conn.execute("INSERT OR IGNORE INTO aat_hub_monthly VALUES (?,?)", (user, month)).rowcount
            if paid:
                self._blisters(conn, user, "trampa", 1)
        return bool(paid)

    def pref(self, guild, user, key):
        if key not in ("reminder", "cards_paused"):
            raise ValueError(key)
        with self.tx(write=False) as conn:
            row = conn.execute(f"SELECT {key} FROM aat_hub_prefs WHERE guild_id=? AND user_id=?", (guild, user)).fetchone()
        return bool(row and row[0])

    def toggle(self, guild, user, key):
        if key not in ("reminder", "cards_paused"):
            raise ValueError(key)
        with self.tx() as conn:
            conn.execute("INSERT OR IGNORE INTO aat_hub_prefs(guild_id,user_id) VALUES (?,?)", (guild, user))
            conn.execute(f"UPDATE aat_hub_prefs SET {key}=1-{key} WHERE guild_id=? AND user_id=?", (guild, user))
            return bool(conn.execute(
                f"SELECT {key} FROM aat_hub_prefs WHERE guild_id=? AND user_id=?", (guild, user)
            ).fetchone()[0])

    def reminder_users(self, guild, day, limit=50):
        with self.tx(write=False) as conn:
            return [r[0] for r in conn.execute(
                "SELECT p.user_id FROM aat_hub_prefs p WHERE p.guild_id=? AND p.reminder=1 AND NOT EXISTS("
                "SELECT 1 FROM aat_hub_notices n WHERE n.guild_id=p.guild_id AND n.user_id=p.user_id AND n.day=?"
                ") ORDER BY p.user_id LIMIT ?",
                (guild, day.isoformat(), limit),
            )]

    def reserve_notice(self, guild, user, day):
        with self.tx() as conn:
            return bool(conn.execute(
                "INSERT OR IGNORE INTO aat_hub_notices VALUES (?,?,?)", (guild, user, day.isoformat())
            ).rowcount)

    def buy_pack(self, user, cost):
        if cost <= 0:
            return False
        self.economy.ensure_user_exists(user)
        with self.tx() as conn:
            ok = conn.execute(
                "UPDATE economia_usuarios SET puntos_actuales=puntos_actuales-?,puntos_gastados=puntos_gastados+? "
                "WHERE user_id=? AND puntos_actuales>=?", (cost, cost, user, cost),
            ).rowcount
            if ok:
                self._blisters(conn, user, "trampa", 1)
        return bool(ok)

    def open_pack(self, user, kind, cards):
        if len(cards) != 3 or any(not _int(c.get("carta_id")) for c in cards):
            return False
        with self.tx() as conn:
            if not conn.execute(
                "UPDATE inventario_blisters SET cantidad=cantidad-1 WHERE user_id=? AND blister_tipo=? AND cantidad>0",
                (user, kind),
            ).rowcount:
                return False
            for card in cards:
                self._cards(conn, user, _int(card["carta_id"]), 1)
        return True

    def reserve_card(self, request, guild, user, target, card, *, clock=None):
        now = int(time.time()) if clock is None else int(clock)
        with self.tx() as conn:
            if conn.execute("SELECT 1 FROM aat_hub_card_play WHERE request_id=?", (request,)).fetchone():
                return "Esta jugada ya fue procesada."
            if target:
                row = conn.execute(
                    "SELECT cards_paused FROM aat_hub_prefs WHERE guild_id=? AND user_id=?", (guild, target)
                ).fetchone()
                if row and row[0]:
                    return "Esa persona tiene pausadas las cartas."
                if conn.execute(
                    "SELECT 1 FROM aat_hub_card_play WHERE guild_id=? AND receiver=? AND ts>? AND state!='refunded'",
                    (guild, target, now - 240),
                ).fetchone():
                    return "Esa persona recibió una carta hace poco. Probá con otra o esperá unos minutos."
            played = conn.execute(
                "SELECT COUNT(*) FROM historial_cartas WHERE user_id=? AND timestamp>?", (user, now - 600)
            ).fetchone()[0]
            pending = conn.execute(
                "SELECT COUNT(*) FROM aat_hub_card_play WHERE sender=? AND ts>? AND state='pending'", (user, now - 600)
            ).fetchone()[0]
            if played + pending >= 5:
                return "Por ahora podés jugar hasta cinco cartas cada diez minutos."
            if not conn.execute(
                "UPDATE inventario_cartas SET cantidad=cantidad-1 WHERE user_id=? AND carta_id=? AND cantidad>0",
                (user, card),
            ).rowcount:
                return "Ya no te queda una copia de esta carta."
            conn.execute(
                "INSERT INTO aat_hub_card_play VALUES (?,?,?,?,?,?,'pending')", (request, guild, user, target, card, now)
            )
        return None

    def finish_card(self, request, *, delivered):
        with self.tx() as conn:
            row = conn.execute(
                "SELECT sender,card_id,ts FROM aat_hub_card_play WHERE request_id=? AND state='pending'", (request,)
            ).fetchone()
            if not row:
                return False
            conn.execute(
                "UPDATE aat_hub_card_play SET state=? WHERE request_id=?", ("sent" if delivered else "refunded", request)
            )
            if delivered:
                conn.execute("INSERT INTO historial_cartas(user_id,timestamp) VALUES (?,?)", (row[0], row[2]))
            else:
                self._cards(conn, row[0], row[1], 1)
        return True
