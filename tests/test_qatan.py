from pathlib import Path

import pytest

from table.check import load_game
from table.engine import State, apply_move, legal_moves, new_game, play, view

qatan = load_game(Path(__file__).parent.parent / "games" / "qatan.py")
PLAYERS = ["Ann", "Ben", "Cy"]


def island(turn="Ann", doing="main", dice=(1, 2), players=PLAYERS, **hands) -> State:
    """An empty island in the middle of a game. Hands are given like Ann="wood brick"."""
    state = new_game(qatan, players, 5)
    state.vars.update(turn=turn, doing=doing, dice=list(dice) if dice else None)
    for player, resources in hands.items():
        for resource in resources.split():
            qatan.gain(state, player, {resource: 1})
    return state


def options(state, player="Ann"):
    return {m.id for m in legal_moves(qatan, state, player)}


def do(state, *moves, player="Ann"):
    for move in moves:
        state = play(qatan, state, player, move)
    return state


def tap(state, player, start):
    """Play the first legal move whose id starts this way."""
    return play(qatan, state, player, next(m.id for m in legal_moves(qatan, state, player) if m.id.startswith(start)))


def give_card(state, player, kind):
    card = next(c for c in state.zones["deck"].pieces if c.data["kind"] == kind)
    state.move("deck", f"cards:{player}", card.id)
    return card.id


def path(length, start=0, avoid=()):
    """Edges that join end to end, and the corners along them."""

    def extend(corners):
        if len(corners) > length:
            return corners
        ahead = (extend([*corners, c]) for c in qatan.NEXT_TO[corners[-1]] if c not in corners and c not in avoid)
        return next((found for found in ahead if found), None)

    corners = extend([start])
    return corners and ([edge_between(a, b) for a, b in zip(corners, corners[1:])], corners)


def edge_between(a, b):
    return next(e for e in qatan.EDGES_OF[a] if b in qatan.EDGES[e])


def test_the_island():
    assert (len(qatan.TILE_AT), len(qatan.CORNER_AT), len(qatan.EDGES)) == (19, 54, 72)
    assert len({c for e in qatan.PORT_EDGES for c in qatan.EDGES[e]}) == 18  # no two ports share a corner
    for seed in range(40):
        v = new_game(qatan, PLAYERS, seed).vars
        assert sorted(v["tiles"]) == sorted(qatan.TILES) and sorted(v["numbers"]) == [0, *qatan.NUMBERS]
        assert v["tiles"][v["robber"]] == "desert" and v["numbers"][v["robber"]] == 0
        red = [t for t, n in enumerate(v["numbers"]) if n in (6, 8)]
        assert not any(len(set(qatan.TILE_CORNERS[a]) & set(qatan.TILE_CORNERS[b])) == 2 for a in red for b in red if a != b)


def test_starting_placement_goes_round_and_back():
    state, order = new_game(qatan, PLAYERS, 5), []
    while state.vars["doing"].startswith("first"):
        player = state.vars["turn"]
        order.append(player)
        state = tap(state, player, "first settlement")
        corner = state.vars["last_corner"]
        assert options(state, player) == {f"first road:{e}" for e in qatan.EDGES_OF[corner] if qatan.road_owner(state, e) is None} | {"take back"}
        state = tap(state, player, "first road")
        assert not {corner, *qatan.NEXT_TO[corner]} & set(qatan.open_corners(state))
    assert order == ["Ann", "Ben", "Cy", "Cy", "Ben", "Ann"]
    assert (state.vars["turn"], state.vars["doing"]) == ("Ann", "roll")
    for player in PLAYERS:
        second = state.vars["settlements"][player][1]
        land = [t for t in qatan.TILES_TOUCHING[second] if state.vars["tiles"][t] != "desert"]
        assert sum(qatan.holding(state, player).values()) == len(land)


def test_a_misplaced_starting_settlement_can_be_moved():
    state = island(turn="Ann", doing="first settlement", dice=None)
    state.vars["settlements"]["Ann"] = [0]
    before = state.vars["settlements"]["Ann"], options(state)
    corner = next(c for c in qatan.open_corners(state) if len(qatan.TILES_TOUCHING[c]) == 3)
    state = do(state, f"first settlement:{corner}")
    assert qatan.holding(state, "Ann")
    state = do(state, "take back")
    assert (state.vars["settlements"]["Ann"], options(state)) == before
    assert not qatan.holding(state, "Ann")


