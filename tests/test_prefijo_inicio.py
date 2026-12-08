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
        self.hub.allows_public_game.side_effect = lambda channel: channel is self.game_channel

    def message(self, content):
        return SimpleNamespace(content=content, channel=self.game_channel, guild=self.guild)

    def test_bang_alias_in_game_channel(self):
        for content in ("!inicio", "!INICIO", "!inicio "):
            self.assertEqual(text_prefix(self.bot, self.message(content)), "!")

    def test_does_not_change_other_text_commands(self):
        for content in ("?inicio", "?quiz", "!quiz", "!inicios", "!inicio @everyone", "! inicio"):
            self.assertEqual(text_prefix(self.bot, self.message(content)), "?")

    def test_general_dm_and_other_servers_stay_quiet(self):
        for field, value in (("channel", object()), ("guild", None), ("guild", object())):
            message = self.message("!inicio")
            setattr(message, field, value)
            self.assertEqual(text_prefix(self.bot, message), "?")
