import asyncio
import functools
import json
import math
import os
import shutil
import stat
import sys
from pathlib import Path

import aiohttp
import pytest
from mcp import Client, StdioServerParameters

from table.address import addresses, rank
from table.engine import TableError
from table.server import TableServer

ROOT = Path(__file__).parent.parent


def with_table(**settings):
    """Run an async test against a real server with its own games and saved data."""

    def decorate(test):
        @functools.wraps(test)
        def run(tmp_path):
            async def main():
                shutil.copytree(ROOT / "games", tmp_path / "games", ignore=shutil.ignore_patterns("__pycache__"))
                async with aiohttp.ClientSession() as http:
                    table = Table(tmp_path, http, settings)
                    await table.open()
                    table.room.install("uno")  # most tests start from Uno
                    try:
                        await test(table)
                    finally:
                        await table.server.stop()

            asyncio.run(asyncio.wait_for(main(), 60))

        del run.__wrapped__  # so pytest sees the tmp_path argument
        return run

    return decorate


class Table:
    def __init__(self, folder: Path, http: aiohttp.ClientSession, settings: dict):
        self.folder, self.http, self.settings = folder, http, settings
        self.games = folder / "games"

    async def open(self):
        self.server = TableServer(port=0, games_dir=self.games, data_dir=self.folder / "data", **self.settings)
        await self.server.start()
        self.room = self.server.room

    async def device(self, hello: dict) -> "Device":
        device = Device(await self.http.ws_connect(f"http://localhost:{self.server.port}/ws"))
        await device.send(hello)
        return device

    async def player(self, name: str) -> "Device":
        device = await self.device({"t": "join", "name": name})
        await until(lambda: device.view, f"{name} to join")
        return device

    async def host(self, tool: str, headers: dict | None = None, **arguments) -> dict:
        headers = {"X-Host-Token": self.server.token} if headers is None else headers
        async with self.http.post(f"http://127.0.0.1:{self.server.host_port}/{tool}", json=arguments, headers=headers) as response:
            return {"http": response.status, **await response.json()}

    def hand(self, player: str) -> list[str]:
        return [p.id for p in self.room.state.zones[f"hand:{player}"].pieces]


class Device:
    def __init__(self, socket: aiohttp.ClientWebSocketResponse):
        self.socket, self.inbox, self.view, self.key = socket, [], None, None
        self.listener = asyncio.create_task(self.listen())

    async def listen(self):
        async for message in self.socket:
            data = json.loads(message.data)
            self.inbox.append(data)
            if data["t"] == "view":
                self.view = data
            elif data["t"] == "seat":
                self.key = data["key"]

    async def send(self, message: dict):
        await self.socket.send_str(json.dumps(message))

    def got(self, kind: str) -> list[dict]:
        return [m for m in self.inbox if m["t"] == kind]

    def hand(self) -> list[str]:
        return [p["id"] for p in self.view["view"]["zones"][f"hand:{self.view['me']}"]["pieces"]]


async def until(ready, what: str):
    for _ in range(500):
        if value := ready():
            return value
        await asyncio.sleep(0.01)
    raise AssertionError(f"Timed out waiting for {what}")


@with_table(message_limit=math.inf)
async def test_a_whole_game_with_nobody_sent_a_card_they_shouldnt_see(table):
    players = {name: await table.player(name) for name in ("Ann", "Ben", "Cy")}
    screen = await table.device({"t": "hello", "role": "table"})
    await until(lambda: screen.view, "the big screen")
    assert screen.view["join"]["url"].startswith("http://")
    assert screen.view["join"]["qr"].startswith("<svg")
    await players["Ben"].send({"t": "start"})
    await until(lambda: table.room.state, "the start")
    everyone = {None: screen, **players}
    for _ in range(2000):
        if table.room.phase == "over":
            break
        state = table.room.state

        def up_to_date():
            sizes = {p: len(table.hand(p)) for p in players}
            return all(d.view["view"] and {p["name"]: p["cards"] for p in d.view["players"]} == sizes for d in everyone.values())

        await until(up_to_date, "every device to update")
        for name, device in everyone.items():
            sent = json.dumps(device.view)
            for zone in state.zones.values():
                if not zone.visible_to(name):
                    assert not [p.id for p in zone.pieces if f'"{p.id}"' in sent], f"{name or 'the big screen'} was sent a hidden card"
        turn = state.vars["turn"]
        moves = table.room.snapshot(turn)["view"]["moves"]
        await players[turn].send({"t": "move", "id": next((m for m in moves if m.get("piece")), moves[0])["id"]})
        await until(lambda: table.room.state is not state, "the move")
    assert table.room.phase == "over"
    assert table.room.problems == []