def test_rolling_pays_settlements_and_cities_but_not_under_the_robber():
    state = island()
    tile = next(t for t, n in enumerate(state.vars["numbers"]) if n == 8)
    resource, corners = state.vars["tiles"][tile], qatan.TILE_CORNERS[tile]
    state.vars["settlements"]["Ann"], state.vars["cities"]["Ben"] = [corners[0]], [corners[2]]
    qatan.produce(state, 8)
    assert (qatan.holding(state, "Ann")[resource], qatan.holding(state, "Ben")[resource]) == (1, 2)
    state.vars["robber"] = tile
    qatan.produce(state, 8)
    assert (qatan.holding(state, "Ann")[resource], qatan.holding(state, "Ben")[resource]) == (1, 2)
    state.vars["robber"] = state.vars["tiles"].index("desert")
    bank = state.zones[f"bank:{resource}"]
    state.zones["played"].pieces, bank.pieces = bank.pieces[2:], bank.pieces[:2]
    qatan.produce(state, 8)  # 3 owed and 2 left, so nobody gets any
    assert (qatan.holding(state, "Ann")[resource], len(state.zones[f"bank:{resource}"].pieces)) == (1, 2)
    state.vars["settlements"]["Ann"] = []
    bank.pieces.pop()
    qatan.produce(state, 8)  # only Ben is owed, so Ben gets what's left
    assert qatan.holding(state, "Ben")[resource] == 3


def test_building_costs_and_places():
    state = island(Ann="wood brick wood brick sheep wheat wheat wheat ore ore ore")
    edges, corners = path(3)
    state.vars["settlements"]["Ann"], state.vars["roads"]["Ann"] = [corners[0]], edges[:1]
    assert {"build:road", "build:city"} <= options(state) and "build:settlement" not in options(state)  # too close
    state = do(state, "build:road", f"road:{edges[1]}")
    assert {"build:settlement"} <= options(state)
    state = do(state, "build:settlement", f"settlement:{corners[2]}", "build:city", f"city:{corners[0]}")
    assert (state.vars["settlements"]["Ann"], state.vars["cities"]["Ann"]) == ([corners[2]], [corners[0]])
    assert not state.zones["hand:Ann"].pieces and qatan.points(state, "Ann") == 3
    assert options(state) == {"end"}


def test_roads_cant_pass_through_someone_elses_settlement():
    state = island(Ann="wood brick")
    edges, corners = path(2)
    state.vars["roads"]["Ann"], state.vars["settlements"]["Ann"] = edges[:1], [corners[0]]
    assert edges[1] in qatan.road_spots(state, "Ann")
    state.vars["settlements"]["Ben"] = [corners[1]]
    assert edges[1] not in qatan.road_spots(state, "Ann")


def test_longest_road():
    state = island()
    edges, corners = path(7)
    state.vars["roads"]["Ann"] = edges[:4]
    qatan.update_longest_road(state)
    assert state.vars["longest_road"] is None
    state.vars["roads"]["Ann"] = edges[:6]
    qatan.update_longest_road(state)
    assert (state.vars["longest_road"], state.vars["road_length"]["Ann"], qatan.points(state, "Ann")) == ("Ann", 6, 2)

    elsewhere = (path(6, start, avoid=corners) for start in range(54) if start not in corners)
    state.vars["roads"]["Ben"] = next(found for found in elsewhere if found)[0]
    qatan.update_longest_road(state)
    assert state.vars["longest_road"] == "Ann"  # a tie doesn't take it away
    state.vars["settlements"]["Cy"] = [corners[3]]  # cuts Ann's road into 3 and 3
    qatan.update_longest_road(state)
    assert (state.vars["road_length"]["Ann"], state.vars["longest_road"]) == (3, "Ben")

    loop = qatan.TILE_CORNERS[9]
    ring = [edge_between(a, b) for a, b in zip(loop, loop[1:] + loop[:1])]
    state.vars["roads"], state.vars["settlements"]["Cy"] = {"Ann": ring, "Ben": [], "Cy": []}, []
    assert qatan.road_length(state, "Ann") == 6


