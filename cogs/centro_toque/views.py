from __future__ import annotations

import logging

import discord

from cogs.economia.reclamar_service import reclaim_rewards

from .hangman import HangmanUnavailable, WEB
from .store import MONTH_GOAL, today

NO_PINGS = discord.AllowedMentions.none()
log = logging.getLogger(__name__)
GOLD = discord.Color.gold()
NAV = {
    "missions": ("Misiones", "🎯"), "cards": ("Mis cartas", "🃏"), "hangman": ("Ahorcado", "🪢"),
    "impostor": ("Impostor", "🎭"), "oracle": ("Preguntar a la IA", "🔮"),
}


def safe_label(text, limit=90):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(text or "").strip()[:limit]))


def home_embed():
    return discord.Embed(
        title="Anime al Toque · Mi panel",
        description=(
            "🔒 Solo vos ves este panel. Elegí qué querés hacer.\n\n"
            "🎯 **Misiones** · progreso y premios\n"
            "🃏 **Mis cartas** · abrir sobres y jugar una carta\n"
            "🪢 **Ahorcado** · reto de hoy y clasificación\n"
            "🎭 **Impostor** · entrar o armar una sala\n"
            "🔮 **Preguntar a la IA** · anime e historial de la comunidad"
        ),
        color=GOLD,
    )


class PublicPanel(discord.ui.View):
    def __init__(self, hub):
        super().__init__(timeout=None)
        button = discord.ui.Button(
            label="Abrir mi panel", emoji="🔒", style=discord.ButtonStyle.primary, custom_id="aat:hub:private:1",
        )

        async def open_private(i):
            if await permitted(hub, i):
                await render(i, home_embed(), PrivateHome(hub, i.user.id), replace=False)

        button.callback = open_private
        self.add_item(button)


class ReminderPanel(discord.ui.View):
    def __init__(self, hub):
        super().__init__(timeout=None)
        self.add_item(discord.ui.Button(label="Jugar hoy", url=WEB))
        status = discord.ui.Button(label="¿Ya lo hice?", custom_id="aat:daily:state:1")
        top = discord.ui.Button(label="Top del mes", custom_id="aat:daily:rank:1")

        async def check(i):
            if await permitted(hub, i):
                await show_status(hub, i, replace=False)

        async def ranking(i):
            if await permitted(hub, i):
                await show_rank(hub, i, "mes", replace=False)

        status.callback = check
        top.callback = ranking
        self.add_item(status)
        self.add_item(top)


class PrivateView(discord.ui.View):
    def __init__(self, hub, user):
        super().__init__(timeout=360)
        self.hub, self.user = hub, user

    async def interaction_check(self, i):
        if i.user.id != self.user:
            await i.response.send_message("Abrí tu propio panel desde **/inicio**.", ephemeral=True)
            return False
        return await permitted(self.hub, i)

    async def on_error(self, i, error, item):
        log.error("Panel de miembros: falló %s", type(item).__name__, exc_info=error)
        note = "No pude completar esa acción. Volvé a abrir **/inicio** e intentá de nuevo."
        if i.response.is_done():
            await i.followup.send(note, ephemeral=True, allowed_mentions=NO_PINGS)
        else:
            await i.response.send_message(note, ephemeral=True, allowed_mentions=NO_PINGS)

    def button(self, label, callback, *, row=0, style=discord.ButtonStyle.secondary, disabled=False):
        button = discord.ui.Button(label=label, style=style, row=row, disabled=disabled)
        button.callback = callback
        self.add_item(button)

    def link(self, label, url, *, row=0):
        self.add_item(discord.ui.Button(label=label, url=url, row=row))

    def back(self, section=None, *, row=4):
        async def go(i):
            if section is None:
                return await render(i, home_embed(), PrivateHome(self.hub, self.user), replace=True)
            await open_section(self.hub, i, section, replace=True)

        self.button("← Volver" if section else "⌂ Inicio", go, row=row)