@with_table()
async def test_players_cant_act_for_others_out_of_turn_or_without_a_seat(table):
    ann, ben = await table.player("Ann"), await table.player("Ben")
    stranger = await table.device({"t": "hello", "role": "player", "key": "nope"})
    await until(lambda: stranger.got("unseated"), "the stranger to be turned away")
    await stranger.send({"t": "start"})
    await asyncio.sleep(0.05)
    assert table.room.state is None
    await ann.send({"t": "start"})
    before = await until(lambda: table.room.state, "the start")
    await stranger.send({"t": "move", "id": "draw"})
    await ben.send({"t": "move", "id": "draw"})
    error = await until(lambda: ben.got("error"), "an error")
    assert "isn’t allowed" in error[0]["text"]
    assert table.room.state is before
    for name in ("ann", "", "__proto__", "<b>x</b>", "x" * 40, None, ["Ann"]):
        device = await table.device({"t": "join", "name": name})
        await until(lambda: device.got("error"), f"{name!r} to be refused")
    for junk in ("[]", "not json", '{"t": 5}', '{"t": "nothing"}'):
        await stranger.socket.send_str(junk)
    await stranger.send({"t": "hello", "role": "table"})
    await until(lambda: stranger.view, "the server to survive junk")
    assert [s.name for s in table.room.seats] == ["Ann", "Ben"]


@with_table(message_limit=5)
async def test_too_many_messages_are_refused_with_an_answer(table):
    ann = await table.player("Ann")
    for _ in range(6):
        await ann.send({"t": "move", "id": "draw"})
    await until(lambda: len(ann.got("error")) == 6, "an answer to every message")
    assert "lot of taps" in ann.inbox[-1]["text"]


@with_table()
async def test_a_dropped_phone_keeps_its_hand_even_if_the_server_restarts(table):
    ann, _ = await table.player("Ann"), await table.player("Ben")
    await ann.send({"t": "start"})
    await until(lambda: ann.view["view"], "the start")
    hand = ann.hand()
    await ann.socket.close()
    await until(lambda: not table.room.seat("Ann").online, "Ann to drop")
    back = await table.device({"t": "hello", "role": "player", "key": ann.key})
    await until(lambda: back.view, "Ann to return")
    assert back.hand() == hand
    await table.host("edit_board", changes=[{"op": "move", "from": "deck", "to": "hand:Ann"}])
    before = table.room.state
    await table.server.stop()
    await table.open()
    assert table.room.state == before
    back = await table.device({"t": "hello", "role": "player", "key": ann.key})
    await until(lambda: back.view, "Ann to return after the restart")
    assert back.hand()[:7] == hand
    assert (await table.host("undo"))["undone"] == 1


@with_table()
async def test_a_damaged_save_starts_fresh(table):
    await table.server.stop()
    (table.folder / "data" / "saved_game.json").write_text('{"game_id": "uno", "seats": 5}')
    await table.open()
    assert (table.room.game_id, table.room.seats, table.room.phase) == (table.room.menu()[0]["id"], [], "lobby")
    assert "Couldn’t bring back" in table.room.problems[0]


@with_table()
async def test_a_freed_seat_keeps_its_hand_for_whoever_joins_under_that_name(table):
    ann, _ = await table.player("Ann"), await table.player("Ben")
    await table.host("start_game")
    await until(lambda: ann.view["view"], "the start")
    await table.host("remove_player", player="Ann")
    await until(lambda: ann.got("unseated"), "Ann to be unseated")
    again = await table.player("ann")
    assert again.hand() == table.hand("Ann")
    assert table.room.seat("Ann").online == 1


@with_table()
async def test_claudes_controls_are_closed_to_everyone_else(table):
    token = {"X-Host-Token": table.server.token}
    assert (await table.host("get_state", headers={}))["http"] == 403
    assert (await table.host("get_state", headers={**token, "Origin": "http://localhost:3000"}))["http"] == 403
    assert (await table.host("get_state"))["http"] == 200
    for name in ("host.json", "saved_game.json"):
        table.room.save()
        assert not stat.S_IMODE((table.folder / "data" / name).stat().st_mode) & 0o077
    for address in addresses()[:1]:
        with pytest.raises(OSError):
            await asyncio.open_connection(address, table.server.host_port)
    site = f"http://localhost:{table.server.port}"
    with pytest.raises(aiohttp.WSServerHandshakeError):
        await table.http.ws_connect(f"{site}/ws", origin="https://example.com")
    for path in ("/../requirements.txt", "/data/saved_game.json", "/host.json", "/get_state"):
        async with table.http.get(site + path) as response:
            assert response.status == 404


