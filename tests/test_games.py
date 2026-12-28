import types
from pathlib import Path

import pytest

from table.check import check, check_file, load_game
from table.engine import IllegalMove, Move, Piece, State, Zone, apply_move, legal_moves, new_game, play, result_text, view

GAMES = Path(__file__).parent.parent / "games"
uno = load_game(GAMES / "uno.py")
connect_four = load_game(GAMES / "connect_four.py")
peg_solitaire = load_game(GAMES / "peg_solitaire.py")
scoundrel = load_game(GAMES / "scoundrel.py")


@pytest.mark.parametrize("path", sorted(GAMES.glob("*.py")), ids=lambda p: p.stem)
def test_every_game_survives_bot_play(path):
    report = check(load_game(path), games=60)
    assert report.problems == []
    assert report.ok


# ---- the checker ----


def variant(game, **changes):
    """A copy of a game with some parts replaced."""
    return types.SimpleNamespace(**{**vars(game), **changes})


def after_apply(game, extra):
    def apply(state, player, move):
        game.apply(state, player, move)
        extra(state, move)

    return variant(game, apply=apply)


def leak_in_moves(state, player):
    moves = uno.moves(state, player)
    if moves and state.zones["deck"].pieces:
        moves[0].label = state.zones["deck"].pieces[0].id
    return moves


def changes_while_listing(state, player):
    state.vars["count"] = state.vars.get("count", 0) + 1
    return connect_four.moves(state, player)


def crash(state, player, move):
    raise KeyError("oops")


endless = types.SimpleNamespace(
    NAME="Endless", MIN_PLAYERS=2, MAX_PLAYERS=2, RULES=["x"],
    setup=lambda s: None, moves=lambda s, p: [Move("a", "a")], apply=lambda s, p, m: None, winners=lambda s: None,
)  # fmt: skip

BROKEN = {
    "named in public information": after_apply(uno, lambda s, m: s.vars.update(peek=s.zones["deck"].pieces[-1].id if s.zones["deck"].pieces else None)),
    "names a piece they can’t see": variant(uno, moves=leak_in_moves),
    "lost, added or duplicated": after_apply(uno, lambda s, m: m.piece and s.zones["discard"].pieces.pop(0)),
    "gives a different game": after_apply(uno, lambda s, m: s.vars.update(x=str(object()))),
    "gets stuck": variant(connect_four, moves=lambda s, p: [] if p == "Bot 2" else connect_four.moves(s, p)),
    "never ends": endless,
    "only apply() may": variant(connect_four, moves=changes_while_listing),
    "crashes: KeyError: 'oops'": variant(connect_four, apply=crash),
    "can’t be saved": after_apply(connect_four, lambda s, m: s.vars.update(seen={1, 2})),
    "Saving and reloading changes": after_apply(connect_four, lambda s, m: s.vars.update(counts={1: 2})),
    "isn’t on the board": variant(connect_four, moves=lambda s, p: [Move(m.id, m.label, data=m.data, target="nowhere") for m in connect_four.moves(s, p)]),
    "RULES": variant(connect_four, RULES=[]),
    "winners() is missing": variant(connect_four, winners=None),
}


@pytest.mark.parametrize("expected", BROKEN)
def test_the_checker_catches(expected):
    report = check(BROKEN[expected], games=8, max_moves=600)
    assert not report.ok
    assert any(expected in p["problem"] for p in report.problems), report.problems


def test_problems_point_at_the_line_in_the_game_file(tmp_path):
    source = (GAMES / "uno.py").read_text()
    line = next(i for i, text in enumerate(source.splitlines(), 1) if 'state.vars["direction"] *= -1' in text)
    file = tmp_path / "typo.py"
    file.write_text(source.replace('state.vars["direction"] *= -1', 'state.vars["direcion"] *= -1'))
    assert check_file(file).problems[0]["problem"] == f"The game crashes: KeyError: 'direcion' (typo.py, line {line}, in apply)"
    file.write_text("NAME = 'x'\ndef setup(:\n")
    assert "SyntaxError: invalid syntax (typo.py, line 2)" in check_file(file).problems[0]["problem"]


@pytest.mark.parametrize("line", ["from games.uno import make_deck", "import games.uno", "from . import uno", "import numpy", "from table import room", "from table.room import Room"])
def test_a_game_must_work_as_a_single_file(tmp_path, line):
    file = tmp_path / "copy.py"
    file.write_text((GAMES / "connect_four.py").read_text() + f"\n\ndef later():\n    {line}\n")
    assert "must work as a single file" in check_file(file).problems[0]["problem"]


def test_a_game_may_use_the_standard_library(tmp_path):
    file = tmp_path / "copy.py"
    file.write_text("import itertools\nfrom collections import Counter\nfrom table import engine\n" + (GAMES / "connect_four.py").read_text())
    assert check_file(file).ok


