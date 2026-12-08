from __future__ import annotations

from datetime import date
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord

from cogs.economia.trivia_cog import (
    AnimeTriviaCog,
    _configured_anilist_mix,
    _load_questions,
    _norm_answer,
    _question_answer_norms,
)

BANK = Path(__file__).resolve().parents[1] / "data" / "anime_trivia.json"


class TriviaBankTests(unittest.TestCase):
    def test_editorial_bank_is_playable_and_covers_varied_series_and_topics(self):
        rows = json.loads(BANK.read_text(encoding="utf-8"))
        loaded = _load_questions(BANK)
        self.assertEqual(len(rows), len(loaded))
        self.assertGreaterEqual(len(rows), 120)
        self.assertEqual(len({row["q"] for row in rows}), len(rows))
        self.assertGreaterEqual(len({row["serie"] for row in rows}), 50)
        self.assertGreaterEqual(len({row["tema"] for row in rows}), 7)
        for raw, question in zip(rows, loaded):
            with self.subTest(question=raw["q"]):
                self.assertTrue(question.get("exact"))
                self.assertTrue(question["q"].startswith("¿") or "¿" in question["q"])
                self.assertTrue(question["q"].endswith("?"))
                self.assertEqual(set(map(_norm_answer, raw["a"])), _question_answer_norms(question))
                self.assertTrue(all(len(a) <= 72 and len(a.split()) <= 8 for a in question["answers"]))

    def test_spelling_variants_work_without_accepting_random_single_words(self):
        rows = _load_questions(BANK)

        def allowed(clue):
            return _question_answer_norms(next(question for question in rows if clue in question["q"]))

        papr = allowed("acceder a los sueños en Paprika")
        self.assertIn(_norm_answer("DC-mini"), papr)
        self.assertIn(_norm_answer("DC Mini"), papr)
        self.assertNotIn(_norm_answer("Mini"), papr)
        wall = allowed("externa de las tres murallas")
        self.assertIn(_norm_answer("Maria"), wall)
        self.assertIn(_norm_answer("Muralla María"), wall)
        self.assertNotIn(_norm_answer("Muralla"), wall)
        hero = allowed("All Might le transmite")
        self.assertIn(_norm_answer("One For All"), hero)
        self.assertNotIn(_norm_answer("One"), hero)
        self.assertNotIn(_norm_answer("All For One"), hero)

    def test_custom_banks_without_exact_keep_the_original_matching(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp) / "questions.json"
            other.write_text('[{"q":"Personaje de prueba","a":["Palabra Apellido"]}]', encoding="utf-8")
            picked = _load_questions(other)[0]
        self.assertNotIn("exact", picked)
        self.assertIn("apellido", _question_answer_norms(picked))

    def test_metadata_questions_are_optional_and_existing_overrides_keep_working(self):
        for env, expected in (
            ({}, 0.0),
            ({"TRIVIA_USE_ANILIST": "1"}, 0.65),
            ({"TRIVIA_ANILIST_MIX": "0.2"}, 0.2),
            ({"TRIVIA_USE_ANILIST": "0", "TRIVIA_ANILIST_MIX": "1"}, 0.0),
            ({"TRIVIA_USE_ANILIST": "1", "TRIVIA_ANILIST_MIX": "broken"}, 0.0),
        ):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                self.assertEqual(_configured_anilist_mix(), expected)


class TriviaRoundContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_editorial_round_uses_existing_public_question_and_correct_aliases(self):
        channel = Mock(spec=discord.TextChannel, id=7)
        channel.send = AsyncMock()
        bot = Mock()
        bot.get_channel.return_value = channel
        trivia = AnimeTriviaCog(bot)
        exact = next(q for q in _load_questions(BANK) if "acceder a los sueños en Paprika" in q["q"])
        trivia._questions = [exact]

        with patch.dict(os.environ, {"GENERAL_CHANNEL_ID": "7"}, clear=True), \
             patch.object(trivia, "_reload_questions_if_needed"), \
             patch.object(trivia, "_done_count", return_value=0), \
             patch.object(trivia, "_inc_done"), \
             patch("cogs.economia.trivia_anilist.try_fetch_anilist_trivia_question", new_callable=AsyncMock) as metadata:
            try:
                await trivia._start_round(date(2026, 12, 8))
                metadata.assert_not_awaited()
                channel.send.assert_awaited_once()
                description = channel.send.await_args.kwargs["embed"].description
                self.assertIn("el **primero** en acertar gana", description)
                self.assertIn("Toque points", description)
                self.assertIn(exact["q"], description)
                self.assertEqual(trivia._round.answers_norm, _question_answer_norms(exact))
            finally:
                if trivia._timeout_task:
                    trivia._timeout_task.cancel()