@with_table()
async def test_claude_can_change_the_live_game_all_or_nothing_and_undo_it(table):
    ann, _ = await table.player("Ann"), await table.player("Ben")
    await table.host("start_game", players=["Ann", "Ben"])
    seen = await table.host("get_state")
    assert seen["zones"]["hand:Ann"]["hidden"] and "pieces" not in seen["zones"]["hand:Ann"] and "secret" not in seen
    assert len((await table.host("get_state", reveal=["hand:Ann"]))["zones"]["hand:Ann"]["pieces"]) == 7
    await table.host("edit_board", changes=[{"op": "move", "from": "deck", "to": "hand:Ann", "count": 2}, {"op": "set_vars", "set": {"turn": "Ben"}}])
    await until(lambda: ann.view["view"] and len(ann.hand()) == 9, "Ann to get two cards")
    assert ann.view["view"]["waitingFor"] == ["Ben"]
    for bad in ({"op": "remove_zone", "zone": "discard"}, {"op": "move", "from": "deck", "to": "nowhere"}, {"op": "set_vars", "set": {"turn": 5, "color": "mauve"}}):
        answer = await table.host("edit_board", changes=[{"op": "move", "from": "deck", "to": "hand:Ann"}, bad])
        assert "nothing was changed" in answer["error"]
        assert len(table.hand("Ann")) == 9
    assert "Input tag 'explode'" in (await table.host("edit_board", changes=[{"op": "explode"}]))["error"]
    await table.host("undo")
    await until(lambda: len(ann.hand()) == 7, "the undo")
    await table.host("say", text="Just for Ben", to="Ben")
    await table.host("say", text="For everyone")
    await until(lambda: (ann.view["notice"] or {}).get("text") == "For everyone", "the message")
    assert "Just for Ben" not in json.dumps(ann.inbox)


@with_table()
async def test_claude_can_run_a_game_with_no_rules(table):
    ann = await table.player("Ann")
    assert (await table.host("load_game", id="freeform"))["loaded"]
    await table.host("start_game")
    tent = {"text": "Tent", "data": {"weight": 3}}
    await table.host("edit_board", changes=[
        {"op": "set_zone", "zone": "camp", "set": {"label": "Camp", "drop": True, "take": True, "at": [300, 200, 400, 200]}},
        {"op": "add_pieces", "zone": "hand:Ann", "pieces": [tent, {"text": "Rope"}]},
        {"op": "set_piece", "id": "new-2", "set": {"fill": "#8a4b20"}},
    ])  # fmt: skip
    await until(lambda: ann.view["view"] and ann.hand() == ["new-1", "new-2"], "the pieces")
    assert "weight" not in json.dumps(ann.view)
    await ann.send({"t": "move", "id": "drop:new-1:camp"})
    await until(lambda: ann.hand() == ["new-2"], "the move")
    await table.host("draw", id="map", svg="<svg xmlns='http://www.w3.org/2000/svg'/>", x=0, y=0, w=100, h=100)
    await until(lambda: "map" in ann.view["view"]["art"], "the drawing")
    await table.host("erase", id="map")
    await table.host("edit_board", changes=[{"op": "add_pieces", "zone": "camp", "pieces": [{"text": "Map"}]}, {"op": "remove_pieces", "ids": ["new-1"]}, {"op": "shuffle", "zone": "camp"}])
    await until(lambda: [p["text"] for p in ann.view["view"]["zones"]["camp"]["pieces"]] == ["Map"], "the last changes")