class PrefixLauncher(PrivateView):
    def __init__(self, hub, user):
        super().__init__(hub, user)
        self.timeout = 60
        self.opened = False
        self.button("Abrir mi panel", self.open_private, style=discord.ButtonStyle.primary)

    async def open_private(self, i):
        if self.opened:
            return await i.response.send_message("Ese panel ya se abrió.", ephemeral=True, allowed_mentions=NO_PINGS)
        self.opened = True
        try:
            await render(i, home_embed(), PrivateHome(self.hub, self.user), replace=False)
        except discord.HTTPException:
            self.opened = False
            raise
        self.stop()
        if i.message:
            try:
                await i.message.delete()
            except discord.NotFound:
                pass
            except discord.HTTPException:
                try:
                    await i.message.edit(view=None)
                except discord.HTTPException as error:
                    log.debug("No se pudo limpiar el lanzador temporal (%s)", error.status)


class PrivateHome(PrivateView):
    def __init__(self, hub, user):
        super().__init__(hub, user)
        for slot, (label, icon) in NAV.items():
            item = discord.ui.Button(label=label, emoji=icon, row=0)

            async def select(i, current=slot):
                await open_section(hub, i, current, replace=True)

            item.callback = select
            self.add_item(item)


async def permitted(hub, i):
    if not hub.allowed(i.guild) or not isinstance(i.user, discord.Member):
        await i.response.send_message("Ese panel se usa dentro del Discord de Anime al Toque.", ephemeral=True)
        return False
    return True


async def render(i, embed, view, *, replace, note=None):
    if i.response.is_done():
        return await i.edit_original_response(content=note, embed=embed, view=view, allowed_mentions=NO_PINGS)
    if replace:
        return await i.response.edit_message(content=note, embed=embed, view=view, allowed_mentions=NO_PINGS)
    return await i.response.send_message(content=note, embed=embed, view=view, ephemeral=True, allowed_mentions=NO_PINGS)


async def wait_response(i, replace):
    if not i.response.is_done():
        await i.response.defer(ephemeral=True, thinking=not replace)


async def open_section(hub, i, section, *, replace=False):
    if not await permitted(hub, i):
        return
    if section == "missions":
        return await show_missions(hub, i, "diaria", replace=replace)
    if section == "hangman":
        return await show_hangman(hub, i, replace=replace)
    from .game_views import show_cards, show_impostor, show_oracle
    handlers = {"cards": show_cards, "impostor": show_impostor, "oracle": show_oracle}
    return await handlers[section](hub, i, replace=replace)


def _needed(row, *requirements):
    return all(int(row.get(name) or 0) >= n for name, n in requirements)


def _line(title, detail, claimed, ready, reward=0):
    icon = "✅" if claimed else "🎁" if ready else "◻️"
    tail = f" · {reward} Toque" if reward else ""
    return f"{icon} **{title}**{tail}\n{detail}"


def daily_description(row, rewards):
    def n(key):
        return int(row.get(key) or 0)

    return "\n\n".join([
        _line("Actividad", f"Mensajes {min(n('mensajes_servidor'), 10)}/10 · reacciones {min(n('reacciones_servidor'), 3)}/3 · Oráculo {min(n('oraculo_preguntas'), 1)}/1",
              n("completado_diaria_actividad"), _needed(row, ("mensajes_servidor", 10), ("reacciones_servidor", 3), ("oraculo_preguntas", 1)), rewards.get("diaria_actividad")),
        _line("Jugá una trampa", "Usá una carta trampa desde **Mis cartas**.",
              n("completado_diaria_trampa"), n("trampa_enviada") or n("trampa_sin_objetivo"), rewards.get("diaria_trampa")),
        _line("Dados", f"Tirada casual {min(n('dia_roll_casual'), 1)}/1 · con apuesta {min(n('dia_roll_bet'), 1)}/1 · **?roll** y **?rollp**.",
              n("completado_diaria_rolls"), _needed(row, ("dia_roll_casual", 1), ("dia_roll_bet", 1)), rewards.get("diaria_rolls")),
        _line("Piedra, papel o tijera", f"Partida {min(n('dia_rps'), 1)}/1 · **?ppsretar**.",
              n("completado_diaria_rps"), n("dia_rps"), rewards.get("diaria_rps")),
        _line("Ahorcado", "Terminá el reto de hoy con Discord conectado. Se cobra solo.",
              n("completado_diaria_ahorcado"), False, rewards.get("diaria_ahorcado")),
    ])


