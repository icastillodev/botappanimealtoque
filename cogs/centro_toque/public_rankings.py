from __future__ import annotations

from dataclasses import dataclass
import json
import math

import aiohttp
import discord

from .hangman import HangmanUnavailable, WEB as HANGMAN_WEB

VOTE_WEB = "https://animealtoque.com/votacion/2026/"
RANK_PERIODS = {"mes": "Mes", "semana": "Semana", "global": "Global"}
RANK_TITLES = {"mes": "del mes", "semana": "de la semana", "global": "histórico"}
NO_PINGS = discord.AllowedMentions.none()
VOTES_PER_PAGE = 15
MAX_PUBLIC_BYTES = 768 * 1024


class ElectionUnavailable(Exception):
    pass


@dataclass(frozen=True)
class ElectionResults:
    titles: tuple[str, ...]
    leaders: tuple[str, ...]
    leader_votes: int
    total: int


def parse_election(payload):
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise ElectionUnavailable
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ElectionUnavailable
    titles, leaders = data.get("titles"), data.get("leaders")
    high, total = data.get("leaderVotes"), data.get("total")
    if (
        not isinstance(titles, list) or not isinstance(leaders, list)
        or type(high) is not int or type(total) is not int or not 0 <= high <= total
        or any(not isinstance(s, str) or not s.strip() or len(s) > 120 for s in (*titles, *leaders))
        or bool(titles) != bool(leaders) or bool(leaders) != bool(high)
        or bool(titles) != bool(total)
    ):
        raise ElectionUnavailable
    title_set = set(titles)
    if len(title_set) != len(titles) or len(set(leaders)) != len(leaders) or not set(leaders).issubset(title_set):
        raise ElectionUnavailable
    return ElectionResults(tuple(titles), tuple(leaders), high, total)


async def fetch_election():
    try:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=5), cookie_jar=aiohttp.DummyCookieJar()
        ) as session:
            async with session.get(VOTE_WEB + "api.php", params={"action": "nominees"}, allow_redirects=False) as response:
                if response.status != 200:
                    raise ElectionUnavailable
                raw = bytearray()
                async for chunk in response.content.iter_chunked(32 * 1024):
                    raw.extend(chunk)
                    if len(raw) > MAX_PUBLIC_BYTES:
                        raise ElectionUnavailable
                return parse_election(json.loads(raw))
    except (aiohttp.ClientError, ValueError, TimeoutError) as exc:
        raise ElectionUnavailable from exc


def label(value, limit=100):
    text = " ".join(str(value or "").split())
    text = text if len(text) <= limit else text[:limit - 1].rstrip() + "…"
    return discord.utils.escape_markdown(discord.utils.escape_mentions(text))


def votes_embed(results, page=0):
    embed = discord.Embed(title="🗳️ Votación 2026 · Animes que recibieron votos", color=discord.Color.gold())
    if results is None:
        embed.description = "No pude consultar el recuento oficial. Podés abrir la votación en la web."
        return embed
    if not results.titles:
        embed.description = "Todavía no hay animes con votos. El primero que reciba un voto va a aparecer acá."
        return embed
    vote_text = f"**{results.leader_votes} {'voto' if results.leader_votes == 1 else 'votos'}**"
    leader_names = ", ".join(label(title, 55) for title in results.leaders[:4])
    extra_leaders = len(results.leaders) - 4
    if extra_leaders > 0:
        leader_names += f" y {extra_leaders} más"
    top = (f"🏆 **Va primero** · {leader_names} · {vote_text}" if len(results.leaders) == 1
           else f"🏆 **Empate en el primer lugar** · {vote_text} cada uno\n{leader_names}")
    offset = page * VOTES_PER_PAGE
    rows = "\n".join("• " + label(title) for title in results.titles[offset:offset + VOTES_PER_PAGE])
    embed.description = top + "\n\n**Animes votados**\n" + rows
    pages = max(1, math.ceil(len(results.titles) / VOTES_PER_PAGE))
    embed.set_footer(text=f"{len(results.titles)} {'anime' if len(results.titles) == 1 else 'animes'} · Página {page + 1}/{pages}")
    return embed


def hangman_embed(data, period):
    title = f"🏆 Ranking {RANK_TITLES[period]} · Ahorcado"
    if data is None:
        detail = "No pude traer el ranking oficial. Podés abrirlo en la web."
    else:
        detail = "\n".join(
            f"**#{row['position']}** {label(row.get('name') or row.get('username') or 'Jugador', 60)} · **{row['points']} pts**"
            for row in data["entries"][:10]
            if isinstance(row, dict) and type(row.get("position")) is int and type(row.get("points")) is int
        ) or "Todavía no hay jugadores con puntos en este período."
    embed = discord.Embed(title=title, description=detail, color=discord.Color.gold())
    embed.set_footer(text="Clasificación oficial del Ahorcado web")
    return embed


class OwnedReport(discord.ui.View):
    def __init__(self, owner, *, url, link):
        super().__init__(timeout=120)
        self.owner = owner
        self.message = None
        self.add_item(discord.ui.Button(label=link, url=url))

    def action(self, title, callback, *, disabled=False):
        button = discord.ui.Button(label=title, disabled=disabled)
        button.callback = callback
        self.add_item(button)
        return button

    async def interaction_check(self, i):
        if i.user.id == self.owner:
            return True
        await i.response.send_message("Solo quien abrió la consulta puede cambiar la vista.", ephemeral=True, allowed_mentions=NO_PINGS)
        return False

    async def on_timeout(self):
        actions = [item for item in self.children if item.url is None]
        for item in actions:
            item.disabled = True
        if actions and self.message:
            try:
                await self.message.edit(view=self, allowed_mentions=NO_PINGS)
            except discord.HTTPException:
                pass


class VoteReport(OwnedReport):
    def __init__(self, owner, results):
        super().__init__(owner, url=VOTE_WEB, link="Abrir votación")
        self.results = results
        self.page = 0
        self.pages = max(1, math.ceil(len(results.titles) / VOTES_PER_PAGE)) if results else 1
        if self.pages > 1:
            async def previous(i): await self.move(i, -1)
            async def following(i): await self.move(i, 1)
            self.previous = self.action("Anterior", previous, disabled=True)
            self.following = self.action("Siguiente", following)

    async def move(self, i, delta):
        self.page = max(0, min(self.pages - 1, self.page + delta))
        self.previous.disabled = self.page == 0
        self.following.disabled = self.page + 1 == self.pages
        await i.response.edit_message(embed=votes_embed(self.results, self.page), view=self, allowed_mentions=NO_PINGS)


class HangmanReport(OwnedReport):
    def __init__(self, owner, hangman):
        super().__init__(owner, url=HANGMAN_WEB + "#ranking", link="Ver en la web")
        self.hangman = hangman
        self.buttons = {}
        self.request = 0
        for period, name in RANK_PERIODS.items():
            async def choose(i, chosen=period):
                await self.change_period(i, chosen)
            self.buttons[period] = self.action(name, choose, disabled=period == "mes")

    async def embed(self, period):
        try:
            data = await self.hangman.ranking(period)
        except HangmanUnavailable:
            data = None
        return hangman_embed(data, period)

    async def change_period(self, i, period):
        self.request += 1
        request = self.request
        await i.response.defer()
        embed = await self.embed(period)
        if request != self.request:
            return
        for key, button in self.buttons.items():
            button.disabled = key == period
        await i.edit_original_response(embed=embed, view=self, allowed_mentions=NO_PINGS)