@with_table()
async def test_rules_can_be_changed_mid_game(table):
    await table.player("Ann"), await table.player("Ben")
    await table.host("start_game", players=["Ann", "Ben"])
    hand = table.hand("Ann")
    file = table.games / "uno.py"
    source = file.read_text()
    file.write_text(source.replace('"Draw a card"', '"Draw a card (new rules)"'))
    assert (await table.host("load_game", id="uno", keep_state=True))["loaded"]
    assert table.hand("Ann") == hand
    assert "new rules" in json.dumps(table.room.snapshot("Ann")["view"]["moves"])
    file.write_text(source.replace('state.vars["turn"] != player', 'state.vars["whose_turn"] != player').replace('"turn": state.players[0]', '"turn": state.players[0], "whose_turn": state.players[0]').replace('state.vars["turn"] = player_after(state, state.vars["turn"], steps)', 'state.vars["whose_turn"] = state.vars["turn"] = player_after(state, state.vars["turn"], steps)'))
    answer = await table.host("load_game", id="uno", keep_state=True)
    assert "don’t work with the game in progress: KeyError: 'whose_turn' (uno.py, line" in answer["error"]
    assert table.hand("Ann") == hand


@with_table(check_seconds=5)
async def test_broken_games_never_reach_the_table(table):
    await table.player("Ann"), await table.player("Ben")
    await table.host("start_game")
    parts = "NAME = 'Loop'\nMIN_PLAYERS = MAX_PLAYERS = 1\nRULES = ['x']\ndef moves(s, p): return []\ndef apply(s, p, m): pass\ndef winners(s): return None\n"
    (table.games / "loop.py").write_text(parts + "def setup(s):\n    while True: pass\n")
    (table.games / "typo.py").write_text("def setup(:\n")
    (table.games / "stops.py").write_text(parts + "import os\nos._exit(3)\n")
    loop, typo, stops = await asyncio.gather(*(table.host("load_game", id=i) for i in ("loop", "typo", "stops")))
    assert not (loop["loaded"] or typo["loaded"] or stops["loaded"])
    assert "endless loop" in loop["report"]["problems"][0]["problem"]
    assert "typo.py, line 1" in typo["report"]["problems"][0]["problem"]
    assert "ids use" in (await table.host("load_game", id="../table/server"))["error"]
    assert (table.room.game_id, table.room.phase) == ("uno", "playing")


@with_table()
async def test_a_rules_crash_is_cancelled_and_explained(table):
    ann, _ = await table.player("Ann"), await table.player("Ben")
    await table.host("start_game", players=["Ann", "Ben"])
    before = table.room.state

    def broken(state, player, move):
        raise KeyError("oops")

    table.room.game.apply = broken
    await ann.send({"t": "move", "id": "draw"})
    error = await until(lambda: ann.got("error"), "an error")
    assert "Ask Claude" in error[0]["text"]
    assert table.room.state is before
    assert "Uno broke when Ann played draw: KeyError: 'oops'" in (await table.host("get_state"))["problems"]


@with_table()
async def test_pages_are_told_when_they_are_out_of_date(table):
    async with table.http.get(f"http://localhost:{table.server.port}/") as response:
        page = await response.text()
    ann = await table.device({"t": "hello", "role": "player", "key": None})
    version = (await until(lambda: ann.got("version"), "the version"))[0]["version"]
    assert ann.inbox[0]["t"] == "version" and f'data-version="{version}"' in page


@with_table()
async def test_browser_errors_reach_the_terminal(table):
    site = f"http://localhost:{table.server.port}/page-error"
    await table.http.post(site, data="/: x is not defined\n (phone.js, line 3)")
    await table.http.post(site, data="spoofed", headers={"Origin": "https://example.com"})
    for _ in range(20):
        await table.http.post(site, data="again")
    assert table.room.problems[0] == "Error in a browser page: /: x is not defined (phone.js, line 3)"
    assert "spoofed" not in str(table.room.problems)


@with_table()
async def test_claude_codes_bridge(table):
    settings = json.loads((ROOT / ".mcp.json").read_text())["mcpServers"]["table"]
    assert settings["args"] == ["-m", "table.bridge"]
    bridge = StdioServerParameters(command=sys.executable, args=settings["args"], cwd=ROOT, env={**os.environ, "TABLE_DATA": str(table.folder / "data")})
    async with Client(bridge) as claude:
        tools = (await claude.list_tools()).tools
        assert len(tools) == 13 and all(t.description for t in tools)
        seen = await claude.call_tool("get_state", {})
        assert '"phase": "lobby"' in seen.content[0].text
        wrong = await claude.call_tool("load_game", {"id": "poker"})
        assert wrong.is_error and "no games/poker.py" in wrong.content[0].text
        await table.server.stop()
        off = await claude.call_tool("get_state", {})
        assert off.is_error and "python -m table" in off.content[0].text
    await table.open()


