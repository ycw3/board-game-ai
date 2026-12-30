import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from test_chat import answered, option, said, use_stand_in
from test_server import until, with_table

from table.check import check_file, load_game
from table.engine import apply_move, legal_moves, new_game, view
from table.language import OWN_NAME, Translator, closest, game_pack, in_drawing, languages, page_words, read_pack, with_endings

ROOT = Path(__file__).parent.parent
GAMES = ROOT / "games"
KOREAN = re.compile("[가-힣]")


# ---- the packs that come with the table ----


class PageText(HTMLParser):
    """Collects everything a person could read in an HTML file."""

    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        self.found += [value for name, value in attrs if name in ("aria-label", "placeholder")]

    def handle_data(self, data):
        self.found += [data.strip()] if data.strip() else []


@pytest.mark.parametrize("path", sorted((ROOT / "languages").glob("*.json")), ids=lambda p: p.stem)
def test_every_word_on_the_pages_is_translated(path):
    pack = read_pack(path)
    assert pack.problems == [] and OWN_NAME in pack.words
    pages = PageText()
    for page in (ROOT / "public").glob("*.html"):
        pages.feed(page.read_text())
    scripts = "\n".join(p.read_text() for p in (ROOT / "public").glob("*.js"))
    used = re.findall(r"\btr\('([^']+)'", scripts)
    assert len(used) == len(re.findall(r"\btr\((?!english)", scripts)), "tr() must be given plain text, so that this test can find it"
    assert [text for text in [*pages.found, *used] if text not in pack.words] == []


@pytest.mark.parametrize("path", sorted(p for p in GAMES.glob("*.py") if list(GAMES.glob(f"{p.stem}.*.json"))), ids=lambda p: p.stem)
def test_every_game_with_a_pack_is_fully_translated(path):
    for code, about in check_file(path).languages.items():
        if about["pack"]:
            assert (code, about["missing"], about["problems"]) == (code, [], [])


def test_the_servers_messages_are_translated():
    korean = Translator(page_words("ko"), ["Ann", "Ben", "Cy"])
    for text in (
        "Uno needs 2 to 10 players, and 1 is ready.", "Chess needs 2 players, and 3 are ready.", "Ann is already taken. Try another name.",
        "The table is full.", "That move isn’t allowed right now.", "Questions can be up to 1000 characters.", "Ann wins", "Ann and Ben win",
        "Ann, Ben and Cy win", "It’s a draw", "Game over", "Testing the game with bots…", "Stopped.",
    ):  # fmt: skip
        translation, missing = korean.look_up(text)
        assert KOREAN.search(translation), text
        assert missing in ([], ["Uno"], ["Chess"])  # a game's own pack has its name


# ---- how translating works ----


def test_blanks():
    words = {
        "{player} plays {card}": "{player}: {card}!",
        "{player} plays {card} and picks {color}": "{player}: {card}, {color}?",
        "{player} hits {player2} for {n}": "{player2} -{n} ({player})",
        "red {value}": "ROT {value}", "red": "ROT", "skip": "AUS", "{one}, {rest}": "{one} + {rest}",
    }  # fmt: skip
    say = Translator(words, ["Ann", "red", "Mr. (X)"])
    assert say("Ann plays red skip") == "Ann: ROT AUS!"
    assert say("Ann plays red 7 and picks red skip") == "Ann: ROT 7, ROT AUS?"  # the entry with more words wins
    assert say("red plays red 7") == "red: ROT 7!"  # someone called red keeps their name
    assert say("Mr. (X) hits Ann for -3") == "Ann --3 (Mr. (X))"
    assert say("Zed hits Ann for 3") == "Zed hits Ann for 3"  # nobody here is called Zed
    assert say("red 1, red 2, red skip") == "ROT 1 + ROT 2 + ROT AUS"
    assert say.look_up("Ann plays blue 7") == ("Ann: blue 7!", ["blue 7"])
    assert say.look_up("K♠ 7") == ("K♠ 7", [])  # nothing to translate


def test_words_in_pictures():
    svg = '<svg><style>text{fill:red}</style><text x="1">Ann &amp; Ben</text><text>red</text><path d="M0 0"/></svg>'
    assert in_drawing(svg, {"Ann & Ben": "<A> & B", "red": "ROT"}.get) == svg.replace("Ann &amp; Ben", "&lt;A&gt; &amp; B").replace(">red<", ">ROT<")


