"""The game server.

Phones and the big screen connect to the public port. Claude's controls are on a
second port that only this computer can reach, and need a token.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

import segno
from aiohttp import WSMsgType, web
from pydantic import ValidationError

from .address import addresses
from .chat import Chats
from .engine import TableError
from .host_tools import TOOLS
from .language import ENGLISH, closest, languages, page_words
from .room import ROOT, Room, Seat

log = logging.getLogger("table")

PUBLIC = ROOT / "public"
PAGES = {
    "/": ("index.html", "text/html"),
    "/table": ("table.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/errors.js": ("errors.js", "text/javascript"),
    "/connect.js": ("connect.js", "text/javascript"),
    "/language.js": ("language.js", "text/javascript"),
    "/board.js": ("board.js", "text/javascript"),
    "/chat.js": ("chat.js", "text/javascript"),
    "/phone.js": ("phone.js", "text/javascript"),
    "/table.js": ("table.js", "text/javascript"),
}
HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; "
    "connect-src 'self' ws: wss:; base-uri 'none'; frame-ancestors 'none'",
}
LIMIT_WINDOW = 5  # seconds


class Limit:
    """Allows `most` events every few seconds."""

    def __init__(self, most: float) -> None:
        self.most, self.count, self.since = most, 0, time.monotonic()

    def allows(self) -> bool:
        now = time.monotonic()
        if now - self.since > LIMIT_WINDOW:
            self.count, self.since = 0, now
        self.count += 1
        return self.count <= self.most


class Device:
    """One connected phone or screen."""

    def __init__(self, socket: web.WebSocketResponse, message_limit: float, is_host: bool) -> None:
        self.socket = socket
        self.is_host = is_host  # it's a browser on this computer, so its big screen may tell Claude what to do
        self.chat: dict | None = None  # the chat it was last sent
        self.kind: str | None = None  # "table", "player", or None before it says hello
        self.name: str | None = None
        self.language = ENGLISH
        self.changed = asyncio.Event()
        self.limit = Limit(message_limit)

    async def send(self, message: dict) -> None:
        with contextlib.suppress(ConnectionError):  # it has just disconnected
            await self.socket.send_str(json.dumps(message))


def page_version() -> str:
    """Changes whenever any file sent to browsers changes."""
    return hashlib.sha256(b"".join((PUBLIC / name).read_bytes() for name, _ in PAGES.values())).hexdigest()[:12]


def same_site(request: web.Request) -> bool:
    """Stops other websites open on the same network from talking to the table."""
    origin = request.headers.get("Origin")
    return origin is None or urlsplit(origin).netloc == request.host


def on_this_computer(request: web.Request) -> bool:
    """Whether the page was opened at localhost on this computer.

    The address has to be checked too. Otherwise another website could point its own name at this computer.
    """
    address = urlsplit(f"//{request.host}").hostname
    return address in ("localhost", "127.0.0.1") and ipaddress.ip_address(request.remote).is_loopback


class TableServer:
    def __init__(
        self,
        port: int = 3000,
        url: str | None = None,
        games_dir: Path = ROOT / "games",
        data_dir: Path = ROOT / "data",
        check_seconds: float = 40,
        message_limit: float = 60,
        claude: str | None = None,
    ) -> None:
        self.port = port
        self.url = url
        self.data_dir = data_dir
        self.message_limit = message_limit
        self.room = Room(games_dir, data_dir, check_seconds)
        self.room.on_change = self.refresh
        self.room.on_unseat = self.unseat
        self.chats = Chats(self.room, data_dir, claude)
        self.chats.on_change = self.refresh_chat
        self.devices: set[Device] = set()
        self.page_errors = Limit(10)
        self.token = secrets.token_hex(24)
        self.host_file = data_dir / "host.json"
        self.runners: list[web.AppRunner] = []

    async def start(self) -> None:
        self.room.restore()

        site = web.Application()
        for path in PAGES:
            site.router.add_get(path, self.page)
        site.router.add_get("/ws", self.connect)
        site.router.add_post("/page-error", self.page_error)
        self.port = await self._listen(site, "0.0.0.0", self.port)

        host = web.Application(client_max_size=5_000_000)
        host.router.add_post("/{tool}", self.host_tool)
        self.host_port = await self._listen(host, "127.0.0.1", 0)
        self.host_file.unlink(missing_ok=True)
        self.host_file.touch(mode=0o600)
        self.host_file.write_text(json.dumps({"port": self.host_port, "token": self.token}))

        found = addresses()
        self.join_url = self.url or f"http://{found[0] if found else 'localhost'}:{self.port}"
        self.other_urls = [f"http://{a}:{self.port}" for a in found[1:]]
        svg = io.BytesIO()
        segno.make(self.join_url, error="m", micro=False).save(svg, kind="svg", border=2, xmldecl=False, omitsize=True, light="#fff")
        self.qr = svg.getvalue().decode()

    async def _listen(self, app: web.Application, address: str, port: int) -> int:
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
        await runner.setup()
        self.runners.append(runner)
        await web.TCPSite(runner, address, port).start()
        return runner.addresses[0][1]

    async def stop(self) -> None:
        await self.chats.close()
        for device in list(self.devices):
            await device.socket.close()
        for runner in self.runners:
            await runner.cleanup()
        if hasattr(self, "host_port"):
            self.room.save()
            self.host_file.unlink(missing_ok=True)

    # ---- pages ----

    async def page(self, request: web.Request) -> web.Response:
        name, kind = PAGES[request.path]
        text = (PUBLIC / name).read_text("utf-8").replace("PAGE_VERSION", page_version())
        return web.Response(text=text, content_type=kind, charset="utf-8", headers=HEADERS)

    async def page_error(self, request: web.Request) -> web.Response:
        """A browser page hit a JavaScript error. Show it here, where it can be seen."""
        if same_site(request) and self.page_errors.allows() and (request.content_length or 0) < 4000:
            text = " ".join((await request.text()).split())
            self.room.report(f"Error in a browser page: {text[:500]}")
        return web.Response(status=204)

    # ---- phones and the big screen ----

    async def connect(self, request: web.Request) -> web.WebSocketResponse:
        if not same_site(request):
            raise web.HTTPForbidden(text="Not allowed")
        socket = web.WebSocketResponse(heartbeat=10, max_msg_size=4096)
        await socket.prepare(request)
        device = Device(socket, self.message_limit, on_this_computer(request))
        await device.send({"t": "version", "version": page_version()})  # an outdated page reloads itself
        self.devices.add(device)
        updates = asyncio.create_task(self._keep_updated(device))
        try:
            async for message in socket:
                if message.type == WSMsgType.TEXT:
                    await self._receive(device, message.data)
        finally:
            updates.cancel()
            self.devices.discard(device)
            if device.kind == "player":
                self.room.connection(device.name, -1)
        return socket

    def refresh(self) -> None:
        for device in self.devices:
            device.changed.set()

    def refresh_chat(self, name: str | None) -> None:
        for device in self.devices:
            if device.name == name:
                device.changed.set()

    def may_chat(self, device: Device) -> bool:
        """Anyone on the network can open the big screen, so only this computer's gets the host's chat."""
        return self.chats.claude is not None and (device.kind == "player" or (device.kind == "table" and device.is_host))

    async def _keep_updated(self, device: Device) -> None:
        """Send the latest picture after every change. Changes made close together become one update."""
        while True:
            await device.changed.wait()
            device.changed.clear()
            try:
                if device.kind == "table":
                    await device.send({**self.room.snapshot(None, device.language), "join": {"url": self.join_url, "qr": self.qr}})
                elif device.kind == "player":
                    await device.send(self.room.snapshot(device.name, device.language))
                if self.may_chat(device) and (chat := self.chats.snapshot(device.name, self.room.translator(device.language))) != device.chat:
                    device.chat = chat
                    await device.send(chat)
            except Exception as error:
                self.room.report(f"Couldn’t update {device.name or 'the big screen'}: {error}", error)

    async def _receive(self, device: Device, text: str) -> None:
        # Always answer: the phone keeps its buttons off until it hears back.
        if not device.limit.allows():
            await self._refuse(device, "That was a lot of taps. Wait a few seconds and try again.")
            return
        try:
            message = json.loads(text)
            private = message["t"] == "ask"  # the terminal may be on the big screen
            log.debug("%s sent %s", device.name or device.kind or "New device", "a question for Claude" if private else text)
            handler = getattr(self, f"on_{message['t']}", None)
            if handler:
                await handler(device, message)
        except TableError as error:
            await self._refuse(device, str(error))
        except Exception:
            log.exception("Couldn’t handle a message from %s", device.name or "a new device")
            await self._refuse(device, "Something went wrong. Try again.")

    async def _refuse(self, device: Device, text: str) -> None:
        await device.send({"t": "error", "text": self.room.translator(device.language)(text)})

    def _sit(self, device: Device, seat: Seat) -> None:
        if device.kind == "player":
            self.room.connection(device.name, -1)
        device.kind, device.name, device.chat = "player", seat.name, None
        self.room.connection(seat.name, 1)

    def unseat(self, name: str) -> None:
        self.chats.forget(name)
        for device in self.devices:
            if device.kind == "player" and device.name == name:
                self.room.connection(name, -1)
                device.kind = device.name = None
                asyncio.get_running_loop().create_task(device.send({"t": "unseated"}))

    # Each message a device can send is handled by the on_... method of the same name.

    async def on_language(self, device: Device, message: dict) -> None:
        """Someone chose a language on this device. Send everything again in it."""
        device.language = closest(message.get("language"))
        await device.send({"t": "words", "language": device.language, "languages": languages(), "words": page_words(device.language)})
        device.chat = None
        device.changed.set()

    async def on_hello(self, device: Device, message: dict) -> None:
        await self.on_language(device, message)
        if message.get("role") == "table":
            device.kind = "table"
            device.changed.set()
        elif seat := self.room.seat_for_key(message.get("key")):
            self._sit(device, seat)
        else:
            await device.send({"t": "unseated"})

    async def on_join(self, device: Device, message: dict) -> None:
        if device.kind is None:
            seat = self.room.join(message.get("name"))
            await device.send({"t": "seat", "key": seat.key})
            self._sit(device, seat)

    async def on_start(self, device: Device, message: dict) -> None:
        if device.kind == "player":
            self.room.start()

    async def on_move(self, device: Device, message: dict) -> None:
        if device.kind == "player":
            self.room.move(device.name, str(message.get("id")))

    async def on_undo(self, device: Device, message: dict) -> None:
        if device.kind == "player":
            self.room.undo_alone(device.name)

    async def on_end(self, device: Device, message: dict) -> None:
        if device.kind == "player":
            self.room.end(device.name)

    async def on_pick(self, device: Device, message: dict) -> None:
        if device.kind == "player":
            await self.room.pick(str(message.get("id")))

    async def on_leave(self, device: Device, message: dict) -> None:
        if device.kind == "player":
            self.room.remove(device.name)

    async def on_ask(self, device: Device, message: dict) -> None:
        if self.may_chat(device):
            self.chats.ask(device.name, str(message.get("text") or ""), device.language)

    async def on_stop(self, device: Device, message: dict) -> None:
        if self.may_chat(device):
            self.chats.stop(device.name)

    # ---- Claude's controls ----

    async def host_tool(self, request: web.Request) -> web.Response:
        given = request.headers.get("X-Host-Token", "")
        if "Origin" in request.headers or not hmac.compare_digest(given.encode(), self.token.encode()):
            return web.json_response({"error": "Not allowed"}, status=403)
        tool = TOOLS.get(request.match_info["tool"])
        if tool is None:
            return web.json_response({"error": "No such tool"}, status=404)
        log.debug("Claude used %s", tool.name)
        try:
            answer = await tool.call(self.room, json.loads(await request.text() or "{}"))
        except ValidationError as error:
            problems = [f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in error.errors()]
            return web.json_response({"error": "; ".join(problems)}, status=400)
        except TableError as error:
            return web.json_response({"error": str(error)}, status=400)
        except Exception as error:
            log.exception("The %s tool failed", tool.name)
            return web.json_response({"error": f"{type(error).__name__}: {error}"}, status=500)
        if tool.name == "get_state":
            in_use = sorted({d.language for d in self.devices if d.kind})
            packs = [ENGLISH, *self.room.language_packs(self.room.game_id)]
            about = {"in_use": in_use, "in_use_without_a_pack_for_this_game": [code for code in in_use if code not in packs]}
            answer = {"join_url": self.join_url, "big_screen": f"http://localhost:{self.port}/table", "languages": about, **answer}
        return web.json_response(answer)