@with_table()
async def test_one_phone_can_choose_and_play_a_solo_game(table):
    ann = await table.player("Ann")
    menu = {g["id"]: (g["name"], g["min"], g["max"]) for g in ann.view["menu"]}
    assert menu["peg_solitaire"] == ("Peg Solitaire", 1, 1) and menu["uno"] == ("Uno", 2, 10)
    assert "freeform" not in menu  # needs Claude
    await ann.send({"t": "start"})
    assert "Uno needs 2 to 10 players, and 1 is ready" in (await until(lambda: ann.got("error"), "an error"))[0]["text"]
    await ann.send({"t": "pick", "id": "peg_solitaire"})
    await until(lambda: ann.view["game"]["id"] == "peg_solitaire", "the new game")
    await ann.send({"t": "start"})
    await until(lambda: ann.view["phase"] == "playing", "the start")
    assert ann.view["menu"] == [] and not ann.view["canUndo"]
    before = table.room.state
    await ann.send({"t": "move", "id": ann.view["view"]["moves"][0]["id"]})
    await until(lambda: ann.view["canUndo"], "the move")
    await ann.send({"t": "undo"})
    await until(lambda: table.room.state is before, "the undo")
    await ann.send({"t": "pick", "id": "uno"})
    assert "Finish this game first" in (await until(lambda: ann.got("error")[1:], "a refusal"))[0]["text"]


@with_table()
async def test_the_join_screen_returns_once_everyone_leaves_a_finished_game(table):
    ann, ben = await table.player("Ann"), await table.player("Ben")
    screen = await table.device({"t": "hello", "role": "table"})
    await table.host("load_game", id="connect_four")
    await table.host("start_game", players=["Ann", "Ben"])
    for player, column in [("Ann", 0), ("Ben", 1)] * 3 + [("Ann", 0)]:
        await table.host("play_for", player=player, move=f"drop:{column}")
    await until(lambda: screen.view["phase"] == "over", "the end")

    await ann.send({"t": "leave"})
    await until(lambda: len(screen.view["players"]) == 1, "Ann to leave")
    assert screen.view["view"]["result"] == "Ann wins"  # Ben can still see it
    await ben.socket.close()
    await until(lambda: not screen.view["players"][0]["online"], "Ben’s phone to sleep")
    assert screen.view["phase"] == "over"  # asleep isn't gone

    ben = await table.device({"t": "hello", "role": "player", "key": ben.key})
    await until(lambda: ben.view, "Ben to return")
    finished = table.room.state
    await ben.send({"t": "leave"})
    await until(lambda: screen.view["phase"] == "lobby", "the join screen")
    assert (screen.view["view"], screen.view["players"], screen.view["game"]["name"]) == (None, [], "Connect Four")

    # A finished game saved with nobody seated, as older versions left behind, is cleared on restart.
    table.room.state = finished
    await table.server.stop()
    await table.open()
    assert (table.room.phase, table.room.game_id) == ("lobby", "connect_four")


@with_table()
async def test_undo_from_a_phone_is_only_for_solo_games(table):
    ann, _ = await table.player("Ann"), await table.player("Ben")
    await table.host("start_game", players=["Ann", "Ben"])
    await ann.send({"t": "move", "id": "draw"})
    await until(lambda: table.room.history, "the move")
    after = table.room.state
    await ann.send({"t": "undo"})
    await until(lambda: ann.got("error"), "a refusal")
    assert table.room.state is after and not ann.view["canUndo"]
    await table.host("load_game", id="peg_solitaire")
    await table.host("start_game", players=["Ann"])
    ben = await table.player("Cy")
    table.room.move("Ann", table.room.snapshot("Ann")["view"]["moves"][0]["id"])
    await ben.send({"t": "undo"})
    await until(lambda: ben.got("error"), "a refusal for someone watching")
    assert len(table.room.history) == 1