def test_the_framework_never_names_a_game():
    root = GAMES.parent
    code = "\n".join(p.read_text() for folder in ("table", "public") for p in (root / folder).iterdir() if p.is_file())
    code = code.replace("games/uno.py", "").replace("(uno.py, line 84, in apply)", "")  # examples in help text
    assert [p.stem for p in GAMES.glob("*.py") if p.stem in code] == []


def test_wrong_field_values_are_caught_early():
    for make in (lambda: Zone(see="onwer"), lambda: Zone(layout="pile"), lambda: Zone(at=[1, 2]), lambda: Piece("a", shape="hex"), lambda: Move("a", "a", target=[1, 2])):
        with pytest.raises(ValueError):
            make()


# ---- the engine ----


def bidding():
    """Everyone chooses at once, and bids stay secret until all are in."""

    def setup(s):
        def suit(name):
            return [Piece(f"{name}{i}", text=str(i), data={"value": i}) for i in range(1, 7)]

        s.zones.update(prizes=Zone(see="none", pieces=suit("p")), up=Zone(), used=Zone())
        s.vars["score"] = {p: 0 for p in s.players}
        for i, p in enumerate(s.players):
            s.zones[f"hand:{p}"] = Zone(see="owner", owner=p, pieces=suit(f"h{i}-"))
            s.zones[f"bid:{p}"] = Zone(see="owner", owner=p)
        s.shuffle("prizes")
        s.move("prizes", "up")

    def moves(s, p):
        return [] if s.zones[f"bid:{p}"].pieces else [Move(c.id, f"Bid {c.text}", piece=c.id) for c in s.zones[f"hand:{p}"].pieces]

    def apply(s, p, m):
        s.move(f"hand:{p}", f"bid:{p}", m.piece)
        if any(not s.zones[f"bid:{q}"].pieces for q in s.players):
            return
        bids = {q: s.zones[f"bid:{q}"].pieces[0].data["value"] for q in s.players}
        best = [q for q in s.players if bids[q] == max(bids.values())]
        if len(best) == 1:
            s.vars["score"][best[0]] += sum(c.data["value"] for c in s.zones["up"].pieces)
            while s.move("up", "used"):
                pass
        for q in s.players:
            s.move(f"bid:{q}", "used")
        s.move("prizes", "up")

    def winners(s):
        if any(s.zones[f"hand:{p}"].pieces for p in s.players):
            return None
        return [p for p, score in s.vars["score"].items() if score == max(s.vars["score"].values())]

    return types.SimpleNamespace(NAME="Bidding", MIN_PLAYERS=2, MAX_PLAYERS=3, RULES=["Highest bid wins."], setup=setup, moves=moves, apply=apply, winners=winners)


def test_everyone_moving_at_once_with_secret_bids():
    game = bidding()
    assert check(game, games=60).problems == []
    state = new_game(game, ["Ann", "Ben"], 1)
    assert view(game, state)["waitingFor"] == ["Ann", "Ben"]
    move = legal_moves(game, state, "Ann")[0]
    state = play(game, state, "Ann", move.id)
    seen = view(game, state, "Ben")
    assert seen["waitingFor"] == ["Ben"]
    assert seen["zones"]["bid:Ann"]["pieces"] is None
    assert move.id not in str(seen)


def test_private_data_is_never_sent():
    state = new_game(uno, ["Ann", "Ben"], 3)
    seen = view(uno, state, "Ann")
    everything = [p for z in seen["zones"].values() for p in z["pieces"] or []] + seen["moves"]
    assert everything
    assert not any("data" in thing for thing in everything)


def test_a_move_that_isnt_legal_changes_nothing():
    state = new_game(uno, ["Ann", "Ben"], 3)
    before = state.to_json()
    with pytest.raises(IllegalMove):
        play(uno, state, "Ben", "draw")
    assert state.to_json() == before
    with pytest.raises(LookupError, match="no zone called 'nowhere'"):
        state.move("deck", "nowhere")


# ---- Uno, set up by hand and compared with its rules list ----


def uno_with(top: str, players=("Ann", "Ben", "Cy"), **hands) -> State:
    state = new_game(uno, list(players), 7)
    cards = [p for z in state.zones.values() for p in z.pieces]
    for zone in state.zones.values():
        zone.pieces = []

    def take(label):
        return cards.pop(next(i for i, c in enumerate(cards) if c.label == label))

    state.zones["discard"].pieces = [take(top)]
    for player, labels in hands.items():
        state.zones[f"hand:{player}"].pieces = [take(label) for label in labels]
    state.zones["deck"].pieces = cards
    state.vars["color"] = top.split()[0]
    return state


def labels(state, player):
    return [m.label for m in legal_moves(uno, state, player)]


