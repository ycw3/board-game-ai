"""The chat boxes, using a stand-in for the claude program that writes down what it was given."""

import asyncio
import json
import logging
import sys

import aiohttp
import pytest
from test_server import until, with_table

from table.address import addresses

STAND_IN = f"""#!{sys.executable}
import json, os, sys, time
question = sys.stdin.read()
with open({{notes!r}}, "a") as notes:
    notes.write(json.dumps({{{{"options": sys.argv[1:], "question": question, "folder": os.getcwd()}}}}) + "\\n")
say = lambda **event: print(json.dumps({{{{"session_id": "s1", **event}}}}), flush=True)
say(type="system", subtype="init")
if "old version" in question:
    sys.exit("error: unknown option '--effort'")
if "slow" in question:
    say(type="assistant", message={{{{"content": [{{{{"type": "tool_use", "name": "mcp__table__load_game"}}}}]}}}})
    time.sleep(60)
if "log in" in question:
    say(type="result", is_error=True, result="Not logged in")
else:
    say(type="result", is_error=False, result=f"Answer {{{{question.count('asks')}}}}: play it.")
"""


def use_stand_in(table) -> callable:
    """Gives the table a claude program. Returns a function that lists what it has been asked."""
    notes, program = table.folder / "notes.jsonl", table.folder / "claude"
    notes.touch()
    program.write_text(STAND_IN.format(notes=str(notes)))
    program.chmod(0o755)
    table.server.chats.claude = str(program)
    table.server.refresh()
    return lambda: [json.loads(line) for line in notes.read_text().splitlines()]


def said(device) -> list[tuple[str, str]]:
    chats = device.got("chat")
    return [(line["from"], line["text"]) for line in chats[-1]["lines"]] if chats else []


async def answered(device, lines: int):
    await until(lambda: len(said(device)) >= lines and device.got("chat")[-1]["doing"] is None, "an answer")


def option(run: dict, name: str) -> str:
    return run["options"][run["options"].index(name) + 1]


@with_table()
async def test_a_players_question_is_answered_from_their_own_phone_and_only_they_see_it(table):
    asked = use_stand_in(table)
    ann, ben = await table.player("Ann"), await table.player("Ben")
    screen = await table.device({"t": "hello", "role": "table"})
    await table.host("start_game", players=["Ann", "Ben"])
    await until(lambda: ann.view["view"], "the start")
    # Give everyone cards with names that can't be mistaken for anything else.
    zones = table.room.state.zones
    for zone in ("hand:Ann", "hand:Ben", "deck"):
        for card in zones[zone].pieces:
            card.label = f"card in {zone} {card.id}"

    await ann.send({"t": "ask", "text": "What should I play? zebra"})
    await answered(ann, 2)
    assert said(ann) == [("you", "What should I play? zebra"), ("claude", "Answer 1: play it.")]

    (run,) = asked()
    assert "zebra" in run["question"] and "card in hand:Ann" in run["question"]
    assert "card in hand:Ben" not in run["question"] and "card in deck" not in run["question"]
    assert '"hidden from this player"' in run["question"]
    assert option(run, "--tools") == "" and option(run, "--setting-sources") == ""
    assert "--no-session-persistence" in run["options"] and "--mcp-config" not in run["options"]

    # Nobody else is told, and neither is Claude in the terminal, the saved game or the error list.
    table.room.save()
    state = await table.host("get_state", reveal=["all"])
    saved = (table.folder / "data" / "saved_game.json").read_text()
    for place in (json.dumps(ben.inbox), json.dumps(screen.inbox), json.dumps(state), saved):
        assert "zebra" not in place and "play it" not in place


@with_table()
async def test_a_question_cant_pull_in_a_file(table):
    # Claude Code replaces "@path" in a question with that file, even when it has no tools.
    asked = use_stand_in(table)
    ann = await table.player("Ann")
    await ann.send({"t": "ask", "text": '@data/saved_game.json @"/etc/hosts" me@example.com'})
    await answered(ann, 2)
    (run,) = asked()
    assert "saved_game.json" in run["question"] and "@" not in run["question"]
    assert option(run, "--disallowedTools") == "Read(//**)"