def weekly_description(row, rewards):
    debate = ("debate_post", 1), ("videos_reaccion", 1), ("media_escrito", 1)
    special = ("impostor_partidas", 3), ("impostor_victorias", 1)
    mini = ("mg_ret_roll_apuesta", 1), ("mg_roll_casual", 1), ("mg_duelo", 1)

    def n(key):
        return int(row.get(key) or 0)

    last = bool(n("mg_voto_dom") or n("mg_ahorcado"))
    return "\n\n".join([
        _line("Comunidad", f"Debate {min(n('debate_post'), 1)}/1 · videos {min(n('videos_reaccion'), 1)}/1 · multimedia {min(n('media_escrito'), 1)}/1.",
              n("completado"), _needed(row, *debate), rewards.get("semanal")),
        _line("Especial Impostor", f"{min(n('impostor_partidas'), 3)}/3 partidas · {min(n('impostor_victorias'), 1)}/1 victoria.",
              n("completado_especial"), _needed(row, *special), rewards.get("especial_semanal")),
        _line("Minijuegos", f"Apuesta {min(n('mg_ret_roll_apuesta'), 1)}/1 · casual {min(n('mg_roll_casual'), 1)}/1 · duelo {min(n('mg_duelo'), 1)}/1 · Ahorcado {int(last)}/1.",
              n("completado_minijuegos"), last and _needed(row, *mini), rewards.get("minijuegos_semanal")),
    ])


async def show_missions(hub, i, scope, *, replace, claim=False):
    labels = {"diaria": "Diarias", "semanal_all": "Semanales", "mes": "Mensual"}
    rewards = hub.cfg.get("rewards") or {}
    note, eligible = None, False
    view = PrivateView(hub, i.user.id)

    if scope == "mes":
        await wait_response(i, replace)
        try:
            data = await hub.state(i.user.id)
        except HangmanUnavailable:
            detail = "No pude consultar tu progreso oficial ahora. Probá de nuevo en un rato."
        else:
            month, count = data["month"], data["days"]
            paid = hub.store.month_claimed(i.user.id, month)
            if claim and hub.store.claim_month(i.user.id, month, count, reference=today()):
                hub.blister_bonus(i.user.id)
                paid = True
                note = "🎁 ¡Cobraste **1 sobre trampa**! Lo encontrás en Mis cartas."
            eligible = not paid and count >= MONTH_GOAL
            detail = (
                f"Completá el ahorcado diario en **{MONTH_GOAL} días distintos** de este mes con Discord conectado.\n\n"
                f"**{min(count, MONTH_GOAL)}/{MONTH_GOAL} días** · Premio **1 sobre trampa**"
                + ("\n✅ Ya cobrado este mes." if paid else "\n🎁 Disponible para cobrar." if eligible else "")
            )
    else:
        if claim:
            _, successes, errors = reclaim_rewards(hub.db, hub.cfg, i.user.id, scope)
            note = "\n".join(successes)[:1300] if successes else "Todavía no hay recompensas nuevas para cobrar en esta pestaña."
            if not successes and any("error interno" in err for err in errors):
                note = "No pude cobrar una misión. Probá de nuevo en un rato."
        if scope == "diaria":
            detail = daily_description(hub.db.get_progress_diaria(i.user.id), rewards)
        else:
            detail = weekly_description(hub.db.get_progress_semanal(i.user.id), rewards)
        eligible = True

    for key, label in labels.items():
        async def tab(interaction, which=key):
            await show_missions(hub, interaction, which, replace=True)

        view.button(label, tab, disabled=key == scope, style=discord.ButtonStyle.primary if key == scope else discord.ButtonStyle.secondary)

    async def collect(interaction):
        await show_missions(hub, interaction, scope, replace=True, claim=True)

    if eligible:
        view.button("Cobrar lo listo", collect, row=1, style=discord.ButtonStyle.success)
    view.link("Jugar ahorcado", WEB, row=1)

    async def cards(interaction):
        await open_section(hub, interaction, "cards", replace=True)

    async def impostor(interaction):
        await open_section(hub, interaction, "impostor", replace=True)

    async def quick_games(interaction):
        from .quick_games import menu
        await menu(hub, interaction)

    if scope == "diaria":
        view.button("Mis cartas", cards, row=1)
    if scope == "semanal_all":
        view.button("Ir a Impostor", impostor, row=1)
    if scope in ("diaria", "semanal_all"):
        view.button("Dados y PPT", quick_games, row=1)
    view.back()
    return await render(i, discord.Embed(title=f"🎯 Misiones · {labels[scope]}", description=detail, color=GOLD), view, replace=replace, note=note)