def do(state, player, label):
    return play(uno, state, player, next(m.id for m in legal_moves(uno, state, player) if m.label == label))


def count(state, player):
    return len(state.zones[f"hand:{player}"].pieces)


def test_uno_matching_and_wild_4_only_without_the_color():
    others = {"Ben": ["blue 1"], "Cy": ["blue 2"]}
    state = uno_with("red 5", Ann=["red 9", "green 5", "blue 8", "a wild +4"], **others)
    assert labels(state, "Ann") == ["Play red 9", "Play green 5", "Draw a card"]
    assert labels(state, "Ben") == []
    state = uno_with("red 5", Ann=["blue 8", "a wild +4"], **others)
    assert sum(label.startswith("Make it") for label in labels(state, "Ann")) == 4
    state = do(state, "Ann", "Make it green")
    assert (state.vars["color"], count(state, "Ben"), state.vars["turn"]) == ("green", 5, "Cy")


def test_uno_skip_reverse_and_draw_two():
    state = uno_with("red 5", Ann=["red skip", "red reverse", "red +2", "red 1"], Ben=["blue 1"], Cy=["blue 2"])
    assert do(state, "Ann", "Play red skip").vars["turn"] == "Cy"
    assert do(state, "Ann", "Play red reverse").vars["turn"] == "Cy"
    plus = do(state, "Ann", "Play red +2")
    assert (plus.vars["turn"], count(plus, "Ben")) == ("Cy", 3)
    two = uno_with("red 5", players=("Ann", "Ben"), Ann=["red reverse", "red 1"], Ben=["blue 1"])
    assert do(two, "Ann", "Play red reverse").vars["turn"] == "Ann"


def test_uno_a_drawn_card_can_be_played_or_kept_and_nothing_else():
    state = uno_with("red 5", Ann=["red 9", "blue 8"], Ben=["blue 1"], Cy=["blue 2"])
    deck = state.zones["deck"].pieces
    deck.append(deck.pop(next(i for i, c in enumerate(deck) if c.label == "red 2")))
    state = do(state, "Ann", "Draw a card")
    assert labels(state, "Ann") == ["Play red 2", "Keep it"]
    state = do(state, "Ann", "Keep it")
    assert (state.vars["turn"], count(state, "Ann")) == ("Ben", 3)


def test_uno_reshuffles_when_the_deck_runs_out():
    state = uno_with("red 5", Ann=["blue 8"], Ben=["blue 1"], Cy=["blue 2"])
    state.zones["discard"].pieces[:0] = state.zones["deck"].pieces
    state.zones["deck"].pieces = []
    state = do(state, "Ann", "Draw a card")
    assert (count(state, "Ann"), [c.label for c in state.zones["discard"].pieces]) == (2, ["red 5"])


# ---- solo games ----


def test_results_in_words():
    def text(players, winners):
        return result_text(State(players, 0), winners)

    assert text(["Ann"], ["Ann"]) == "Ann wins"
    assert text(["Ann"], []) == "Game over"
    assert text(["Ann", "Ben"], []) == "It’s a draw"
    assert text(["Ann", "Ben", "Cy"], ["Ann", "Ben", "Cy"]) == "Ann, Ben and Cy win"


# Each jump is the peg's column, row and direction.
PERFECT_GAME = "31d 12r 20d 40l 32l 02r 42u 62l 23u 20d 03r 23u 43l 63l 43u 40d 24u 21d 04r 34l 45u 64l 26u 23d 46l 26u 14r 34r 42d 54l 35u"


def test_peg_solitaire_can_be_won():
    state = new_game(peg_solitaire, ["Ann"], 1)
    assert len(state.zones["board"].pieces) == 32
    names = {name[0]: name for name in peg_solitaire.DIRECTIONS}
    for column, row, direction in PERFECT_GAME.split():
        assert view(peg_solitaire, state)["result"] is None
        peg = next(p for p in state.zones["board"].pieces if p.data["at"] == [int(column), int(row)])
        state = play(peg_solitaire, state, "Ann", f"{peg.id}:{names[direction]}")
    seen = view(peg_solitaire, state)
    assert (seen["result"], seen["status"]["text"]) == ("Ann wins", "One peg left, in the center. Perfect!")


def dungeon(room: str, weapon=None, slain=(), rest="", **changes) -> State:
    """A Scoundrel game with chosen cards, such as "monster 9, potion 4"."""
    state = new_game(scoundrel, ["Ann"], 1)
    cards = state.zones["room"].pieces + state.zones["dungeon"].pieces

    def take(labels):
        return [cards.pop(next(i for i, c in enumerate(cards) if c.label == label)) for label in labels]

    state.zones["room"].pieces = take(room.split(", "))
    state.zones["weapon"].pieces = take([weapon] if weapon else [])
    state.zones["slain"].pieces = take(slain)
    state.zones["dungeon"].pieces = take(rest.split(", ") if rest else [])
    state.vars.update(changes)
    return state