def test_a_seven_makes_big_hands_discard_then_robs():
    state = island(doing="roll", dice=None, Ann="wood " * 9, Ben="ore " * 7, Cy="sheep " * 8)

    def next_roll(seed):
        rng = State([], seed, random_count=state.random_count).rng()
        return rng.randint(1, 6) + rng.randint(1, 6)

    state.seed = next(seed for seed in range(200) if next_roll(seed) == 7)
    state = do(state, "roll")
    assert state.vars["discards"] == {"Ann": 4, "Cy": 4} and options(state, "Ben") == set()
    for player in ("Cy", "Ann"):
        for _ in range(4):
            state = tap(state, player, "discard")
    assert [len(state.zones[f"hand:{p}"].pieces) for p in PLAYERS] == [5, 7, 4]
    tile = next(t for t in range(19) if t != state.vars["robber"])
    state.vars["settlements"]["Ben"] = [qatan.TILE_CORNERS[tile][0]]
    assert f"robber:{state.vars['robber']}" not in options(state)
    state = do(state, f"robber:{tile}")
    assert options(state) == {"steal:Ben"}
    state = do(state, "steal:Ben")
    assert (qatan.holding(state, "Ann")["ore"], state.vars["doing"], state.vars["robber"]) == (1, "main", tile)
    assert "ore" not in state.log[-1]  # nobody is told what was stolen


def test_trading_with_players():
    state = island(Ann="wood wood brick", Ben="ore", Cy="sheep")
    state = do(state, "open:offer")
    state = tap(state, "Ann", "give:")
    state = do(state, "want:ore")
    assert not any(m.id.startswith("want:wood") for m in legal_moves(qatan, state, "Ann"))
    state = do(state, "send")
    assert (options(state, "Ben"), options(state, "Cy"), options(state)) == ({"accept", "refuse"}, {"refuse"}, {"back"})
    after = do(state, "accept", player="Ben")
    assert (qatan.holding(after, "Ann"), qatan.holding(after, "Ben")) == ({"wood": 1, "brick": 1, "ore": 1}, {"wood": 1})
    state = do(do(state, "refuse", player="Cy"), "refuse", player="Ben")
    assert (state.vars["doing"], qatan.holding(state, "Ann")["wood"]) == ("main", 2)


def test_trading_with_the_bank_and_ports():
    state = island(Ann="wood wood wood wood ore ore")
    assert "bank gives:wood" in options(do(state, "open:bank gives")) and "bank gives:ore" not in options(do(state, "open:bank gives"))
    traded = do(state, "open:bank gives", "bank gives:wood", "bank gets:brick")
    assert qatan.holding(traded, "Ann") == {"brick": 1, "ore": 2}
    ports = dict(zip(state.vars["ports"], qatan.PORT_EDGES))
    state.vars["settlements"]["Ann"] = [qatan.EDGES[ports["ore"]][0]]
    assert [qatan.bank_rate(state, "Ann", r) for r in ("ore", "wood")] == [2, 4]
    state.vars["settlements"]["Ann"].append(qatan.EDGES[ports["any"]][1])
    assert [qatan.bank_rate(state, "Ann", r) for r in ("ore", "wood")] == [2, 3]


def test_development_cards_wait_a_turn_and_only_one_a_turn():
    state = island(Ann="sheep wheat ore")
    state = do(state, "buy")
    bought = state.zones["cards:Ann"].pieces[0].id
    assert f"play:{bought}" not in options(state) and f"'{bought}'" not in str(view(qatan, state, "Ben"))
    for card in list(state.zones["cards:Ann"].pieces):
        state.move("cards:Ann", "deck", card.id)
    first, second = give_card(state, "Ann", "knight"), give_card(state, "Ann", "monopoly")
    assert {f"play:{first}", f"play:{second}"} <= options(state)
    state = tap(do(state, f"play:{first}"), "Ann", "robber:")
    assert state.vars["knights"]["Ann"] == 1 and f"play:{second}" not in options(state)