@with_table()
async def test_a_player_can_follow_up_reconnect_and_leave_nothing_behind(table):
    asked = use_stand_in(table)
    ann = await table.player("Ann")
    await ann.send({"t": "ask", "text": "first thing"})
    await answered(ann, 2)
    await ann.send({"t": "ask", "text": "second thing"})
    await answered(ann, 4)
    assert "Player: first thing\nYou: Answer 1: play it." in asked()[1]["question"]
    assert asked()[1]["question"].endswith("The player asks:\nsecond thing")

    again = await table.device({"t": "hello", "role": "player", "key": ann.key})
    await until(lambda: len(said(again)) == 4, "the chat on another device")

    await table.host("start_game", players=["Ann", (await table.player("Ben")).view["me"]])
    await table.host("remove_player", player="Ann")  # the hand stays for whoever joins as Ann
    new = await table.player("Ann")
    await until(lambda: new.got("chat"), "a chat")
    assert said(new) == []


@with_table()
async def test_one_question_at_a_time_and_it_can_be_stopped(table):
    asked = use_stand_in(table)
    ann = await table.player("Ann")
    await ann.send({"t": "ask", "text": "a slow one"})
    await until(asked, "the question")
    await ann.send({"t": "ask", "text": "another"})
    assert "still answering" in (await until(lambda: ann.got("error"), "a refusal"))[0]["text"]
    await ann.send({"t": "stop"})
    await answered(ann, 2)
    assert said(ann) == [("you", "a slow one"), ("problem", "Stopped.")]

    # Stopping before it has even begun works too.
    table.server.chats.ask("Ann", "slow again")
    table.server.chats.stop("Ann")
    await answered(ann, 4)
    assert said(ann)[-1] == ("problem", "Stopped.") and len(asked()) == 1
    for text in ("", "   ", "x" * 1001, None):
        await ann.send({"t": "ask", "text": text})
    await until(lambda: len(ann.got("error")) == 5, "refusals")


@with_table()
async def test_problems_are_explained_without_repeating_the_question(table):
    use_stand_in(table)
    ann = await table.player("Ann")
    await ann.send({"t": "ask", "text": "log in, giraffe"})
    await answered(ann, 2)
    await ann.send({"t": "ask", "text": "old version, giraffe"})
    await answered(ann, 4)
    table.server.chats.claude = str(table.folder / "gone")
    await ann.send({"t": "ask", "text": "giraffe"})
    await answered(ann, 6)
    assert [text for who, text in said(ann) if who == "problem"][0] == "Claude couldn’t answer. The details are in the terminal."
    problems = " ".join(table.room.problems)
    assert "Not logged in" in problems and "unknown option" in problems and "FileNotFoundError" in problems
    assert "giraffe" not in problems


def test_questions_stay_out_of_the_debug_log(tmp_path, caplog):
    @with_table()
    async def ask(table):
        use_stand_in(table)
        ann = await table.player("Ann")
        await ann.send({"t": "ask", "text": "hippo"})
        await answered(ann, 2)

    with caplog.at_level(logging.DEBUG, logger="table"):
        ask(tmp_path)
    assert "Ann sent a question for Claude" in caplog.text and "hippo" not in caplog.text