def options(state):
    cards = {c.id: c.label for c in state.zones["room"].pieces}
    return {(cards.get(m.piece), m.label): m.id for m in legal_moves(scoundrel, state, "Ann")}


def act(state, *choice):
    return play(scoundrel, state, "Ann", options(state)[choice])


def test_scoundrel_weapons():
    state = dungeon("monster 9, monster 6, monster 3, weapon 7", weapon="weapon 5")
    state = act(state, "monster 6", "Use your weapon (lose 1)")
    assert state.vars["health"] == 19
    assert ("monster 9", "Fight bare-handed (lose 9)") in options(state)
    assert not any(card == "monster 9" and "weapon" in label for card, label in options(state))  # stronger than the 6
    state = act(state, "monster 3", "Use your weapon (lose 0)")
    state = act(state, "weapon 7", "Take weapon 7")
    assert [c.label for c in state.zones["weapon"].pieces] == ["weapon 7"]
    assert (state.zones["slain"].pieces, len(state.zones["discard"].pieces)) == ([], 3)
    assert ("monster 9", "Use your weapon (lose 2)") in options(state)
    equal = dungeon("monster 6, potion 2", weapon="weapon 5", slain=["monster 6"])
    assert ("monster 6", "Fight bare-handed (lose 6)") in options(equal) and len(options(equal)) == 2


def test_scoundrel_potions():
    state = dungeon("potion 8, potion 5, monster 2, monster 3", health=15, rest="potion 9, potion 7, monster 4")
    state = act(state, "potion 8", "Drink (gain 5)")
    assert state.vars["health"] == 20
    state = act(state, "monster 3", "Fight bare-handed (lose 3)")
    state = act(state, "potion 5", "Drink (gain 0)")
    assert state.vars["health"] == 17
    assert len(state.zones["room"].pieces) == 4  # one left over, three new
    assert ("potion 9", "Drink (gain 3)") in options(state)  # a new room, so potions work again


def test_scoundrel_running():
    room = ["monster 9", "monster 6", "monster 3", "weapon 7"]
    state = dungeon(", ".join(room), rest="potion 2, potion 3, potion 4, potion 5, potion 6")
    after = act(state, None, "Run from this room")
    assert [c.label for c in after.zones["dungeon"].pieces][:4] == room
    assert (None, "Run from this room") not in options(after)
    started = act(state, "weapon 7", "Take weapon 7")
    assert (None, "Run from this room") not in options(started)
    for label in ("potion 6", "potion 5", "potion 4"):
        after = act(after, label, next(text for card, text in options(after) if card == label))
    assert (None, "Run from this room") in options(after)


def test_scoundrel_endings():
    dead = act(dungeon("monster 9, monster 6", rest="monster 14, potion 3", health=9), "monster 9", "Fight bare-handed (lose 9)")
    assert (view(scoundrel, dead)["result"], scoundrel.score(dead)) == ("Game over", -20)
    alive = act(dungeon("monster 4", health=9), "monster 4", "Fight bare-handed (lose 4)")
    assert (view(scoundrel, alive)["result"], scoundrel.score(alive)) == ("Ann wins", 5)
    assert scoundrel.score(act(dungeon("potion 6", health=18), "potion 6", "Drink (gain 2)")) == 26
    assert scoundrel.score(act(dungeon("potion 6", health=10), "potion 6", "Drink (gain 6)")) == 16


# Found by a search that could see the whole deck. Random bots die long before the end.
SURVIVED = """
c28 c25:weapon c39 c37 c22:weapon c16:weapon c38 c1:weapon c35 run c36 c0:weapon c10:hands run c26 c13:weapon c32
c8:weapon c18:weapon c3:weapon run c40 c29 c5:weapon run c17:weapon c15:weapon c27 c41 c30 c20:weapon run c4:weapon
c2:weapon c14:weapon c34 c11:weapon c23:weapon run c43 c19:weapon c33 run c12:weapon c24:weapon c7:weapon c6:weapon c31
c9:weapon c42 c21:weapon
"""


def test_a_whole_scoundrel_dungeon_can_be_survived():
    state = new_game(scoundrel, ["Ann"], 0)
    for move_id in SURVIVED.split():
        assert scoundrel.winners(state) is None
        apply_move(scoundrel, state, "Ann", move_id)
        assert 0 < state.vars["health"] <= 20
        assert sum(len(z.pieces) for z in state.zones.values()) == 44
    assert (scoundrel.winners(state), scoundrel.score(state)) == (["Ann"], 13)
    assert not state.zones["dungeon"].pieces and not state.zones["room"].pieces