def test_a_knight_can_be_played_before_rolling():
    state = island(doing="roll", dice=None)
    knight = give_card(state, "Ann", "knight")
    state = tap(do(state, f"play:{knight}"), "Ann", "robber:")
    assert options(state) == {"roll"}


def test_what_the_other_cards_do():
    state = island(Ann="wood", Ben="ore ore", Cy="ore sheep")
    state = do(state, f"play:{give_card(state, 'Ann', 'monopoly')}", "monopoly:ore")
    assert qatan.holding(state, "Ann") == {"wood": 1, "ore": 3} and qatan.holding(state, "Cy") == {"sheep": 1}
    state = island()
    state = do(state, f"play:{give_card(state, 'Ann', 'year of plenty')}", "year of plenty:ore", "year of plenty:wood")
    assert (qatan.holding(state, "Ann"), state.vars["doing"]) == ({"ore": 1, "wood": 1}, "main")
    state = island()
    edges, corners = path(3)
    state.vars["roads"]["Ann"], state.vars["settlements"]["Ann"] = edges[:1], [corners[0]]
    state = do(state, f"play:{give_card(state, 'Ann', 'road building')}", f"road:{edges[1]}", f"road:{edges[2]}")
    assert (state.vars["roads"]["Ann"], state.vars["doing"]) == (edges, "main")


def test_largest_army():
    state = island()
    state.vars["knights"] = {"Ann": 2, "Ben": 3, "Cy": 0}
    state.vars["largest_army"] = "Ben"
    state = tap(do(state, f"play:{give_card(state, 'Ann', 'knight')}"), "Ann", "robber:")
    assert state.vars["largest_army"] == "Ben"  # only level
    state.vars["played_card"] = False
    state = do(state, f"play:{give_card(state, 'Ann', 'knight')}")
    assert state.vars["largest_army"] == "Ann"


def test_hidden_points_win_but_stay_hidden():
    state = island(turn="Ben")
    state.vars["cities"]["Ann"], state.vars["settlements"]["Ann"] = [0, 10, 20, 30], [40]
    give_card(state, "Ann", "victory point")
    assert qatan.status(state)["scores"]["Ann"] == 9 and qatan.winners(state) is None  # it isn't Ann's turn
    state.vars["turn"] = "Ann"
    assert (qatan.winners(state), qatan.status(state)["scores"]["Ann"]) == (["Ann"], 10)


@pytest.mark.parametrize("seed", range(6))
def test_sensible_players_finish_a_game(seed):
    """Players who build when they can, to check whole games behave."""
    players = PLAYERS[: 2 + seed % 2] + (["Di"] if seed % 3 == 0 else [])
    state = new_game(qatan, players, seed)
    wanted = ["city", "settlement", "build:city", "build:settlement", "play", "buy", "accept", "steal", "bank gets", "road", "build:road", "roll", "open:bank", "bank gives"]

    def eagerness(move):
        return next((i for i, start in enumerate(wanted) if move.id.startswith(start)), len(wanted))

    def worth(corner):
        """How often a corner's tiles come up."""
        numbers = [state.vars["numbers"][t] for t in qatan.TILES_TOUCHING[corner]]
        return sum(6 - abs(7 - n) for n in numbers if n)

    for step in range(4000):
        if qatan.winners(state) is not None:
            break
        player = next(p for p in players if legal_moves(qatan, state, p))
        choices = [m for m in legal_moves(qatan, state, player) if m.id != "open:offer"]
        best = min(map(eagerness, choices))
        choices = [m for m in choices if eagerness(m) == best]
        first = state.vars["doing"] == "first settlement"
        move = max(choices, key=lambda m: worth(m.data["spot"])) if first else choices[step * 7 % len(choices)]
        apply_move(qatan, state, player, move.id)
        assert sum(len(z.pieces) for name, z in state.zones.items() if name.startswith(("bank", "hand"))) == 95
        for p in players:
            assert len(state.vars["roads"][p]) <= 15 and len(state.vars["settlements"][p]) <= 5 and len(state.vars["cities"][p]) <= 4
    assert qatan.winners(state) and qatan.points(state, qatan.winners(state)[0]) >= 10
