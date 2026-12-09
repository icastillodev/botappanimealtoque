from __future__ import annotations

import logging
import os
from collections import Counter
from datetime import datetime
from urllib.parse import urlsplit

import discord
from discord.ext import commands, tasks

from cogs.economia.blister_collection_reward import try_grant_after_inventory_change
from cogs.impostor import core as impostor_core
from cogs.impostor.engine import PHASE_END
from cogs.impostor.zone import is_impostor_lobby_channel

from .hangman import Hangman, HangmanUnavailable
from .public_rankings import (
    ElectionUnavailable, HangmanReport, OwnedReport, VOTE_2025_WEB, VoteReport,
    fetch_election, votes2025_embed, votes_embed,
)
from .store import HubStore, UY, today
from .views import PrefixLauncher, PrivateHome, PublicPanel, ReminderPanel, home_embed, safe_label

log = logging.getLogger(__name__)
NO_PINGS = discord.AllowedMentions.none()


def env_id(key):
    value = (os.getenv(key) or "").strip()
    return int(value) if value.isascii() and value.isdecimal() else 0


def env_on(key, default="0"):
    return os.getenv(key, default).strip().lower() in ("1", "true", "yes", "on")


class CentroToque(commands.Cog, name="CentroToque"):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.economia_db
        self.cards = bot.card_db
        self.cfg = bot.task_config or {}
        self.shop = bot.shop_config or {}
        self.store = HubStore(self.db)
        self.hangman = Hangman()
        self.guild_id = env_id("GUILD_ID")
        self.game_channel = env_id("AAT_CARD_CHANNEL_ID") or env_id("BOT_CHANNEL_ID")
        self.general_channel = env_id("GENERAL_CHANNEL_ID") or int((self.cfg.get("channels") or {}).get("general") or 0)
        self.share_channel = env_id("AHORCADO_SHARE_CHANNEL_ID")
        hour = (os.getenv("AHORCADO_REMINDER_HOUR_UY") or "20").strip()
        self.reminder_hour = int(hour) if hour.isascii() and hour.isdecimal() and int(hour) <= 22 else 20
        self.starter_enabled = env_on("AAT_HUB_STARTER_BLISTER", "1")
        self.root = PublicPanel(self)
        self.notice = ReminderPanel(self)
        self._last_feed_failure = False

    def allowed(self, guild):
        return bool(guild and (not self.guild_id or guild.id == self.guild_id))

    def is_general(self, channel):
        return any(
            place is not None and (
                getattr(place, "id", 0) == self.general_channel
                or str(getattr(place, "name", "")).strip().casefold() == "general"
            ) for place in (channel, getattr(channel, "parent", None))
        )

    def collaboration_channel(self, guild):
        channel = guild.get_channel(self.game_channel)
        return channel if isinstance(channel, discord.TextChannel) and not self.is_general(channel) else None

    def allows_public_game(self, channel):
        return isinstance(channel, discord.TextChannel) and channel.id == self.game_channel and not self.is_general(channel)

    def launcher_embed(self):
        return discord.Embed(
            title="🎮 Anime al Toque",
            description="Abrí tus misiones, cartas y juegos. La respuesta la ves **solo vos**. También podés usar **/inicio**.",
            color=discord.Color.gold(),
        )

    async def cog_load(self):
        self.bot.add_view(self.root)
        self.bot.add_view(self.notice)
        if self.hangman.configured or self.general_channel:
            self.tick.start()

    async def cog_unload(self):
        self.tick.cancel()
        self.root.stop()
        self.notice.stop()
        await self.hangman.close()

    @commands.hybrid_command(name="inicio", aliases=["panel", "centro"], description="Cartas, misiones, Ahorcado e Impostor.")
    @commands.guild_only()
    @commands.cooldown(1, 8, commands.BucketType.user)
    async def inicio(self, ctx):
        if not self.allowed(ctx.guild):
            return
        if ctx.interaction is not None:
            return await ctx.send(embed=home_embed(), view=PrivateHome(self, ctx.author.id), ephemeral=True, allowed_mentions=NO_PINGS)
        if ctx.prefix == "!":
            # El comando de texto solo deja un botón. El clic abre el panel efímero.
            try:
                return await ctx.send(view=PrefixLauncher(self, ctx.author.id), delete_after=60, allowed_mentions=NO_PINGS)
            except discord.Forbidden:
                return
        # El atajo histórico ?inicio mantiene su alcance en el canal de juegos.
        if self.allows_public_game(ctx.channel):
            await ctx.send(embed=self.launcher_embed(), view=PublicPanel(self), delete_after=60, allowed_mentions=NO_PINGS)

    @commands.command(name="votos2025")
    @commands.guild_only()
    @commands.cooldown(1, 12, commands.BucketType.user)
    async def votos2025(self, ctx):
        if not self.allowed(ctx.guild):
            return
        view = OwnedReport(ctx.author.id, url=VOTE_2025_WEB, link="Ver resultados de 2025")
        await ctx.send(embed=votes2025_embed(), view=view, allowed_mentions=NO_PINGS)

    @commands.command(name="votos2026")
    @commands.guild_only()
    @commands.cooldown(1, 12, commands.BucketType.user)
    async def votos2026(self, ctx):
        if not self.allowed(ctx.guild):
            return
        try:
            results = await fetch_election()
        except ElectionUnavailable:
            results = None
        view = VoteReport(ctx.author.id, results)
        view.message = await ctx.send(embed=votes_embed(results), view=view, allowed_mentions=NO_PINGS)

    @commands.command(name="rankingahorcado")
    @commands.guild_only()
    @commands.cooldown(1, 12, commands.BucketType.user)
    async def ranking_ahorcado(self, ctx):
        if not self.allowed(ctx.guild):
            return
        view = HangmanReport(ctx.author.id, self.hangman)
        view.message = await ctx.send(embed=await view.embed("mes"), view=view, allowed_mentions=NO_PINGS)

    @commands.command(name="publicarpanel")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def publicarpanel(self, ctx):
        """Publica un panel permanente en este canal. El staff decide si lo fija."""
        if not self.allowed(ctx.guild) or self.is_general(ctx.channel) or not isinstance(ctx.channel, discord.TextChannel):
            return
        await ctx.send(embed=self.launcher_embed(), view=PublicPanel(self), allowed_mentions=NO_PINGS)

    async def state(self, user, *, rank=False):
        ref = today()
        status = await self.hangman.state(user, ref, rank=rank)
        if status["round"]:
            self.settle(status["round"], ref)
        return status

    def settle(self, round_info, ref):
        payment = self.store.settle_daily(
            round_info, self.cfg.get("rewards") or {}, reference=ref, starter=self.starter_enabled
        )
        if payment and payment[1]:
            self.blister_bonus(int(round_info["discord_id"]))
        return payment

    def blister_bonus(self, user):
        try:
            try_grant_after_inventory_change(self.db, user)
        except Exception:
            log.exception("No se pudo comprobar el bono de colección")

    @tasks.loop(seconds=90)
    async def tick(self):
        clock = datetime.now(UY)
        ref = clock.date()
        if self.hangman.configured:
            try:
                async for rows in self.hangman.pages(ref):
                    for row in rows:
                        self.settle(row, ref)
                self._last_feed_failure = False
            except HangmanUnavailable as exc:
                if not self._last_feed_failure:
                    log.warning("Ahorcado: no se pudieron reconciliar los resultados oficiales (%s)", exc)
                    self._last_feed_failure = True
            except Exception:
                log.exception("Ahorcado: error reconciliando premios")
        if self.reminder_hour <= clock.hour <= 22:
            try:
                await self.announce_hangman(ref)
            except Exception:
                log.exception("Ahorcado: error en el ciclo de avisos")

    @tick.before_loop
    async def before_tick(self):
        await self.bot.wait_until_ready()

    async def announce_hangman(self, ref):
        if not self.general_channel:
            return
        channel = self.bot.get_channel(self.general_channel)
        if not isinstance(channel, discord.TextChannel) or not self.allowed(channel.guild):
            return
        if not self.store.reserve_notice(channel.guild.id, ref):
            return
        try:
            await channel.send(
                embed=discord.Embed(
                    title="🪢 Ahorcado de hoy",
                    description="¿Te animás a adivinarlo? Jugá con Discord conectado para sumar en el ranking y ganar tu premio diario.",
                    color=discord.Color.gold(),
                ),
                view=self.notice,
                allowed_mentions=NO_PINGS,
            )
        except discord.HTTPException as exc:
            log.warning("Ahorcado: Discord no aceptó el aviso público (%s)", exc.status)

    def deck(self, user):
        result = []
        for row in self.db.get_cards_in_inventory(user):
            card = self.cards.get_carta_stock_by_id(row["carta_id"])
            if card:
                result.append({**card, "owned": row["cantidad"]})
        return sorted(result, key=lambda c: (str(c.get("nombre", "")).casefold(), c["carta_id"]))

    def packs(self, user):
        return [(row["blister_tipo"], row["cantidad"]) for row in self.db.get_blisters_for_user(user) if row["cantidad"] > 0]

    def open_one(self, user, kind):
        pick = self.cards.get_random_card_blister_trampa if kind == "trampa" else self.cards.get_random_card_by_rarity
        chosen = [pick() for _ in range(3)]
        if not all(chosen) or not self.store.open_pack(user, kind, chosen):
            return False, "No pude abrir ese sobre. No se descontó nada."
        names = Counter(str(c.get("nombre") or "Carta") for c in chosen)
        result = "\n".join(f"• **{safe_label(name)}** ×{count}" for name, count in names.items())
        return True, f"🃏 **Abriste 1 sobre**\n{result}"

    async def play_card(self, request, guild, user, card_id, target=None, *, message_id=None):
        if not self.allowed(guild) or not isinstance(user, discord.Member):
            return False, "Jugá las cartas desde el servidor."
        channel = self.collaboration_channel(guild)
        if channel is None or not channel.permissions_for(user).view_channel:
            return False, "Todavía no hay una zona de cartas habilitada para vos."
        if target and (
            not isinstance(target, discord.Member) or target.bot or target.id == user.id
            or target.guild.id != guild.id or not channel.permissions_for(target).view_channel
        ):
            return False, "Elegí a otra persona del servidor que pueda ver la zona de cartas."
        card = self.cards.get_carta_stock_by_id(card_id)
        if not card:
            return False, "Esa carta ya no está en el catálogo."
        name = str(card.get("nombre") or "Carta")
        reservation = self.store.reserve_card(request, guild.id, user.id, getattr(target, "id", None), card_id)
        if reservation:
            return False, reservation
        description = f"**{safe_label(user.display_name)}** jugó **{safe_label(name)}**"
        description += f" contra **{safe_label(target.display_name)}**." if target else "."
        embed = discord.Embed(title="🃏 Carta en juego", description=description, color=discord.Color.purple())
        effect = {
            "MUTE_5_MIN": "Silencio dramático 🤫",
            "MUTE_10_MIN": "Silencio dramático 🤫",
            "MUTE_15_MIN": "Silencio dramático 🤫",
            "ROLE_TRAMPA_24H": "Maldición de utilería 🪄",
            "BROMA_DM": "Broma al Toque 😸",
            "BROMA_EPHEMERAL": "Una travesura rápida ✨",
        }.get(card.get("efecto"), "Una jugada para el chat ✨")
        embed.add_field(name=effect, value=" · ".join(filter(None, [
            safe_label(card.get("rareza"), 55), safe_label(card.get("descripcion"), 385),
        ])) or "Un efecto visual, sin cambiar roles ni silencios.")
        image = str(card.get("url_imagen") or "")
        try:
            if urlsplit(image).scheme in ("http", "https") and len(image) <= 512:
                embed.set_image(url=image)
        except ValueError:
            pass
        try:
            reply = channel.get_partial_message(message_id) if message_id else None
            msg = await channel.send(
                embed=embed, allowed_mentions=NO_PINGS,
                reference=reply.to_reference(fail_if_not_exists=False) if reply else None,
            )
        except (discord.HTTPException, OSError):
            self.store.finish_card(request, delivered=False)
            return False, "No se pudo publicar la carta. Te devolví la copia."
        if self.store.finish_card(request, delivered=True) and str(card.get("tipo_carta") or "").lower() == "trampa":
            self.db.log_trampa_uso(user.id, getattr(target, "id", None), card_id, name, guild.id, channel.id)
            if target:
                self.db.mark_trampa_enviada(user.id)
            else:
                self.db.bump_trampa_sin_objetivo(user.id)
        return True, f"🃏 **{safe_label(name)}** jugada. [Ver en {safe_label(channel.name)}]({msg.jump_url})."

    def open_lobbies(self, guild_id):
        return [
            lobby for lobby in impostor_core.get_all_lobbies()
            if lobby.guild_id == guild_id and lobby.is_open and not lobby.in_progress
            and lobby.phase != PHASE_END and lobby.all_players_count < lobby.max_slots
        ]

    async def join_lobby(self, i, channel_id):
        cog = self.bot.get_cog("ImpostorLobby")
        lobby = next((room for room in self.open_lobbies(i.guild.id) if room.channel_id == channel_id), None)
        if not cog or not lobby:
            return "Esa sala ya no está disponible. Tocá **Salas** para actualizar."
        _, note = await cog.service_join_lobby(i.guild, i.user, lobby.lobby_name, channel_id=channel_id)
        return note

    async def create_lobby(self, i, name, size, is_open):
        cog = self.bot.get_cog("ImpostorLobby")
        if not cog:
            return "Impostor no está disponible en este momento."
        if is_impostor_lobby_channel(i.channel_id):
            return "Abrí una sala nueva fuera de un lobby de Impostor."
        _, note = await cog.service_create_lobby(i.guild, i.user, name, is_open=is_open, jugadores=size)
        return note


async def setup(bot):
    cog = CentroToque(bot)
    if not cog.guild_id:
        await bot.add_cog(cog)
        return

    guild = discord.Object(id=cog.guild_id)
    # Este panel es del servidor de Anime al Toque. No ocupa un cupo global.
    discord.app_commands.guilds(guild)(cog.inicio.app_command)
    await bot.add_cog(cog)
    if bot.application_id is None:
        return

    slash = bot.tree.get_command("inicio", guild=guild)
    if slash is None:
        raise RuntimeError("El panel no quedó registrado en el servidor configurado")
    try:
        # Registrar solo /inicio conserva los demás comandos locales de Discord.
        await bot.http.upsert_guild_command(bot.application_id, guild.id, slash.to_dict(bot.tree))
    except discord.HTTPException as error:
        log.error("No se pudo publicar /inicio en su servidor (HTTP %s)", error.status)
    else:
        log.info("/inicio registrado en el servidor de Anime al Toque")
