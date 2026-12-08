"""Button entry points for existing daily dice and rock/paper/scissors."""
from __future__ import annotations

import random

import discord

from cogs.impostor.zone import is_impostor_lobby_channel

from .views import GOLD, PrivateView, permitted, render


def in_guild(row, guild_id):
    return bool(row and int(row.get("guild_id") or 0) == guild_id)


async def game_room_only(hub, i):
    if hub.allows_public_game(i.channel) and not is_impostor_lobby_channel(i.channel_id):
        return True
    channel = hub.collaboration_channel(i.guild)
    message = "Los retos entre miembros van en el canal de juegos, para no llenar este chat."
    if channel and channel.permissions_for(i.user).view_channel:
        message += f" Abrí **/inicio** en {channel.mention}."
    await i.response.send_message(message, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
    return False


def right_invite_room(hub, i, row):
    return in_guild(row, i.guild.id) and hub.allows_public_game(i.guild.get_channel(int(row.get("channel_id") or 0)))


async def menu(hub, i, *, note=None):
    view = PrivateView(hub, i.user.id)
    games = hub.bot.get_cog("Economia Minijuegos")

    async def roll(it):
        hub.db.mark_minijuego_semanal(it.user.id, "mg_roll_casual")
        hub.db.mark_diaria_minijuego_hecho(it.user.id, "dia_roll_casual")
        await menu(hub, it, note=f"🎲 Sacaste **{random.randint(1, 100)}**. La tirada casual ya cuenta.")

    async def challenge_dice(it):
        await choose_rival(hub, it, "dados")

    async def challenge_ppt(it):
        await choose_rival(hub, it, "ppt")

    view.button("Tirar dado", roll, style=discord.ButtonStyle.primary)
    if games:
        view.button("Retar a dados", challenge_dice)
        view.button("Jugar piedra, papel o tijera", challenge_ppt)

        async def accept_roll(it):
            if not await game_room_only(hub, it):
                return
            row = hub.db.minijuego_invite_pending_for_target_kinds(it.user.id, ("roll_bet", "roll_casual"))
            if not right_invite_room(hub, it, row):
                return await menu(hub, it, note="Ya no tenés un reto de dados pendiente.")
            await games.aat_roll_aceptar.callback(games, it)

        async def accept_ppt(it):
            row = hub.db.minijuego_invite_pending_for_target_kinds(it.user.id, ("rps_bet", "rps_casual"))
            if not right_invite_room(hub, it, row):
                return await menu(hub, it, note="Ya no tenés un reto de PPT pendiente.")
            await games.aat_rps_aceptar.callback(games, it)

        if in_guild(hub.db.minijuego_invite_pending_for_target_kinds(i.user.id, ("roll_bet", "roll_casual")), i.guild.id):
            view.button("Aceptar reto de dados", accept_roll, row=1)
        if right_invite_room(hub, i, hub.db.minijuego_invite_pending_for_target_kinds(i.user.id, ("rps_bet", "rps_casual"))):
            view.button("Aceptar reto de PPT", accept_ppt, row=1)
        if right_invite_room(hub, i, hub.db.minijuego_invite_pending_rps_for_user(i.user.id)):
            for pick in ("piedra", "papel", "tijera"):
                async def play(it, current=pick):
                    row = hub.db.minijuego_invite_pending_rps_for_user(it.user.id)
                    if not right_invite_room(hub, it, row):
                        return await menu(hub, it, note="Esa partida ya no está abierta.")
                    await games.aat_rps_elegir.callback(games, it, current)

                view.button(pick.capitalize(), play, row=2)
    view.back("missions")
    await render(i, discord.Embed(
        title="🎲 Minijuegos", color=GOLD,
        description="Tirá un dado o elegí a quién retar. Volvé a este panel para aceptar retos o hacer tu jugada en privado.",
    ), view, replace=True, note=note)


async def choose_rival(hub, i, kind):
    if not await game_room_only(hub, i):
        return
    view = PrivateView(hub, i.user.id)
    people = discord.ui.UserSelect(placeholder="Elegí una persona del servidor")

    async def selected(it):
        opponent = people.values[0]
        if not isinstance(opponent, discord.Member) or opponent.bot or opponent.id == it.user.id:
            return await it.response.send_message("Elegí a otra persona que pueda jugar.", ephemeral=True)
        if not await game_room_only(hub, it):
            return
        if kind == "dados":
            return await it.response.send_modal(DiceInvite(hub, opponent.id))
        games = hub.bot.get_cog("Economia Minijuegos")
        if games is None:
            return await it.response.send_message("PPT no está disponible ahora.", ephemeral=True)
        await games.aat_rps_retar.callback(games, it, opponent, 0)

    people.callback = selected
    view.add_item(people)

    async def back(it):
        await menu(hub, it)

    view.button("← Minijuegos", back, row=2)
    await render(i, discord.Embed(
        title="Reto de dados" if kind == "dados" else "Reto de piedra, papel o tijera",
        description="Invitá a alguien. La otra persona tiene que aceptar.", color=GOLD,
    ), view, replace=True)


class DiceInvite(discord.ui.Modal, title="Invitar a un reto de dados"):
    stake = discord.ui.TextInput(label="Toque points por jugador (0 a 5000)", default="0", max_length=4)

    def __init__(self, hub, opponent):
        super().__init__(timeout=120)
        self.hub, self.opponent = hub, opponent

    async def on_submit(self, i):
        if not await permitted(self.hub, i):
            return
        games = self.hub.bot.get_cog("Economia Minijuegos")
        opp = i.guild.get_member(self.opponent)
        raw = str(self.stake.value).strip()
        if not games or not opp or not raw.isascii() or not raw.isdecimal() or not 0 <= int(raw) <= 5000:
            return await i.response.send_message("El reto necesita un jugador y entre 0 y 5000 Toque points.", ephemeral=True)
        if not await game_room_only(self.hub, i):
            return
        await games.aat_roll_retar.callback(games, i, opp, int(raw))
