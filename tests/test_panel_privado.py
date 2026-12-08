from datetime import date
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord
from discord.ext import commands

from cogs.centro_toque import CentroToque, setup
from cogs.centro_toque.quick_games import game_room_only
from cogs.centro_toque.views import PrefixLauncher, PrivateHome, PublicPanel, ReminderPanel, hangman_actions


class RegistrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_ini_keeps_all_global_and_existing_guild_commands(self):
        async def other(interaction: discord.Interaction):
            pass

        guild = discord.Object(id=23)
        async with commands.Bot(command_prefix="?", intents=discord.Intents.none()) as bot:
            bot.economia_db = Mock()
            bot.card_db = Mock()
            bot.task_config = {}
            bot.shop_config = {}
            bot._connection.application_id = 42
            for idx in range(100):
                bot.tree.add_command(discord.app_commands.Command(
                    name=f"old-{idx}", description="Comando existente", callback=other,
                ))
            other_guild = discord.app_commands.Command(
                name="viejo-local", description="Comando del servidor", callback=other,
            )
            bot.tree.add_command(other_guild, guild=guild)
            with patch.dict(os.environ, {"GUILD_ID": "23"}), \
                 patch("cogs.centro_toque.HubStore"), \
                 patch.object(bot.http, "upsert_guild_command", new_callable=AsyncMock) as upsert:
                await setup(bot)
                app_id, guild_id, payload = upsert.await_args.args
                self.assertEqual((app_id, guild_id, payload["name"]), (42, 23, "inicio"))
                upsert.assert_awaited_once()

            self.assertEqual(len(bot.tree.get_commands()), 100)
            self.assertIsNone(bot.tree.get_command("inicio"))
            self.assertIsNotNone(bot.tree.get_command("inicio", guild=guild))
            self.assertIs(bot.tree.get_command("viejo-local", guild=guild), other_guild)
            self.assertIsNotNone(bot.get_command("inicio"))


class PrivacyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hub = object.__new__(CentroToque)
        self.hub.general_channel = 10
        self.hub.game_channel = 20
        self.hub.guild_id = 2
        self.hub.bot = Mock()
        self.hub.store = Mock()
        self.hub.hangman = Mock(configured=True)
        self.hub.state = AsyncMock()
        self.hub.notice = ReminderPanel(self.hub)

        self.guild = Mock(spec=discord.Guild, id=2)
        self.member = Mock(spec=discord.Member, id=3, bot=False)
        self.member.send = AsyncMock()
        self.general = Mock(spec=discord.TextChannel, id=10, name="general")
        self.general.guild = self.guild
        self.general.send = AsyncMock()
        self.game = Mock(spec=discord.TextChannel, id=20, name="juegos")
        self.game.guild = self.guild
        self.game.mention = "<#20>"
        self.guild.get_channel.side_effect = {10: self.general, 20: self.game}.get
        self.hub.bot.get_channel.side_effect = self.guild.get_channel.side_effect

    async def test_slash_from_general_sends_an_ephemeral_owner_bound_home(self):
        ctx = Mock(interaction=object(), guild=self.guild, author=self.member, channel=self.general)
        ctx.send = AsyncMock()
        await self.hub.inicio.callback(self.hub, ctx)
        output = ctx.send.await_args.kwargs
        self.assertTrue(output["ephemeral"])
        self.assertIsInstance(output["view"], PrivateHome)
        self.assertEqual(output["view"].user, self.member.id)
        self.assertEqual(len(output["view"].children), 5)
        self.general.send.assert_not_awaited()

    async def test_prefix_does_not_publish_or_send_balance_in_general(self):
        ctx = Mock(interaction=None, prefix="?", guild=self.guild, author=self.member, channel=self.general)
        ctx.send = AsyncMock()
        await self.hub.inicio.callback(self.hub, ctx)
        ctx.send.assert_not_awaited()
        await self.hub.publicarpanel.callback(self.hub, ctx)
        ctx.send.assert_not_awaited()

    async def test_bang_launcher_opens_private_panel_and_deletes_its_button(self):
        ctx = Mock(interaction=None, prefix="!", guild=self.guild, author=self.member, channel=self.general)
        ctx.send = AsyncMock()
        await self.hub.inicio.callback(self.hub, ctx)
        args = ctx.send.await_args.kwargs
        launcher = args["view"]
        self.assertIsInstance(launcher, PrefixLauncher)
        self.assertEqual(set(args), {"view", "delete_after", "allowed_mentions"})
        self.assertEqual(args["delete_after"], 60)
        self.assertEqual(args["allowed_mentions"].to_dict(), {"parse": []})

        outsider = Mock(guild=self.guild, user=Mock(id=7))
        outsider.response.send_message = AsyncMock()
        self.assertFalse(await launcher.interaction_check(outsider))
        self.assertTrue(outsider.response.send_message.await_args.kwargs["ephemeral"])
        self.assertFalse(launcher.opened)

        i = Mock(guild=self.guild, user=self.member)
        i.response.is_done.return_value = False
        i.response.send_message = AsyncMock()
        i.message.delete = AsyncMock()
        self.assertTrue(await launcher.interaction_check(i))
        await launcher.children[0].callback(i)
        result = i.response.send_message.await_args.kwargs
        self.assertTrue(result["ephemeral"])
        self.assertIsInstance(result["view"], PrivateHome)
        self.assertEqual(result["view"].user, self.member.id)
        i.message.delete.assert_awaited_once()
        self.member.send.assert_not_awaited()

    async def test_lobby_button_creates_a_private_copy_instead_of_editing_public_message(self):
        view = PublicPanel(self.hub)
        self.assertTrue(view.is_persistent())
        self.assertEqual(len(view.children), 1)
        i = Mock(guild=self.guild, user=self.member)
        i.response.is_done.return_value = False
        i.response.send_message = AsyncMock()
        i.response.edit_message = AsyncMock()
        await view.children[0].callback(i)
        kwargs = i.response.send_message.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        self.assertIsInstance(kwargs["view"], PrivateHome)
        i.response.edit_message.assert_not_awaited()

    async def test_general_and_its_threads_cannot_receive_panel_posts(self):
        thread = Mock(spec=discord.Thread, id=11)
        thread.parent = self.general
        self.assertTrue(self.hub.is_general(thread))
        self.assertFalse(self.hub.allows_public_game(self.general))
        i = Mock(guild=self.guild, user=self.member, channel=self.general, channel_id=self.general.id)
        i.response.send_message = AsyncMock()
        self.assertFalse(await game_room_only(self.hub, i))
        self.assertTrue(i.response.send_message.await_args.kwargs["ephemeral"])
        self.general.send.assert_not_awaited()

    async def test_announcement_uses_general_config_not_legacy_reminder_override(self):
        with patch.dict(os.environ, {
            "GENERAL_CHANNEL_ID": "10", "AHORCADO_DAILY_CHANNEL_ID": "44",
            "AHORCADO_REMINDER_CHANNEL_ID": "55", "AHORCADO_SHARE_CHANNEL_ID": "",
        }), \
             patch("cogs.centro_toque.HubStore"):
            hub = CentroToque(Mock())
            self.assertEqual(hub.general_channel, 10)
            self.assertEqual(hub.share_channel, 0)

    async def test_single_general_announcement_no_pings_and_no_dm(self):
        ref = date(2026, 12, 8)
        self.hub.store.reserve_notice.side_effect = [True, False]
        await self.hub.announce_hangman(ref)
        await self.hub.announce_hangman(ref)
        self.general.send.assert_awaited_once()
        result = self.general.send.await_args.kwargs
        self.assertEqual(result["allowed_mentions"].to_dict(), {"parse": []})
        self.assertEqual([item.label for item in result["view"].children], ["Jugar hoy", "¿Ya lo hice?", "Top del mes"])
        self.member.send.assert_not_awaited()
        self.hub.state.assert_not_awaited()

    async def test_result_panel_has_no_direct_message_setting(self):
        i = Mock(guild=self.guild, user=self.member)
        labels = [item.label for item in hangman_actions(self.hub, i).children]
        self.assertEqual(labels, ["Jugar hoy", "¿Ya lo hice?", "Top del mes", "⌂ Inicio"])
