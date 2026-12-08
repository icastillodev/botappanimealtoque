"""Read official scores from the web, never from a pasted share or a client."""
from __future__ import annotations

from datetime import date, timedelta
import os
from urllib.parse import urlsplit

import aiohttp

from .store import parse_round

WEB = "https://animealtoque.com/ahorcado/"
PUBLIC_API = WEB + "api/juego/ranking"
GATEWAY = WEB + "api/discord-hub.php"


class HangmanUnavailable(Exception):
    pass


class Hangman:
    def __init__(self):
        self.url = (os.getenv("AAT_HANGMAN_HUB_URL") or GATEWAY).strip()
        self.key = (os.getenv("AAT_HANGMAN_HUB_KEY") or os.getenv("AHORCADO_WEBHOOK_SECRET") or "").strip()
        endpoint = urlsplit(self.url)
        if endpoint.username or endpoint.password or endpoint.fragment or endpoint.query:
            raise ValueError("AAT_HANGMAN_HUB_URL must be a plain trusted endpoint URL")
        if not (
            endpoint.scheme == "https" and endpoint.hostname
            or endpoint.scheme == "http" and endpoint.hostname in ("localhost", "127.0.0.1", "::1")
        ):
            raise ValueError("AAT_HANGMAN_HUB_URL must use HTTPS or loopback")
        self.session: aiohttp.ClientSession | None = None

    @property
    def configured(self):
        return len(self.key) >= 24

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()

    async def _get(self, url, params, *, private=False):
        if private and not self.configured:
            raise HangmanUnavailable("No está configurado el servicio de resultados")
        headers = {"X-AAT-Hub-Key": self.key} if private else {}
        try:
            if self.session is None or self.session.closed:
                self.session = aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=5), cookie_jar=aiohttp.DummyCookieJar()
                )
            async with self.session.get(url, params=params, headers=headers, allow_redirects=False) as response:
                if response.status != 200:
                    raise HangmanUnavailable(f"Respuesta HTTP {response.status}")
                data = await response.json()
            if not isinstance(data, dict) or data.get("status") != "ok" or not isinstance(data.get("data"), dict):
                raise HangmanUnavailable("Respuesta sin resultados verificables")
            return data["data"]
        except (aiohttp.ClientError, ValueError, TimeoutError) as exc:
            raise HangmanUnavailable(type(exc).__name__) from exc

    async def state(self, user, reference: date, *, rank=False):
        params = {"action": "state", "discord_id": str(user)}
        if rank:
            params["rank"] = "1"
        data = await self._get(self.url, params, private=True)
        if data.get("day") != reference.isoformat() or data.get("month") != reference.strftime("%Y-%m"):
            raise HangmanUnavailable("Fecha del juego incompatible")
        days = data.get("days")
        if type(days) is not int or not 0 <= days <= reference.day:
            raise HangmanUnavailable("Progreso del mes inválido")
        info = data.get("round")
        if info is not None:
            try:
                uid, played, _, _ = parse_round(info)
            except (ValueError, TypeError, OverflowError) as exc:
                raise HangmanUnavailable("Partida sin verificar") from exc
            if uid != user or played != reference:
                raise HangmanUnavailable("La partida no corresponde a la cuenta o fecha")
        return data

    async def pages(self, reference: date):
        params = {"action": "feed"}
        cursor = ((reference - timedelta(days=1)).isoformat(), "0")
        for _ in range(20):
            data = await self._get(self.url, params, private=True)
            if data.get("day") != reference.isoformat():
                raise HangmanUnavailable("El día del bot y de la web no coincide")
            rows = data.get("rows")
            if not isinstance(rows, list) or len(rows) > 200:
                raise HangmanUnavailable("Lote de partidas inválido")
            for row in rows:
                try:
                    uid, day, _, _ = parse_round(row)
                except (ValueError, TypeError, OverflowError) as exc:
                    raise HangmanUnavailable("Partida sin verificar") from exc
                current = (day.isoformat(), str(uid))
                if not 0 <= (reference - day).days <= 1 or current <= cursor:
                    raise HangmanUnavailable("Lote fuera de orden o período")
                cursor = current
            yield rows
            bookmark = data.get("next")
            if bookmark is None:
                return
            if not rows or not isinstance(bookmark, dict) or (
                bookmark.get("day"), bookmark.get("discord_id")
            ) != cursor:
                raise HangmanUnavailable("Cursor de partidas inválido")
            params.update({"after_day": cursor[0], "after_id": cursor[1]})
        raise HangmanUnavailable("Hay más páginas de las que se pueden procesar en este ciclo")

    async def ranking(self, period):
        if period not in ("mes", "semana", "global"):
            raise ValueError(period)
        data = await self._get(PUBLIC_API, {"periodo": period})
        if data.get("period") != period or not isinstance(data.get("entries"), list):
            raise HangmanUnavailable("La clasificación no está disponible")
        return data