def test_korean_endings():
    for given, right in [("빨강을(를)", "빨강을"), ("나무을(를)", "나무를"), ("빨강(으)로", "빨강으로"), ("물(으)로", "물로"), ("파이(으)로", "파이로"), ("7이(가)", "7이"), ("2이(가)", "2가"), ("‘나무’은(는)", "‘나무’는"), ("Ann과(와)", "Ann과(와)")]:
        assert with_endings(given) == right


def test_choosing_a_language():
    assert languages()["en"] == "English" and languages()["ko"] == "한국어"
    assert [closest(w) for w in ("ko", "ko-KR", "KO-kr", "en-GB", "xx", "../ko", None, ["ko"], "")] == ["ko", "ko", "ko", "en", "en", "en", "en", "en", "en"]


def test_mistakes_in_a_pack_are_explained_and_the_rest_still_works(tmp_path):
    file = tmp_path / "toy.ko.json"
    file.write_text('{"a": "가", "a": "나", "b": 5, "{n} {player}": "{n}", "c {n} {n}": "x", "d {n}": "{card}", "e": "마"}')
    pack = game_pack(tmp_path / "toy.py", "ko")
    assert pack.words == {"a": "가", "e": "마"}
    for expected in ("'a': this is in the file twice", "'b': the translation must be text", "'{n} {player}': it needs some words", "two blanks have the same name", "a blank the English doesn’t: card"):
        assert any(expected in p for p in pack.problems), expected
    for broken in ("{", "[]", '["a"]'):
        file.write_text(broken)
        pack = game_pack(tmp_path / "toy.py", "ko")
        assert pack.words == {} and "toy.ko.json can’t be read" in pack.problems[0]


def test_the_check_lists_what_is_missing_ready_to_use(tmp_path):
    game = tmp_path / "copied.py"
    game.write_text((GAMES / "connect_four.py").read_text())
    about = check_file(game).languages["ko"]
    assert not about["pack"]
    assert {"Connect Four", "{player} drops a disc in column {n}", "Yellow: {player} · Red: {player2}", "yellow disc"} <= set(about["missing"])
    pack = json.loads((GAMES / "connect_four.ko.json").read_text())
    del pack["yellow disc"]
    (tmp_path / "copied.ko.json").write_text(json.dumps(pack))
    report = check_file(game)
    assert report.ok and report.languages["ko"] == {"pack": True, "missing": ["yellow disc"], "more": 0, "problems": []}


def test_only_words_change_and_never_what_the_rules_use():
    game = load_game(GAMES / "uno.py")
    players = ["Ann", "Ben"]
    korean = Translator(game_pack(GAMES / "uno.py", "ko").words, players)
    state = new_game(game, players, 3)
    for _ in range(30):
        mover = next((p for p in players if legal_moves(game, state, p)), None)
        if mover is None:
            break
        before = state.to_json()
        for player in (None, *players):
            plain, translated = view(game, state, player), view(game, state, player, korean)

            def without_words(thing):
                if isinstance(thing, dict):
                    return {k: without_words(v) for k, v in thing.items() if k not in ("label", "text", "sub", "log", "svg", "result")}
                return [without_words(v) for v in thing] if isinstance(thing, list) else thing

            assert without_words(plain) == without_words(translated)
        assert state.to_json() == before
        apply_move(game, state, mover, legal_moves(game, state, mover)[0].id)


# ---- at the table ----


async def korean_player(table, name):
    device = await table.device({"t": "hello", "role": "player", "language": "ko-KR"})
    await device.send({"t": "join", "name": name})
    await until(lambda: device.view, f"{name} to join")
    return device


