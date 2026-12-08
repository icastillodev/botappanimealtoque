from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import gc
import io
from contextlib import redirect_stdout
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from cogs.centro_toque.hangman import Hangman, HangmanUnavailable
from cogs.centro_toque.store import HubStore, parse_round
from cogs.economia.db_manager import EconomiaDBManagerV2
from cogs.economia.reclamar_service import reclaim_rewards

NOW = date(2026, 12, 8)
USER = 10001
TARGET = 10002
REWARDS = {"diaria_ahorcado": 10, "diaria_ahorcado_blisters": 0}


def result(day=NOW, *, user=str(USER), outcome="won", points=21):
    return {"discord_id": user, "day": day.isoformat(), "outcome": outcome, "points": points}


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(gc.collect)
        with redirect_stdout(io.StringIO()):
            self.db = EconomiaDBManagerV2(Path(tmp.name) / "economia.db")
        self.store = HubStore(self.db)

    def test_verified_daily_paid_atomically_and_retry_is_safe(self):
        statuses = self.store.settle_daily(result(), REWARDS, reference=NOW, starter=True)
        self.assertEqual(statuses, (10, 1))
        self.assertIsNone(self.store.settle_daily(result(), REWARDS, reference=NOW, starter=True))
        self.assertEqual(self.store.daily(USER, NOW), {"outcome": "won", "score": 21, "toque": 10, "blisters": 1})
        self.assertEqual(self.db.get_user_economy(USER)["puntos_actuales"], 10)
        self.assertEqual(self.db.get_blisters_for_user(USER)[0]["cantidad"], 1)
        with self.store.tx(write=False) as conn:
            daily = conn.execute("SELECT dia_ahorcado,completado_diaria_ahorcado FROM tareas_diarias").fetchone()
            weekly = conn.execute("SELECT mg_ahorcado FROM tareas_semanales").fetchone()
        self.assertEqual(tuple(daily), (1, 1))
        self.assertEqual(weekly[0], 1)

    def test_concurrent_retries_only_deposit_once(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(lambda _: self.store.settle_daily(result(), REWARDS, reference=NOW, starter=True), range(8)))
        self.assertEqual([r for r in rows if r is not None], [(10, 1)])
        self.assertEqual(self.db.get_user_economy(USER)["puntos_actuales"], 10)

    def test_reconcile_yesterday_lost_and_preserve_one_starter(self):
        day = NOW - timedelta(days=1)
        self.assertEqual(self.store.settle_daily(result(day, outcome="lost", points=0), REWARDS, reference=NOW, starter=True), (10, 0))
        self.assertEqual(self.store.settle_daily(result(), REWARDS, reference=NOW, starter=True), (10, 1))
        tomorrow = NOW + timedelta(days=1)
        self.assertIsNone(self.store.settle_daily(result(tomorrow), REWARDS, reference=NOW, starter=True))
        self.assertEqual(self.store.settle_daily(result(tomorrow), REWARDS, reference=tomorrow, starter=True), (10, 0))
        self.assertEqual(self.db.get_blisters_for_user(USER)[0]["cantidad"], 1)
        self.assertIsNone(self.store.settle_daily(result(NOW - timedelta(days=2)), REWARDS, reference=NOW, starter=True))

    def test_legacy_claim_or_plain_share_does_not_grant_again(self):
        self.db.mark_diaria_ahorcado_result(USER, 342)
        ok, _, _ = reclaim_rewards(self.db, {"rewards": REWARDS}, USER, "diaria_ahorcado")
        self.assertFalse(ok)
        self.assertEqual(self.db.get_user_economy(USER)["puntos_actuales"], 0)
        with self.store.tx() as conn:
            conn.execute("INSERT OR IGNORE INTO tareas_diarias(user_id,fecha) VALUES (?,?)", (USER, NOW.isoformat()))
            conn.execute("UPDATE tareas_diarias SET completado_diaria_ahorcado=1 WHERE user_id=? AND fecha=?", (USER, NOW.isoformat()))
        self.assertEqual(self.store.settle_daily(result(), REWARDS, reference=NOW, starter=False), (0, 0))

    def test_monthly_requires_seven_distinct_verified_days_and_pays_once(self):
        self.assertFalse(self.store.claim_month(USER, "2026-12", 6, reference=NOW))
        self.assertFalse(self.store.claim_month(USER, "2026-11", 7, reference=NOW))
        self.assertTrue(self.store.claim_month(USER, "2026-12", 7, reference=NOW))
        self.assertFalse(self.store.claim_month(USER, "2026-12", 12, reference=NOW))
        self.assertEqual(self.db.get_blisters_for_user(USER)[0]["cantidad"], 1)

    def test_one_pack_and_not_charged_when_draw_incomplete(self):
        self.db.modify_blisters(USER, "trampa", 2)
        self.assertFalse(self.store.open_pack(USER, "trampa", [{"carta_id": 7}]))
        self.assertEqual(self.db.get_blisters_for_user(USER)[0]["cantidad"], 2)
        self.assertTrue(self.store.open_pack(USER, "trampa", [{"carta_id": 7}, {"carta_id": 7}, {"carta_id": 9}]))
        self.assertEqual(self.db.get_blisters_for_user(USER)[0]["cantidad"], 1)
        self.assertEqual(self.db.get_card_from_inventory(USER, 7)["cantidad"], 2)

    def test_buy_checks_balance_and_protects_historical_points(self):
        self.assertFalse(self.store.buy_pack(USER, 20))
        self.db.modify_points(USER, 50)
        self.assertTrue(self.store.buy_pack(USER, 20))
        self.assertFalse(self.store.buy_pack(USER, 40))
        row = self.db.get_user_economy(USER)
        self.assertEqual((row["puntos_actuales"], row["puntos_conseguidos"], row["puntos_gastados"]), (30, 50, 20))

    def test_card_receiving_controls_and_failed_post_refund(self):
        self.db.add_card_to_inventory(USER, 7, 1)
        self.assertTrue(self.store.toggle(1, TARGET, "cards_paused"))
        self.assertIn("pausadas", self.store.reserve_card(101, 1, USER, TARGET, 7, clock=1000))
        self.assertEqual(self.db.get_card_from_inventory(USER, 7)["cantidad"], 1)
        self.assertFalse(self.store.toggle(1, TARGET, "cards_paused"))
        self.assertIsNone(self.store.reserve_card(102, 1, USER, TARGET, 7, clock=1000))
        self.assertIsNotNone(self.store.reserve_card(102, 1, USER, TARGET, 7, clock=1000))
        self.assertTrue(self.store.finish_card(102, delivered=False))
        self.assertFalse(self.store.finish_card(102, delivered=False))
        self.assertEqual(self.db.get_card_from_inventory(USER, 7)["cantidad"], 1)
        self.assertIsNone(self.store.reserve_card(103, 1, USER, TARGET, 7, clock=1001))
        self.assertTrue(self.store.finish_card(103, delivered=True))
        self.db.add_card_to_inventory(USER, 7, 1)
        self.assertIn("hace poco", self.store.reserve_card(104, 1, USER, TARGET, 7, clock=1002))

    def test_only_one_notice_per_account_or_public_channel_and_day(self):
        self.assertTrue(self.store.reserve_notice(1, 0, NOW))
        self.assertFalse(self.store.reserve_notice(1, 0, NOW))
        self.assertEqual(self.store.reminder_users(1, NOW), [])
        self.store.toggle(1, USER, "reminder")
        self.assertEqual(self.store.reminder_users(1, NOW), [USER])
        self.assertTrue(self.store.reserve_notice(1, USER, NOW))
        self.assertEqual(self.store.reminder_users(1, NOW), [])
        self.assertEqual(self.store.reminder_users(1, NOW + timedelta(days=1)), [USER])

    def test_result_schema_is_strict(self):
        for invalid in (result(user="0"), result(user="001"), result(points=31), result(outcome="lost", points=5),
                        result(outcome="playing"), result(points=True), {"discord_id": str(USER), "day": "20261208"}):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                parse_round(invalid)


class HangmanApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_endpoint_state_cannot_credit_other_user(self):
        api = Hangman()
        with patch.object(api, "_get", AsyncMock(return_value={
            "day": NOW.isoformat(), "month": "2026-12", "days": 2, "round": result(user=str(TARGET)),
        })):
            with self.assertRaises(HangmanUnavailable):
                await api.state(USER, NOW)

    async def test_cursor_and_a_second_day_checked(self):
        api = Hangman()
        day = NOW.isoformat()
        earlier = NOW - timedelta(days=1)
        with patch.object(api, "_get", AsyncMock(side_effect=[
            {"day": day, "rows": [result(earlier)], "next": {"day": earlier.isoformat(), "discord_id": str(USER)}},
            {"day": day, "rows": [result()], "next": None},
        ])):
            self.assertEqual([rows async for rows in api.pages(NOW)], [[result(earlier)], [result()]])

    async def test_never_send_private_key_over_plain_http_to_remote_host(self):
        with patch.dict(os.environ, {"AAT_HANGMAN_HUB_URL": "http://example.invalid/discord-hub.php"}):
            with self.assertRaises(ValueError):
                Hangman()
