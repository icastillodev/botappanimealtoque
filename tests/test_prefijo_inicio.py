from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from bot_prefix import text_prefix


class PrefixTests(TestCase):
    def setUp(self):
        self.bot = Mock()
        self.game_channel = object()
        self.guild = object()
        self.hub = self.bot.get_cog.return_value
        self.hub.allowed.side_effect = lambda guild: guild is self.guild

    def message(self, content):
        return SimpleNamespace(content=content, channel=self.game_channel, guild=self.guild)

    def test_bang_alias_in_any_server_channel(self):
        for content in ("!inicio", "!INICIO", "!inicio ", "!votos2025", "!votos2026", "!RANKINGAHORCADO"):
            message = self.message(content)
            self.assertEqual(text_prefix(self.bot, message), "!")
            message.channel = object()
            self.assertEqual(text_prefix(self.bot, message), "!")

    def test_does_not_change_other_text_commands(self):
        for content in ("?inicio", "?quiz", "!quiz", "!inicios", "!inicio @everyone", "! inicio"):
            self.assertEqual(text_prefix(self.bot, self.message(content)), "?")

    def test_dm_and_other_servers_stay_quiet(self):
        for command in ("!inicio", "!votos2025", "!votos2026", "!rankingahorcado"):
            for value in (None, object()):
                message = self.message(command)
                message.guild = value
                self.assertEqual(text_prefix(self.bot, message), "?")
