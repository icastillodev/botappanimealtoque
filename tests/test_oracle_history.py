import os
import time
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import discord

from cogs.oracle_history import (
    OracleHistory, _hit, _model_output, _scan, explicit_ping, history_mode, public_text,
    question_or_request, rank_context, rank_window, search_terms,
)
from cogs.oraculo_cog import OraclePending, OraculoCog


C1 = 140000000000000001
C2 = 140000000000000002
TODAY = datetime(2026, 11, 27, 1, 10, tzinfo=timezone.utc)


class LanguageTests(unittest.TestCase):
    def test_questions_versus_noise(self):
        for text in ("¿y?", "¿Y por qué?", "quién", "contame más", "no entendí", "¿Que pasó?", "dame otro ejemplo", "y si no funcionó"):
            self.assertTrue(question_or_request(text), text)
        for text in ("gracias!", "jajaja?", "qué bueno", "xD", "👀", "yo creo que sí", "sí", "ok", "???"):
            self.assertFalse(question_or_request(text), text)

    def test_explicit_ping_not_reply_notification(self):
        self.assertTrue(explicit_ping("<@!123> ¿Qué onda?", 123))
        self.assertFalse(explicit_ping("¿y por qué?", 123))
        self.assertFalse(explicit_ping("<@1234>", 123))

    def test_lore_and_rank_routes(self):
        for text in ("¿Quién fue el que habló más?", "quién mandó más mensajes hoy", "top 5 de mensajes", "¿Quién es el más activo?"):
            self.assertEqual(history_mode(text), "rank", text)
        for text in ("contame el lore del servidor", "¿qué pasó con la peli en Discord?", f"buscá en <#{C1}> qué pasó con Konoha"):
            self.assertEqual(history_mode(text), "lore", text)
        self.assertIsNone(history_mode("¿Qué anime me recomendás?"))

    def test_terms_retain_topics_for_followups(self):
        self.assertEqual(search_terms("¿Y cuándo fue?", "Explícame el lore de «Guerra de Konoha»"), ["Guerra de Konoha", "Guerra", "Konoha"])
        self.assertEqual(search_terms("lore del Discord acá"), [])

    def test_local_dates_and_inherited_scope(self):
        w = rank_window("hoy", "", TODAY)
        self.assertEqual((w.start.day, w.start.hour, w.start.utcoffset().total_seconds()), (26, 0, -10800))
        w = rank_window("¿y ayer?", "hoy", TODAY)
        self.assertEqual((w.start.day, w.end.day, w.label), (25, 26, "ayer"))
        self.assertEqual(rank_window("últimos 40 días", "", TODAY).label, "últimos 30 días (máximo por consulta)")
        first = rank_context("hoy", f"semana pasada <#{C2}>", C1)
        self.assertEqual(first, f"hoy <#{C2}>")
        self.assertEqual(rank_context("¿y acá?", first, C1), f"hoy <#{C1}>")

    def test_filter_sources_and_validate_citations(self):
        raw = {"channel_id": str(C1), "id": "100", "author": {"username": "m"}, "content": "Mi correo es a@example.org y sitio https://example.org"}
        self.assertIsNone(_hit(raw, {C2}, 101))
        self.assertIsNone(_hit(raw, {C1}, 100))
        self.assertIsNone(_hit(dict(raw, message_snapshots=[{}]), {C1}, 101))
        hit = _hit(raw, {C1}, 101)
        self.assertNotIn("example.org", hit.text)
        self.assertIsNone(_model_output('{"supported":true,"answer":"dato","sources":[99,true]}', 2))
        self.assertIsNone(_model_output('{"supported":false,"answer":"dato","sources":[1]}', 2))
        self.assertEqual(_model_output('{"supported":true,"answer":"dato","sources":[2,99,2,1]}', 2), ("dato", [2, 1]))

    def test_fail_closed_channel_permissions(self):
        ch = Mock(spec=discord.TextChannel)
        ch.guild = NS(default_role=object())
        ch.permissions_for.return_value = discord.Permissions(view_channel=True, read_message_history=True)
        ch.is_nsfw.return_value = False
        ch.overwrites = {}
        self.assertTrue(public_text(ch, object(), object()))
        ch.overwrites = {object(): discord.PermissionOverwrite(read_message_history=False)}
        self.assertFalse(public_text(ch, object(), object()))
        ch.overwrites = {}
        ch.is_nsfw.return_value = True
        self.assertFalse(public_text(ch, object(), object()))
        self.assertFalse(public_text(Mock(spec=discord.Thread), object(), object()))