@with_table()
async def test_a_player_can_end_the_game_for_everyone(table):
    ann, ben, cy = await table.player("Ann"), await table.player("Ben"), await table.player("Cy")
    screen = await table.device({"t": "hello", "role": "table"})
    await ann.send({"t": "end"})
    await until(lambda: ann.got("error"), "a refusal with no game to end")
    await table.host("start_game", players=["Ann", "Ben"])
    await until(lambda: cy.view["phase"] == "playing", "the start")
    assert (ann.view["canEnd"], cy.view["canEnd"]) == (True, False)
    await cy.send({"t": "end"})
    await until(lambda: cy.got("error"), "a refusal for someone watching")
    await table.host("remove_player", player="Ben")  # leaves a hand waiting for whoever joins as Ben

    await ann.send({"t": "end"})
    await until(lambda: screen.view and screen.view["phase"] == "lobby", "the join screen")
    assert (screen.view["view"], screen.view["game"]["name"]) == (None, "Uno")
    assert [p["name"] for p in screen.view["players"]] == ["Ann", "Cy"]
    await until(lambda: ann.view["menu"] and not ann.view["canEnd"], "the game list")


@with_table()
async def test_someone_watching_can_end_a_game_everybody_walked_away_from(table):
    ann, cy = await table.player("Ann"), await table.player("Cy")
    await table.host("load_game", id="peg_solitaire")
    await table.host("start_game", players=["Ann"])
    await ann.socket.close()
    await until(lambda: cy.view["canEnd"], "Ann’s phone to go")
    await cy.send({"t": "end"})
    await until(lambda: cy.view["phase"] == "lobby", "the join screen")
    assert [s.name for s in table.room.seats] == ["Ann", "Cy"]  # Ann can still come back


@with_table()
async def test_a_game_that_passed_isnt_checked_again_until_it_changes(table):
    assert (await table.host("check_game", id="connect_four"))["ok"]
    (fingerprint,) = table.room.passed
    table.room.passed[fingerprint]["note"] = "remembered"
    table.room.save()
    await table.server.stop()
    await table.open()
    assert (await table.host("check_game", id="connect_four"))["note"] == "remembered"  # even after a restart
    file = table.games / "connect_four.py"
    file.write_text(file.read_text() + "\n# changed\n")
    assert (await table.host("check_game", id="connect_four"))["note"] is None
    file.write_text(file.read_text() + "\ndef winners(state):\n    raise KeyError('oops')\n")
    for _ in range(2):  # a failure is never remembered
        assert not (await table.host("check_game", id="connect_four"))["ok"]
    assert len(table.room.passed) == 2


@with_table()
async def test_games_can_be_added_and_removed_as_single_files(table):
    ann = await table.player("Ann")
    mine = (table.games / "peg_solitaire.py").read_text().replace('NAME = "Peg Solitaire"', 'NAME = "My Pegs"')
    for file in table.games.glob("*.py"):
        file.unlink()
    (table.games / "my_pegs.py").write_text(mine)
    assert [g["name"] for g in table.room.menu()] == ["My Pegs"]  # no restart needed
    await ann.send({"t": "pick", "id": "my_pegs"})
    await until(lambda: ann.view["game"]["name"] == "My Pegs", "the added game")

    # The framework needs no particular game: it starts with whatever is there.
    await table.server.stop()
    (table.folder / "data" / "saved_game.json").unlink()
    await table.open()
    assert table.room.game_id == "my_pegs"
    await table.server.stop()
    (table.games / "my_pegs.py").unlink()
    (table.folder / "data" / "saved_game.json").unlink()
    with pytest.raises(TableError, match="no games that work"):
        await table.open()


@with_table()
async def test_broken_games_stay_off_the_menu_or_are_refused(table):
    ann = await table.player("Ann")
    before = len(table.room.menu())
    (table.games / "half.py").write_text("NAME = 'Half'\ndef setup(:\n")
    (table.games / "bad.py").write_text("NAME = 'Bad'\nMIN_PLAYERS = MAX_PLAYERS = 1\n")
    (table.games / "odd.py").write_text("import os\nNAME = os.sep\nMIN_PLAYERS = MAX_PLAYERS = 1\n")
    names = [g["name"] for g in table.room.menu()]
    assert "Bad" in names and "Half" not in names and len(names) == before + 1
    await ann.send({"t": "pick", "id": "bad"})
    assert "has a problem" in (await until(lambda: ann.got("error"), "a refusal"))[0]["text"]
    assert table.room.game_id == "uno"


def test_the_join_address_prefers_wifi_over_virtual_adapters():
    found = [("docker0", "172.17.0.1"), ("utun3", "10.8.0.2"), ("en0", "192.168.1.20"), ("lo0", "127.0.0.1"), ("en5", "169.254.3.4")]
    assert rank(found)[0] == "192.168.1.20"
    assert "127.0.0.1" not in rank(found)