@with_table()
async def test_people_at_one_table_can_use_different_languages(table):
    ann, ben = await table.player("Ann"), await korean_player(table, "Ben")
    screen = await table.device({"t": "hello", "role": "table", "language": "fr"})
    kinds = [m["t"] for m in ben.inbox]
    assert kinds.index("words") < kinds.index("view")  # the page needs the words to draw anything
    assert ben.got("words")[0]["words"]["Your turn"] == "내 차례예요" and ben.got("words")[0]["languages"]["ko"] == "한국어"
    assert (ben.view["game"]["name"], ann.view["game"]["name"]) == ("우노", "Uno")
    assert "커넥트 포" in [g["name"] for g in ben.view["menu"]] and KOREAN.search(ben.view["game"]["rules"][0])

    await table.host("start_game", players=["Ann", "Ben"])
    await ann.send({"t": "move", "id": "draw"})
    await until(lambda: ben.view["view"] and ben.view["view"]["log"] and screen.view and screen.view["view"], "the move")
    assert ben.view["view"]["log"][-1] == "Ann님이 카드를 1장 뽑았어요"
    assert screen.view["view"]["log"][-1] == "Ann draws a card"
    assert table.room.state.log[-1] == "Ann draws a card"  # the game itself stays in English
    await ben.send({"t": "move", "id": "draw"})
    assert KOREAN.search((await until(lambda: ben.got("error"), "a refusal"))[0]["text"])

    # Hidden cards stay hidden in every language.
    state = table.room.state
    for name, device in (("Ben", ben), (None, screen)):
        for zone in state.zones.values():
            if not zone.visible_to(name):
                assert not [p.id for p in zone.pieces if f'"{p.id}"' in json.dumps(device.view)]

    about = (await table.host("get_state"))["languages"]
    assert about == {"in_use": ["en", "ko"], "in_use_without_a_pack_for_this_game": []}


@with_table()
async def test_changing_language_during_a_game(table):
    ann, _ = await table.player("Ann"), await table.player("Ben")
    await table.host("start_game", players=["Ann", "Ben"])
    await until(lambda: ann.view["view"], "the start")
    hand = ann.hand()
    await ann.send({"t": "language", "language": "ko"})
    await until(lambda: ann.view["language"] == "ko", "Korean")
    assert ann.hand() == hand and ann.view["view"]["zones"]["hand:Ann"]["label"] == "내 카드"
    await ann.send({"t": "language", "language": "en"})
    await until(lambda: ann.view["language"] == "en", "English")
    assert ann.view["view"]["zones"]["hand:Ann"]["label"] == "Your hand" and ann.got("words")[-1]["words"] == {}


@with_table()
async def test_a_game_without_a_pack_is_in_english_until_one_is_written(table):
    pack = table.games / "uno.ko.json"
    words = pack.read_text()
    pack.unlink()
    ann, ben = await korean_player(table, "Ann"), await table.player("Ben")
    assert not ann.view["translated"] and ann.view["game"]["name"] == "Uno" and ben.view["translated"]
    assert (await table.host("get_state"))["languages"]["in_use_without_a_pack_for_this_game"] == ["ko"]
    assert "ko" not in (await table.host("list_games"))["games"]["uno"]
    await table.host("start_game", players=["Ann", "Ben"])
    await until(lambda: ann.view["view"], "the start")
    hand = ann.hand()

    pack.write_text(words)
    answer = await table.host("load_game", id="uno", keep_state=True)
    assert answer["report"]["languages"]["ko"] == "everything the bots saw is translated"
    await until(lambda: ann.view["translated"], "the translation")
    assert ann.hand() == hand and ann.view["game"]["name"] == "우노"

    pack.write_text("{ oops")  # a broken pack is mentioned, and the game goes on in English
    assert (await table.host("load_game", id="uno", keep_state=True))["loaded"]
    await until(lambda: not ann.view["translated"], "English again")
    assert ann.hand() == hand and "uno.ko.json can’t be read" in table.room.problems[-1]


@with_table()
async def test_claude_can_say_something_in_each_language(table):
    ann, ben = await table.player("Ann"), await korean_player(table, "Ben")
    await table.host("say", text="Snacks!", translations={"ko": "간식!"})
    await until(lambda: ann.view["notice"] and ben.view["notice"], "the message")
    assert (ann.view["notice"]["text"], ben.view["notice"]["text"]) == ("Snacks!", "간식!")
    await table.host("say", text="More snacks!")
    await until(lambda: ben.view["notice"]["text"] == "More snacks!", "a message with no translation")
    table.room.notices = [{"text": "From an older version", "to": None}]
    assert table.room.snapshot("Ben", "ko")["notice"]["text"] == "From an older version"


@with_table()
async def test_the_chat_helper_knows_what_a_korean_phone_shows(table):
    asked = use_stand_in(table)
    ben = await korean_player(table, "Ben")
    await ben.send({"t": "ask", "text": "log in"})
    await answered(ben, 2)
    (run,) = asked()
    assert "우노" in run["question"] and "한국어" in run["question"]
    assert "language of their question" in Path(option(run, "--system-prompt-file")).read_text()
    assert said(ben)[0] == ("you", "log in") and KOREAN.search(said(ben)[1][1])  # what they typed is left alone
    assert table.server.chats.chat("Ben").lines[1]["text"].startswith("Claude couldn’t answer")