class RequestTests(unittest.IsolatedAsyncioTestCase):
    async def test_history_counts_and_does_not_claim_complete_at_cap(self):
        user = NS(id=1, display_name="User", bot=False)
        robot = NS(id=2, display_name="Bot", bot=True)
        msgs = [NS(author=user, webhook_id=None, type=discord.MessageType.default),
                NS(author=robot, webhook_id=None, type=discord.MessageType.default),
                NS(author=user, webhook_id=8, type=discord.MessageType.default),
                NS(author=user, webhook_id=None, type=discord.MessageType.reply),
                NS(author=user, webhook_id=None, type=discord.MessageType.default)]

        async def iterate(**kw):
            self.assertEqual(kw["limit"], 5)
            self.assertFalse(kw["oldest_first"])
            for msg in msgs:
                yield msg

        counts, names, partial = await _scan(NS(history=iterate), TODAY, TODAY, 4)
        self.assertEqual(dict(counts), {1: 2})
        self.assertEqual(names, {1: "User"})
        self.assertTrue(partial)

    async def test_search_stays_in_scope(self):
        def hit(ch, n):
            return {"channel_id": str(ch), "id": str(n), "author": {"username": "ok"}, "content": "Guerra de Konoha comenzó en octubre."}
        req = AsyncMock(return_value={"messages": [[hit(C1, 11)], [hit(C2, 12)], [hit(C1, 11)], [hit(C1, 15)]]})
        o = OracleHistory(NS(http=NS(request=req)))
        documents, partial = await o._search(NS(guild=NS(id=15), id=15), [NS(id=C1)], ["Konoha"])
        self.assertFalse(partial)
        self.assertEqual([h.message_id for h in documents], [11])
        self.assertIn(("channel_id", str(C1)), req.await_args.kwargs["params"])
        self.assertNotIn(("channel_id", str(C2)), req.await_args.kwargs["params"])

    async def test_history_followup_owner_and_no_implicit_reply_to_other_chat(self):
        with patch.dict(os.environ, {"GUILD_ID": "7", "ORACLE_HISTORY_CHANNEL_IDS": str(C1)}):
            o = OracleHistory(NS())
        room = NS(id=C1)
        guild = NS(id=7, me=object(), get_channel=lambda x: room if x == C1 else None)
        message = NS(guild=guild, channel=room, author=NS(id=9), content="<@8> lore de Konoha", reference=None,
                     reply=AsyncMock(return_value=NS(id=21)), type=discord.MessageType.default)
        with patch("cogs.oracle_history.public_text", side_effect=lambda ch, *_: ch is not None), patch.object(o, "_lore", new=AsyncMock(return_value="fuentes")) as lore:
            self.assertTrue(await o.handle(message, explicit=True))
            self.assertEqual(lore.await_count, 1)
            o._cooldowns.clear()
            message.reference = NS(message_id=21, channel_id=C1)
            message.type = discord.MessageType.reply
            message.content = "gracias"
            self.assertTrue(await o.handle(message, explicit=False))
            self.assertEqual(lore.await_count, 1)
            message.content, message.author.id = "¿Y cuándo?", 10
            self.assertTrue(await o.handle(message, explicit=False))
            self.assertEqual(lore.await_count, 1)
            message.author.id = 9
            self.assertTrue(await o.handle(message, explicit=False))
            self.assertEqual(lore.await_count, 2)
            self.assertIn("Konoha", lore.await_args.args[-1])

    async def test_normal_listener_ignores_plain_chat_and_uses_question_followup(self):
        bot = NS(user=NS(id=8, mention="<@8>"), economia_db=object())
        cog = OraculoCog(bot)
        cog._history.handle = AsyncMock(return_value=False)
        cog._send_oracle_embed = AsyncMock(return_value=True)
        cog._send_oracle_followup = AsyncMock()
        channel = NS(id=C1)
        m = NS(author=NS(id=9, bot=False, display_name="User"), guild=NS(id=7), channel=channel, webhook_id=None,
               type=discord.MessageType.default, content="¿qué anime recomendas?", reference=None, reply=AsyncMock(), created_at=TODAY)
        await cog.on_message(m)
        cog._send_oracle_embed.assert_not_awaited()
        m.content = "<@8> ¿qué anime recomendas?"
        await cog.on_message(m)
        cog._send_oracle_embed.assert_awaited_once()

        cog._fetch_reference_message = AsyncMock(return_value=NS(id=22, author=bot.user, embeds=[], created_at=TODAY))
        cog._oracle_pending[(7, C1, 9)] = OraclePending(22, "pregunta", "respuesta", "open", time.monotonic() + 100)
        m.reference, m.type = NS(channel_id=C1, message_id=22), discord.MessageType.reply
        m.content = "gracias!"
        await cog.on_message(m)
        cog._send_oracle_followup.assert_not_awaited()
        m.content = "¿Y por qué?"
        await cog.on_message(m)
        cog._send_oracle_followup.assert_awaited_once()
        m.author.id = 10
        await cog.on_message(m)
        cog._send_oracle_followup.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