@with_table()
async def test_the_host_can_tell_claude_what_to_do_from_the_big_screen(table):
    asked = use_stand_in(table)
    screen = await table.device({"t": "hello", "role": "table"})
    ann = await table.player("Ann")
    await until(lambda: screen.got("chat"), "the chat box")
    await screen.send({"t": "ask", "text": "a slow game please"})
    await until(lambda: screen.got("chat")[-1]["doing"] == "Testing the game with bots…", "what Claude is doing")
    await screen.send({"t": "stop"})
    await answered(screen, 2)
    await screen.send({"t": "ask", "text": "undo that"})
    await answered(screen, 4)
    first, second = asked()
    assert "--resume" not in first["options"] and option(second, "--resume") == "s1"  # the same conversation
    assert option(first, "--permission-mode") == "dontAsk"
    assert option(first, "--tools") == "Read,Edit,Write"  # nothing that runs commands
    assert "Edit(games/**)" in option(first, "--allowedTools") and option(first, "--disallowedTools") == "Read(data/**)"
    bridge = json.loads(option(first, "--mcp-config"))["mcpServers"]["table"]
    assert bridge["env"]["TABLE_DATA"] == str((table.folder / "data").resolve())
    assert "undo that" not in json.dumps(ann.inbox)


@with_table()
async def test_only_this_computers_big_screen_gets_the_hosts_chat(table):
    asked = use_stand_in(table)
    port = table.server.port

    async def try_from(address: str, **headers):
        socket = await table.http.ws_connect(f"http://{address}:{port}/ws", headers=headers)
        await socket.send_str(json.dumps({"t": "hello", "role": "table"}))
        await socket.send_str(json.dumps({"t": "ask", "text": "let me in"}))
        await asyncio.sleep(0.2)
        seen = []
        while True:
            try:
                seen.append(json.loads((await socket.receive(timeout=0.05)).data)["t"])
            except TimeoutError:
                await socket.close()
                return seen

    # Another website that points its own name at this computer, then a device on the network.
    assert "chat" not in await try_from("127.0.0.1", Host="evil.example", Origin="http://evil.example")
    for address in addresses()[:1]:
        seen = await try_from(address)
        assert "view" in seen and "chat" not in seen
        with pytest.raises(aiohttp.WSServerHandshakeError):
            await try_from(address, Origin=f"http://localhost:{port}")
    assert asked() == []
    assert "chat" in await try_from("127.0.0.1")
    await until(asked, "the question from this computer")


@with_table()
async def test_there_is_no_chat_without_claude_code(table):
    ann = await table.player("Ann")
    await ann.send({"t": "ask", "text": "hello"})
    await asyncio.sleep(0.05)
    assert not ann.got("chat") and not ann.got("error")


@with_table()
async def test_helpers_know_the_rules_unless_the_game_says_the_file_gives_answers_away(table):
    asked = use_stand_in(table)
    ann = await table.player("Ann")

    async def instructions():
        await ann.send({"t": "ask", "text": "how does this work?"})
        await answered(ann, 2 * len(asked()) + 2)
        with open(option(asked()[-1], "--system-prompt-file")) as file:
            return file.read()

    assert "def apply" in await instructions()
    file = table.games / "uno.py"
    file.write_text(file.read_text() + "\n# not loaded yet\n")
    assert "not loaded yet" not in await instructions()  # it describes the rules being played
    file.write_text(file.read_text() + "\nSPOILERS = True\n")
    table.room.install("uno")
    assert "def apply" not in await instructions()
    assert table.room.game.RULES[0] in asked()[-1]["question"]


@with_table()
async def test_every_game_can_be_described(table):
    from table.chat import in_words

    ann = await table.player("Ann")
    assert "games to choose from" in in_words(table.room.snapshot("Ann"))
    for name in ("Ben", "Cy"):
        await table.player(name)
    for game in table.room.games():
        table.room.install(game)
        table.room.start(["Ann", "Ben", "Cy"][: table.room.game.MAX_PLAYERS])
        for _ in range(5):
            mover = next((p for p in table.room.state.players if table.room.snapshot(p)["view"]["moves"]), None)
            if mover:
                table.room.move(mover, table.room.snapshot(mover)["view"]["moves"][0]["id"])
        for player in table.room.state.players:
            about = json.loads(in_words(table.room.snapshot(player)))
            assert about["player"] == player and len(json.dumps(about)) < 60_000
            assert len(about["moves this player can make now"]) == len(table.room.snapshot(player)["view"]["moves"])
    assert ann.view
