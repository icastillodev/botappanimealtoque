import unittest
from unittest.mock import AsyncMock, Mock

from cogs.centro_toque import CentroToque
from cogs.centro_toque.public_rankings import (
    ElectionResults, ElectionUnavailable, HangmanReport, parse_election, votes_embed,
)


class ElectionTests(unittest.TestCase):
    def test_shared_lead_is_explicit(self):
        payload = {"status": "ok", "data": {
            "titles": ["Anime A", "Anime B", "Anime C"], "leaders": ["Anime A", "Anime C"],
            "total": 15, "leaderVotes": 6,
        }}
        report = votes_embed(parse_election(payload))
        self.assertIn("Empate en el primer lugar", report.description)
        self.assertIn("**6 votos** cada uno", report.description)
        self.assertIn("• Anime B", report.description)
        self.assertNotIn("3 votos", report.description)

    def test_pages_contain_every_title_and_do_not_ping_or_exceed_discord_limit(self):
        titles = tuple("Serie " + str(i) for i in range(19))
        results = ElectionResults(titles, (titles[0],), 1, 19)
        self.assertNotIn("• Serie 18", votes_embed(results).description)
        self.assertIn("• Serie 18", votes_embed(results, 1).description)
        self.assertIn("1 voto", votes_embed(results).description)
        special = tuple(("*" * 100) + str(i) for i in range(15))
        longest = votes_embed(ElectionResults(special, special, 2, 30))
        self.assertLessEqual(len(longest.description), 4096)
        mention = ElectionResults(("@everyone",), ("@everyone",), 2, 2)
        self.assertNotIn("@everyone", votes_embed(mention).description)

    def test_empty_and_invalid_election(self):
        empty = {"status": "ok", "data": {"titles": [], "leaders": [], "leaderVotes": 0, "total": 0}}
        self.assertIn("Todavía no hay", votes_embed(parse_election(empty)).description)
        empty["data"]["leaders"] = ["No existe"]
        with self.assertRaises(ElectionUnavailable):
            parse_election(empty)


class HangmanRankingTests(unittest.IsolatedAsyncioTestCase):
    async def test_command_reads_month_from_official_hangman_service(self):
        hub = object.__new__(CentroToque)
        hub.guild_id = 7
        hub.hangman = Mock()
        hub.hangman.ranking = AsyncMock(return_value={"entries": [
            {"position": 1, "points": 27, "name": "Jugador"},
        ]})
        ctx = Mock(guild=Mock(id=7), author=Mock(id=3))
        ctx.send = AsyncMock()
        await hub.ranking_ahorcado.callback(hub, ctx)
        hub.hangman.ranking.assert_awaited_once_with("mes")
        result = ctx.send.await_args.kwargs
        self.assertIn("Ranking del mes", result["embed"].title)
        self.assertIn("27 pts", result["embed"].description)
        self.assertIsInstance(result["view"], HangmanReport)
        self.assertEqual(result["allowed_mentions"].to_dict(), {"parse": []})
        ctx.author.send.assert_not_called()
