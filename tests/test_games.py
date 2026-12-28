import types
from pathlib import Path

import pytest

from table.check import check, check_file, load_game
from table.engine import IllegalMove, Move, Piece, State, Zone, legal_moves, new_game, play, view

GAMES = Path(__file__).parent.parent / "games"
uno = load_game(GAMES / "uno.py")
connect_four = load_game(GAMES / "connect_four.py")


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


def test_wrong_field_values_are_caught_early():
    for make in (lambda: Zone(see="onwer"), lambda: Zone(layout="pile"), lambda: Zone(at=[1, 2]), lambda: Piece("a", shape="hex")):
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
