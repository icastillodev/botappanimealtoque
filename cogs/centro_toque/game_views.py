from __future__ import annotations

import logging
from urllib.parse import urlsplit

import discord

from cogs.impostor import core as impostor_core

from .views import GOLD, NO_PINGS, PrivateView, permitted, render, safe_label, wait_response

log = logging.getLogger(__name__)


def plain(value, limit=100):
    return str(value or "").strip()[:limit]


def card_label(card):
    return plain(card.get("nombre") or "Carta", 82)


def short_card(card):
    kind = "Trampa" if str(card.get("tipo_carta") or "").lower() == "trampa" else "Colección"
    return f"{kind} · {plain(card.get('rareza'), 25) or 'Sin rareza'} · ×{card['owned']}"


async def show_cards(hub, i, *, replace, note=None, page=0):
    cards = hub.deck(i.user.id)
    packs = hub.packs(i.user.id)
    balance = hub.db.get_user_economy(i.user.id) or {}
    count = sum(n for _, n in packs)
    pages = max(1, (len(cards) + 19) // 20)
    page = max(0, min(page, pages - 1))
    paused = hub.store.pref(i.guild.id, i.user.id, "cards_paused")
    description = f"**{balance.get('puntos_actuales', 0)} Toque points** · **{count} sobres** · **{len(cards)} cartas distintas**"
    if cards:
        description += "\n\nElegí una carta para ver el arte, el efecto y a quién tirársela."
        if pages > 1:
            description += f" Página **{page + 1}/{pages}**."
    else:
        description += "\n\nTodavía no tenés cartas. Abrí un sobre o conseguí el de regreso jugando el ahorcado."
    if paused:
        description += "\n🛡️ Pausaste las cartas que te puedan tirar."
    view = PrivateView(hub, i.user.id)
    if cards:
        options = [
            discord.SelectOption(label=card_label(card), value=str(card["carta_id"]), description=short_card(card)[:100])
            for card in cards[page * 20:(page + 1) * 20]
        ]
        select = discord.ui.Select(placeholder="Elegí una carta", options=options, row=0)

        async def choose(it):
            await show_card(hub, it, int(select.values[0]), page=page)

        select.callback = choose
        view.add_item(select)

    async def prev(it):
        await show_cards(hub, it, replace=True, page=page - 1)

    async def next_(it):
        await show_cards(hub, it, replace=True, page=page + 1)

    if pages > 1:
        view.button("← Anterior", prev, row=1, disabled=page == 0)
        view.button("Siguiente →", next_, row=1, disabled=page + 1 >= pages)

    async def open_(it):
        if len(packs) == 1:
            _, result = hub.open_one(it.user.id, packs[0][0])
            return await show_cards(hub, it, replace=True, note=result, page=page)
        return await pick_pack(hub, it, page=page)

    async def shop(it):
        await show_shop(hub, it, page=page)

    async def pause(it):
        new = hub.store.toggle(it.guild.id, it.user.id, "cards_paused")
        text = "Pausaste las cartas dirigidas a vos." if new else "Volvés a poder recibir cartas."
        await show_cards(hub, it, replace=True, note=text, page=page)

    view.button("Abrir 1 sobre", open_, row=2, style=discord.ButtonStyle.success, disabled=not packs)
    view.button("Tienda", shop, row=2)
    view.button("Reactivar recepción" if paused else "Pausar recepción", pause, row=2)
    view.back()
    await render(i, discord.Embed(title="🃏 Mi colección", description=description, color=GOLD), view, replace=replace, note=note)


async def pick_pack(hub, i, *, page):
    view = PrivateView(hub, i.user.id)
    options = [
        discord.SelectOption(label=f"Sobre {plain(kind, 75)} · ×{count}", value=plain(kind, 100))
        for kind, count in hub.packs(i.user.id)[:25]
    ]
    if not options:
        return await show_cards(hub, i, replace=True, note="No quedan sobres para abrir.", page=page)
    select = discord.ui.Select(placeholder="¿Qué sobre querés abrir?", options=options)

    async def open_(it):
        _, note = hub.open_one(it.user.id, select.values[0])
        await show_cards(hub, it, replace=True, note=note, page=page)

    select.callback = open_
    view.add_item(select)
    view.back("cards")
    await render(i, discord.Embed(title="Abrir un sobre", description="Elegí uno. Te da tres cartas y los demás sobres quedan guardados.", color=GOLD),
                 view, replace=True)


async def show_shop(hub, i, *, page):
    cost = int(hub.shop.get("price_blister_trampa") or 0)
    balance = (hub.db.get_user_economy(i.user.id) or {}).get("puntos_actuales", 0)
    detail = f"Tu saldo **{balance} Toque points**.\n\n"
    detail += f"**1 sobre trampa** · {cost} Toque points.\nIncluye tres cartas." if cost > 0 else "El sobre trampa no está a la venta ahora."
    view = PrivateView(hub, i.user.id)

    async def buy(it):
        if hub.store.buy_pack(it.user.id, cost):
            hub.blister_bonus(it.user.id)
            note = "🃏 Compraste **1 sobre trampa**. Ya está listo para abrir."
        else:
            note = "No se pudo comprar el sobre. Revisá tu saldo."
        await show_cards(hub, it, replace=True, note=note, page=page)

    if cost > 0:
        view.button(f"Comprar 1 por {cost}", buy, style=discord.ButtonStyle.success, disabled=balance < cost)
    view.back("cards")
    await render(i, discord.Embed(title="Tienda de cartas", description=detail, color=GOLD), view, replace=True)


async def show_card(hub, i, card_id, *, page=0, target=None):
    owned = hub.db.get_card_from_inventory(i.user.id, card_id)
    card = hub.cards.get_carta_stock_by_id(card_id)
    if not owned or not card:
        return await show_cards(hub, i, replace=True, note="No te queda esa carta.", page=page)
    view = PrivateView(hub, i.user.id)
    desc = short_card({**card, "owned": owned["cantidad"]}) + "\n\n"
    desc += (safe_label(card.get("descripcion"), 380) or "Una jugada visual para el chat.") + "\n\n"
    desc += "Gasta **1 copia**. La jugada es visual y no silencia ni cambia roles."
    if target:
        desc += f"\nObjetivo **{safe_label(target.display_name)}**."
    embed = discord.Embed(title=f"🃏 {safe_label(card_label(card))}", description=desc, color=GOLD)
    image = str(card.get("url_imagen") or "")
    try:
        if urlsplit(image).scheme in ("http", "https") and len(image) <= 512:
            embed.set_image(url=image)
    except ValueError:
        pass
    selector = discord.ui.UserSelect(placeholder="Elegir a quién tirársela", min_values=1, max_values=1, row=0)

    async def choose(it):
        member = selector.values[0]
        if not isinstance(member, discord.Member) or member.bot or member.id == it.user.id:
            return await it.response.send_message("Elegí a otra persona del servidor.", ephemeral=True)
        await show_card(hub, it, card_id, page=page, target=member)

    async def play(it, member=None):
        await wait_response(it, True)
        _, note = await hub.play_card(it.id, it.guild, it.user, card_id, member)
        await show_cards(hub, it, replace=True, note=note, page=page)

    selector.callback = choose
    view.add_item(selector)
    if target:
        async def directed(it):
            await play(it, target)

        view.button("Confirmar y tirar", directed, row=1, style=discord.ButtonStyle.success)

    async def without_target(it):
        await play(it)

    async def back(it):
        await show_cards(hub, it, replace=True, page=page)

    view.button("Tirar sin objetivo", without_target, row=1)
    view.button("← Mis cartas", back, row=2)
    await render(i, embed, view, replace=True)


class LobbyForm(discord.ui.Modal, title="Crear sala de Impostor"):
    name = discord.ui.TextInput(label="Nombre de la sala", max_length=40)
    slots = discord.ui.TextInput(label="Cupo (opcional)", placeholder="Dejá vacío para el cupo habitual", max_length=2, required=False)

    def __init__(self, hub, is_open):
        super().__init__(timeout=180)
        self.hub, self.is_open = hub, is_open

    async def on_submit(self, i):
        if not await permitted(self.hub, i):
            return
        await wait_response(i, False)
        name = str(self.name.value).strip()
        raw = str(self.slots.value).strip()
        if not name or (raw and not raw.isascii()) or (raw and not raw.isdecimal()):
            return await i.edit_original_response(content="Escribí un nombre y, si querés, un cupo numérico.")
        note = await self.hub.create_lobby(i, name, int(raw) if raw else None, self.is_open)
        await show_impostor(self.hub, i, replace=False, note=note)


async def show_impostor(hub, i, *, replace, note=None):
    view = PrivateView(hub, i.user.id)
    lobby = impostor_core.get_lobby_by_user(i.user.id)
    mine = lobby if lobby and lobby.guild_id == i.guild.id else None
    rooms = hub.open_lobbies(i.guild.id)
    desc = f"**{len(rooms)} salas abiertas** con lugar. Entrá directo desde este panel o creá la tuya."
    if mine:
        ch = i.guild.get_channel(mine.channel_id)
        desc = f"Estás en **{safe_label(mine.lobby_name, 55)}**. Volvé al canal para jugar."
        if ch:
            view.link("Ir a mi sala", ch.jump_url, row=0)

        async def leave(it):
            await wait_response(it, True)
            engine = hub.bot.get_cog("ImpostorLobby")
            _, reply = await engine.service_leave_lobby(it.user) if engine else (False, "Impostor no está disponible.")
            await show_impostor(hub, it, replace=True, note=reply)

        view.button("Salir de mi sala", leave, row=0)
    elif rooms:
        if len(rooms) == 1:
            async def join(it):
                await wait_response(it, True)
                reply = await hub.join_lobby(it, rooms[0].channel_id)
                await show_impostor(hub, it, replace=True, note=reply)

            view.button(f"Entrar a {plain(rooms[0].lobby_name, 55)}", join, row=0, style=discord.ButtonStyle.success)
        else:
            opts = [discord.SelectOption(
                label=plain(room.lobby_name or "Sala"), value=str(room.channel_id),
                description=f"{room.all_players_count}/{room.max_slots} jugadores",
            ) for room in rooms[:25]]
            select = discord.ui.Select(placeholder="Elegí una sala abierta", options=opts, row=0)

            async def join(it):
                await wait_response(it, True)
                reply = await hub.join_lobby(it, int(select.values[0]))
                await show_impostor(hub, it, replace=True, note=reply)

            select.callback = join
            view.add_item(select)
    else:
        desc = "No hay salas abiertas con lugar. Creá una y compartí el canal con tu gente."

    async def open_room(it):
        await it.response.send_modal(LobbyForm(hub, True))

    async def closed_room(it):
        await it.response.send_modal(LobbyForm(hub, False))

    async def refresh(it):
        await show_impostor(hub, it, replace=True)

    async def stats(it):
        await show_impostor_stats(hub, it)

    if mine is None:
        view.button("Crear sala abierta", open_room, row=1, style=discord.ButtonStyle.primary)
        view.button("Crear sala por invitación", closed_room, row=1)
    view.button("Actualizar salas", refresh, row=2)
    view.button("Mis estadísticas", stats, row=2)
    view.back()
    await render(i, discord.Embed(title="🎭 Impostor", description=desc, color=GOLD), view, replace=replace, note=note)


async def show_impostor_stats(hub, i):
    row = hub.db.get_impostor_stats(i.user.id)
    desc = (
        f"**{row.get('games_played', 0)} partidas jugadas**\n"
        f"Victorias de impostor **{row.get('wins_impostor', 0)}** · victorias de social **{row.get('wins_social', 0)}**."
    )
    view = PrivateView(hub, i.user.id)
    view.back("impostor")
    await render(i, discord.Embed(title="🎭 Mis estadísticas", description=desc, color=GOLD), view, replace=True)


class OracleForm(discord.ui.Modal, title="Una pregunta para el Oráculo"):
    question = discord.ui.TextInput(
        label="¿Qué querés saber?", style=discord.TextStyle.paragraph, max_length=350,
        placeholder="Ej. ¿Qué anime recomendaron ayer en el Discord?",
    )

    def __init__(self, hub):
        super().__init__(timeout=180)
        self.hub = hub

    async def on_submit(self, i):
        if not await permitted(self.hub, i):
            return
        oracle = self.hub.bot.get_cog("Oraculo")
        question = str(self.question.value).strip()
        if not question or oracle is None:
            return await i.response.send_message("El Oráculo no está disponible o la pregunta está vacía.", ephemeral=True)
        await wait_response(i, False)
        try:
            lore = await oracle._history.panel_answer(i, question)
            if lore is not None:
                return await i.edit_original_response(content=lore[:1960], allowed_mentions=NO_PINGS)
            wait = oracle._oracle_cooldown_retry_after(i.user.id)
            if wait > 0:
                return await i.edit_original_response(content=f"Esperá {wait:.0f} s antes de volver a preguntar.")
            oracle._oracle_mark_use(i.user.id)
            embed, _, _ = await oracle._build_oracle_embed(
                nombre_visible=i.user.display_name, mencion=i.user.mention, pregunta=question, author_id=i.user.id,
            )
            oracle._record_oracle_use(i.user.id)
            await i.edit_original_response(embed=embed, allowed_mentions=NO_PINGS)
        except Exception:
            log.exception("Falló una consulta del panel del Oráculo")
            await i.edit_original_response(content="No pude responder ahora. Probá otra vez en un rato.", allowed_mentions=NO_PINGS)


async def show_oracle(hub, i, *, replace):
    view = PrivateView(hub, i.user.id)

    async def ask(it):
        await it.response.send_modal(OracleForm(hub))

    view.button("Escribir una pregunta", ask, style=discord.ButtonStyle.primary)
    view.back()
    embed = discord.Embed(
        title="🔮 Oráculo de Anime al Toque",
        description=(
            "Preguntá de anime, manga o del historial de la comunidad. Esta respuesta la ves solo vos.\n\n"
            "**Ejemplos**\n• ¿Qué recomendaron en el historial del Discord esta semana?\n"
            "• ¿Quién habló más hoy en este canal?\n• ¿Qué anime corto puedo mirar en una noche?\n\n"
            "Para seguir una conversación en público, arrobá al bot y respondé a su mensaje."
        ),
        color=GOLD,
    )
    await render(i, embed, view, replace=replace)