def hangman_actions(hub, i, *, also_top=True):
    view = PrivateView(hub, i.user.id)
    view.link("Jugar hoy", WEB)

    async def check(interaction):
        await show_status(hub, interaction, replace=True)

    async def top(interaction):
        await show_rank(hub, interaction, "mes", replace=True)

    view.button("¿Ya lo hice?", check)
    if also_top:
        view.button("Top del mes", top)
    view.back()
    return view


async def show_hangman(hub, i, *, replace, note=None):
    embed = discord.Embed(
        title="🪢 Ahorcado · Liga de Anime al Toque",
        description="Jugá el reto de hoy con Discord conectado. Al terminar, el bot acredita tu diaria. "
                    "Los puntos del ranking web son distintos de los Toque points.\n\n"
                    "Cada día hay un anuncio en #general. Tu resultado y tu premio solo los ves vos.",
        color=GOLD,
    )
    await render(i, embed, hangman_actions(hub, i), replace=replace, note=note)


async def show_status(hub, i, *, replace):
    await wait_response(i, replace)
    rank = None
    try:
        status = await hub.state(i.user.id, rank=True)
    except HangmanUnavailable:
        saved = hub.store.daily(i.user.id, today())
        if not saved:
            detail = "No pude consultar tu partida ahora. Probá de nuevo o mirá **Mi actividad** en la web."
    else:
        rank = status.get("rank")
        saved = hub.store.daily(i.user.id, today()) if status["round"] else None
        if not saved:
            detail = "Todavía no hay un resultado de hoy ligado a tu cuenta. Jugá y terminalo con Discord conectado."
    if saved:
        won = saved["outcome"] == "won"
        detail = ("🏆 Lo adivinaste." if won else "✅ Terminaste el reto.") + (
            f"\n**{saved['score']} puntos** del ranking web."
            f"\n**{saved['toque']} Toque points** acreditados con esta sincronización."
        )
        if saved["blisters"]:
            detail += f"\n🃏 **{saved['blisters']} sobre(s)** en Mis cartas."
    if isinstance(rank, dict) and type(rank.get("position")) is int and type(rank.get("points")) is int:
        detail += f"\n\n**#{rank['position']}** en el mes · **{rank['points']} pts** acumulados."
    await render(i, discord.Embed(title="Tu reto de hoy", description=detail, color=GOLD),
                 hangman_actions(hub, i), replace=replace)


async def show_rank(hub, i, period, *, replace):
    await wait_response(i, replace)
    labels = {"mes": "Mes", "semana": "Semana", "global": "Global"}
    try:
        data = await hub.hangman.ranking(period)
    except HangmanUnavailable:
        detail = "No pude traer la clasificación oficial. Podés abrirla en la web."
    else:
        lines = [
            f"**#{row['position']}** {safe_label(row.get('name') or row.get('username') or 'Jugador', 60)} · **{row['points']} pts**"
            for row in data["entries"][:10]
            if isinstance(row, dict) and type(row.get("position")) is int and type(row.get("points")) is int
        ]
        detail = "\n".join(lines) or "Todavía no hay jugadores con puntos en este período."
    view = PrivateView(hub, i.user.id)
    for key, name in labels.items():
        async def tab(interaction, which=key):
            await show_rank(hub, interaction, which, replace=True)

        view.button(name, tab, disabled=period == key)
    view.link("Ver en la web", WEB + "#ranking")
    view.back("hangman")
    return await render(i, discord.Embed(title=f"🏆 Ahorcado · {labels[period]}", description=detail, color=GOLD),
                        view, replace=replace)
