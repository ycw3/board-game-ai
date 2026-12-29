"""Settle an island: gather resources, build, and trade. First to 10 points wins."""

from collections import Counter
from html import escape
from math import atan2, cos, radians, sin, sqrt

from table.engine import Move, Piece, State, Zone

NAME = "Qatan"
MIN_PLAYERS = 2
MAX_PLAYERS = 4
RULES = [
    "First to 10 points on their own turn wins. A settlement is 1 point and a city is 2.",
    "Everyone starts with two settlements and two roads. The second settlement earns its first resources.",
    "On your turn, roll, then trade and build. Settlements beside the number rolled earn 1 resource, and cities earn 2.",
    "Road: wood, brick. Settlement: wood, brick, sheep, wheat. City: 2 wheat, 3 ore. Card: sheep, wheat, ore.",
    "Settlements must be at least two roads apart.",
    "On a 7, hands over 7 cards lose half. The roller moves the robber, which blocks a tile, and steals a card there.",
    "Trade with players, or with the bank at 4 for 1. Ports make that 3 or 2 for 1.",
    "Play one card a turn, but not one you just bought. Victory points stay hidden until you win.",
    "The longest road (5 or more) and the largest army (3 or more knights) are worth 2 points each.",
    "Best with 3 or 4 players. After 60 rounds, whoever has the most points wins.",
]

WIN = 10
MOST_ROUNDS = 60  # far longer than real games, but it means every game ends
MOST_IN_A_TRADE = 4  # of each side
RESOURCES = {  # color and symbol
    "wood": ("#2f6b3a", "🌲"),
    "brick": ("#b5502c", "🧱"),
    "sheep": ("#8fbf4d", "🐑"),
    "wheat": ("#e0ad2e", "🌾"),
    "ore": ("#75828f", "🪨"),
}
COSTS = {
    "road": {"wood": 1, "brick": 1},
    "settlement": {"wood": 1, "brick": 1, "sheep": 1, "wheat": 1},
    "city": {"wheat": 2, "ore": 3},
    "card": {"sheep": 1, "wheat": 1, "ore": 1},
}
SUPPLY = {"road": 15, "settlement": 5, "city": 4}
CARDS = {  # how many, symbol, what it says
    "knight": (14, "⚔️", "move the robber"),
    "victory point": (5, "⭐", "worth 1 point"),
    "road building": (2, "🛣️", "2 free roads"),
    "year of plenty": (2, "🎁", "take any 2"),
    "monopoly": (2, "💰", "take all of one kind"),
}
TILES = ["wood"] * 4 + ["brick"] * 3 + ["sheep"] * 4 + ["wheat"] * 4 + ["ore"] * 3 + ["desert"]
NUMBERS = [2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 10, 11, 11, 12]
PORTS = ["any"] * 4 + list(RESOURCES)
PLAYER_COLORS = ["#d3322d", "#2f6fd0", "#f08a24", "#f4f1e6"]


# ---- The shape of the island ----
#
# Tiles, corners and edges are numbered. Corners are where settlements go and edges
# are where roads go. These lists never change, so they're worked out once.

WIDTH, HEIGHT, LEFT = 716, 650, 442  # the picture of the island on the big screen
SIDE = 72  # the length of one side of a tile


def _lay_out():
    tiles, corners, edges = [], [], []
    for r in range(-2, 3):
        for q in range(-2, 3):
            if abs(q + r) <= 2:
                tiles.append((WIDTH / 2 + SIDE * sqrt(3) * (q + r / 2), HEIGHT / 2 + SIDE * 1.5 * r))
    tile_corners = []
    for x, y in tiles:
        around = []
        for angle in range(-90, 270, 60):
            point = (round(x + SIDE * cos(radians(angle)), 1), round(y + SIDE * sin(radians(angle)), 1))
            same = next((i for i, c in enumerate(corners) if abs(c[0] - point[0]) < 2 and abs(c[1] - point[1]) < 2), None)
            if same is None:
                corners.append(point)
            around.append(len(corners) - 1 if same is None else same)
        tile_corners.append(around)
        for a, b in zip(around, around[1:] + around[:1]):
            if (min(a, b), max(a, b)) not in edges:
                edges.append((min(a, b), max(a, b)))
    return tiles, corners, edges, tile_corners


TILE_AT, CORNER_AT, EDGES, TILE_CORNERS = _lay_out()
EDGES_OF = [[e for e, ends in enumerate(EDGES) if corner in ends] for corner in range(len(CORNER_AT))]
NEXT_TO = [[a if b == corner else b for a, b in (EDGES[e] for e in EDGES_OF[corner])] for corner in range(len(CORNER_AT))]
TILES_TOUCHING = [[t for t, around in enumerate(TILE_CORNERS) if corner in around] for corner in range(len(CORNER_AT))]


def middle(edge: int) -> tuple[float, float]:
    (ax, ay), (bx, by) = (CORNER_AT[c] for c in EDGES[edge])
    return (ax + bx) / 2, (ay + by) / 2


def _port_edges() -> list[int]:
    """Nine edges spread around the coast, never sharing a corner."""
    coast = [e for e, (a, b) in enumerate(EDGES) if len(set(TILES_TOUCHING[a]) & set(TILES_TOUCHING[b])) == 1]
    coast.sort(key=lambda e: atan2(middle(e)[1] - HEIGHT / 2, middle(e)[0] - WIDTH / 2))
    return [coast[i] for i in (0, 3, 7, 10, 13, 17, 20, 23, 27)]


PORT_EDGES = _port_edges()


def spot(point: tuple[float, float], size: float) -> list[float]:
    """The part of the big screen to tap for something at this point of the island."""
    return [LEFT + point[0] - size / 2, point[1] - size / 2, size, size]


# ---- Cards ----


def hand(player: str) -> str:
    return f"hand:{player}"


def cards(player: str) -> str:
    return f"cards:{player}"


def bank(resource: str) -> str:
    return f"bank:{resource}"


def holding(state: State, player: str) -> Counter:
    return Counter(card.data["resource"] for card in state.zones[hand(player)].pieces)


def can_pay(state: State, player: str, amounts: dict) -> bool:
    have = holding(state, player)
    return all(have[resource] >= n for resource, n in amounts.items())


def pay(state: State, player: str, amounts: dict, to: str | None = None) -> None:
    """Hand over resources to another player, or to the bank."""
    for resource, n in amounts.items():
        for _ in range(n):
            card = next(c for c in state.zones[hand(player)].pieces if c.data["resource"] == resource)
            state.move(hand(player), hand(to) if to else bank(resource), card.id)
    if to:
        sort_hand(state, to)


def gain(state: State, player: str, amounts: dict) -> dict:
    """Take resources from the bank, as far as they last. Returns what was taken."""
    taken = {resource: sum(bool(state.move(bank(resource), hand(player))) for _ in range(n)) for resource, n in amounts.items()}
    sort_hand(state, player)
    return {resource: n for resource, n in taken.items() if n}


def sort_hand(state: State, player: str) -> None:
    order = list(RESOURCES)
    state.zones[hand(player)].pieces.sort(key=lambda card: order.index(card.data["resource"]))


def plural(count: int, thing: str) -> str:
    return f"{count} {thing}{'' if count == 1 else 's'}"


def words(amounts: dict) -> str:
    return ", ".join(f"{n} {resource}" for resource, n in amounts.items() if n)


# ---- The state of the island ----


def owner_of(state: State, corner: int) -> str | None:
    return next((p for p in state.players if corner in state.vars["settlements"][p] or corner in state.vars["cities"][p]), None)


def road_owner(state: State, edge: int) -> str | None:
    return next((p for p in state.players if edge in state.vars["roads"][p]), None)


def road_spots(state: State, player: str) -> list[int]:
    if len(state.vars["roads"][player]) >= SUPPLY["road"]:
        return []

    def connects(corner: int) -> bool:
        owner = owner_of(state, corner)
        if owner:
            return owner == player  # you can't build on through someone else's settlement
        return any(e in state.vars["roads"][player] for e in EDGES_OF[corner])

    return [e for e, ends in enumerate(EDGES) if road_owner(state, e) is None and any(map(connects, ends))]


def open_corners(state: State) -> list[int]:
    """Corners with nothing on them or next to them."""
    return [c for c in range(len(CORNER_AT)) if not any(owner_of(state, near) for near in [c, *NEXT_TO[c]])]


def settlement_spots(state: State, player: str) -> list[int]:
    if len(state.vars["settlements"][player]) >= SUPPLY["settlement"]:
        return []
    return [c for c in open_corners(state) if any(e in state.vars["roads"][player] for e in EDGES_OF[c])]


def city_spots(state: State, player: str) -> list[int]:
    return state.vars["settlements"][player] if len(state.vars["cities"][player]) < SUPPLY["city"] else []


SPOTS = {"road": road_spots, "settlement": settlement_spots, "city": city_spots}


def bank_rate(state: State, player: str, resource: str) -> int:
    """How many of a resource the bank wants for one of something else."""
    ports = {kind for kind, edge in zip(state.vars["ports"], PORT_EDGES) if any(owner_of(state, c) == player for c in EDGES[edge])}
    return 2 if resource in ports else 3 if "any" in ports else 4


def road_length(state: State, player: str) -> int:
    """The longest stretch of road without using any piece twice."""
    mine = set(state.vars["roads"][player])

    def walk(corner: int, used: frozenset) -> int:
        best = 0
        for edge in EDGES_OF[corner]:
            if edge in mine and edge not in used:
                far = sum(EDGES[edge]) - corner
                blocked = owner_of(state, far) not in (None, player)
                best = max(best, 1 if blocked else 1 + walk(far, used | {edge}))
        return best

    return max((walk(corner, frozenset()) for edge in mine for corner in EDGES[edge]), default=0)


def update_longest_road(state: State) -> None:
    """The holder keeps the bonus on a tie. If they lose it to a tie between others, nobody has it."""
    lengths = state.vars["road_length"] = {p: road_length(state, p) for p in state.players}
    best = max(lengths.values())
    leaders = [p for p in state.players if lengths[p] == best]
    if best < 5:
        state.vars["longest_road"] = None
    elif state.vars["longest_road"] not in leaders:
        state.vars["longest_road"] = leaders[0] if len(leaders) == 1 else None


def public_points(state: State, player: str) -> int:
    v = state.vars
    return len(v["settlements"][player]) + 2 * len(v["cities"][player]) + 2 * (v["longest_road"] == player) + 2 * (v["largest_army"] == player)


def points(state: State, player: str) -> int:
    """Including hidden victory point cards."""
    return public_points(state, player) + sum(c.data["kind"] == "victory point" for c in state.zones[cards(player)].pieces)


# ---- Setting up ----


def setup(state: State) -> None:
    number = 0
    for resource, (color, symbol) in RESOURCES.items():
        state.zones[bank(resource)] = Zone()
        for _ in range(19):
            state.zones[bank(resource)].pieces.append(
                Piece(f"r{number}", label=resource, text=symbol, sub=resource, fill=color, ink="#ffffff", data={"resource": resource})
            )
            number += 1
    deck = [(kind, symbol, note) for kind, (count, symbol, note) in CARDS.items() for _ in range(count)]
    state.zones["deck"] = Zone(see="none", pieces=[
        Piece(f"d{i}", label=f"{kind}: {note}", text=symbol, sub=kind, fill="#5b3f8c", ink="#ffffff", data={"kind": kind}) for i, (kind, symbol, note) in enumerate(deck)
    ])  # fmt: skip
    state.zones["played"] = Zone()
    state.shuffle("deck")
    for player in state.players:
        state.zones[hand(player)] = Zone(see="owner", owner=player, label="Resources")
        state.zones[cards(player)] = Zone(see="owner", owner=player, label="Development cards")

    tiles, numbers, ports = random_island(state.rng())
    order = state.players + state.players[::-1]
    state.vars = {
        "turn": order[0],
        "doing": "first settlement",  # what the player whose turn it is has to do now
        "still_to_place": order[1:],
        "last_corner": None,
        "tiles": tiles,
        "numbers": numbers,
        "ports": ports,
        "robber": tiles.index("desert"),
        "settlements": {p: [] for p in state.players},
        "cities": {p: [] for p in state.players},
        "roads": {p: [] for p in state.players},
        "road_length": {p: 0 for p in state.players},
        "knights": {p: 0 for p in state.players},
        "longest_road": None,
        "largest_army": None,
        "rounds": 0,
        "dice": None,  # None until the player has rolled
        "played_card": False,
        "discards": {},  # how many cards each player still has to discard
        "victims": [],
        "free_roads": 0,
        "free_resources": 0,
        "give": {},  # the trade being put together
        "want": {},
        "refused": [],
        "bank_gives_for": None,
    }
    state.secret["bought"] = []  # cards bought this turn, which can't be played yet
    state.art["island"] = picture(island_drawing(state))
    redraw(state)


def random_island(rng) -> tuple[list[str], list[int], list[str]]:
    tiles, numbers, ports = TILES[:], NUMBERS[:], PORTS[:]
    rng.shuffle(tiles)
    rng.shuffle(ports)
    neighbors = [(a, b) for a in range(19) for b in range(a) if len(set(TILE_CORNERS[a]) & set(TILE_CORNERS[b])) == 2]
    while True:  # until no 6 or 8 is next to another
        rng.shuffle(numbers)
        placed = iter(numbers)
        on_tiles = [0 if tile == "desert" else next(placed) for tile in tiles]
        if not any(on_tiles[a] in (6, 8) and on_tiles[b] in (6, 8) for a, b in neighbors):
            return tiles, on_tiles, ports


# ---- What a player may do ----


def moves(state: State, player: str) -> list[Move]:
    v = state.vars
    doing = v["doing"]
    mine = state.zones[hand(player)].pieces

    # The only times someone may act when it isn't their turn.
    if doing == "discard":
        return [Move(f"discard:{c.id}", f"Discard {c.label}", piece=c.id) for c in mine] if player in v["discards"] else []
    if doing == "answer" and player != v["turn"]:
        if player in v["refused"]:
            return []
        accept = Move("accept", f"Give {words(v['want'])}, get {words(v['give'])}")
        return ([accept] if can_pay(state, player, v["want"]) else []) + [Move("refuse", "No thanks")]

    if player != v["turn"]:
        return []
    back = Move("back", "Never mind")
    match doing:
        case "first settlement":
            return [Move(f"first settlement:{c}", "Settlement here", data={"spot": c}, target=spot(CORNER_AT[c], 58)) for c in open_corners(state)]
        case "first road":
            free = [e for e in EDGES_OF[v["last_corner"]] if road_owner(state, e) is None]
            places = [Move(f"first road:{e}", "Road here", data={"spot": e}, target=spot(middle(e), 50)) for e in free]
            return places + [Move("take back", "Move the settlement")]
        case "roll":
            return [Move("roll", "Roll the dice"), *card_moves(state, player)]
        case "main":
            return main_moves(state, player)
        case "road":
            places = [Move(f"road:{e}", "Road here", data={"spot": e}, target=spot(middle(e), 50)) for e in road_spots(state, player)]
            return places + [Move("back", "Stop building roads") if v["free_roads"] else back]
        case "settlement" | "city":
            return [Move(f"{doing}:{c}", f"{doing.capitalize()} here", data={"spot": c}, target=spot(CORNER_AT[c], 58)) for c in SPOTS[doing](state, player)] + [back]
        case "robber":
            return [Move(f"robber:{t}", "Robber here", data={"spot": t}, target=spot(TILE_AT[t], 96)) for t in range(19) if t != v["robber"]]
        case "steal":
            return [Move(f"steal:{p}", f"Steal from {p}", data={"from": p}, fill=color_of(state, p)) for p in v["victims"]]
        case "offer":
            return offer_moves(state, player)
        case "answer":
            return [Move("back", "Take back the offer")]
        case "bank gives":
            return [resource_move("bank gives", "Give", r, bank_rate(state, player, r)) for r in tradable(state, player)] + [back]
        case "bank gets":
            return [resource_move("bank gets", "Get", r) for r in in_bank(state) if r != v["bank_gives_for"]] + [back]
        case "year of plenty":
            return [resource_move("year of plenty", "Take", r) for r in in_bank(state)]
        case "monopoly":
            return [resource_move("monopoly", "Take all the", r) for r in RESOURCES]


def resource_move(action: str, verb: str, resource: str, count: int | None = None) -> Move:
    label = f"{verb} {count} {resource}" if count else f"{verb} {resource}"
    return Move(f"{action}:{resource}", label, fill=RESOURCES[resource][0], data={"resource": resource})


def in_bank(state: State) -> list[str]:
    return [r for r in RESOURCES if state.zones[bank(r)].pieces]


def tradable(state: State, player: str) -> list[str]:
    have = holding(state, player)
    return [r for r in RESOURCES if have[r] >= bank_rate(state, player, r) and any(other != r for other in in_bank(state))]


def main_moves(state: State, player: str) -> list[Move]:
    options = []
    for thing, article in (("road", "a"), ("settlement", "a"), ("city", "a")):
        if can_pay(state, player, COSTS[thing]) and SPOTS[thing](state, player):
            options.append(Move(f"build:{thing}", f"Build {article} {thing}", data={"thing": thing}))
    if can_pay(state, player, COSTS["card"]) and state.zones["deck"].pieces:
        options.append(Move("buy", "Buy a card"))
    if state.zones[hand(player)].pieces:
        options.append(Move("open:offer", "Trade", data={"doing": "offer"}))
    if tradable(state, player):
        options.append(Move("open:bank gives", "Bank trade", data={"doing": "bank gives"}))
    return options + card_moves(state, player) + [Move("end", "End turn")]


def card_moves(state: State, player: str) -> list[Move]:
    """Development cards that can be played now, by tapping them."""
    if state.vars["played_card"]:
        return []
    playable = {
        "knight": True,
        "victory point": False,
        "road building": bool(road_spots(state, player)),
        "year of plenty": bool(in_bank(state)),
        "monopoly": True,
    }
    ready = [c for c in state.zones[cards(player)].pieces if c.id not in state.secret["bought"] and playable[c.data["kind"]]]
    return [Move(f"play:{c.id}", f"Play {c.data['kind']}", piece=c.id) for c in ready]


def offer_moves(state: State, player: str) -> list[Move]:
    """Tap cards to give them, use buttons to ask for something, then send the offer."""
    give, want = Counter(state.vars["give"]), Counter(state.vars["want"])
    have = holding(state, player)
    options = []
    if sum(give.values()) < MOST_IN_A_TRADE:
        for card in state.zones[hand(player)].pieces:
            resource = card.data["resource"]
            if give[resource] < have[resource] and not want[resource]:
                options.append(Move(f"give:{card.id}", f"Offer {resource}", piece=card.id, data={"resource": resource}))
    if sum(want.values()) < MOST_IN_A_TRADE:
        options += [resource_move("want", "Want", r) for r in RESOURCES if not give[r]]
    if give and want:
        options.append(Move("send", "Send offer"))
    return options + [Move("back", "Never mind")]


# ---- Carrying out a move ----


def apply(state: State, player: str, move: Move) -> None:
    v = state.vars
    action = move.id.split(":")[0]
    match action:
        case "first settlement":
            place_first_settlement(state, player, move.data["spot"])
        case "take back":
            take_back_settlement(state, player)
        case "first road":
            v["roads"][player].append(move.data["spot"])
            update_longest_road(state)
            state.say(f"{player} places a road")
            if v["still_to_place"]:
                v["turn"], v["doing"] = v["still_to_place"].pop(0), "first settlement"
            else:
                v["turn"], v["doing"] = state.players[0], "roll"
        case "roll":
            roll(state, player)
        case "build":
            v["doing"] = move.data["thing"]
        case "open":
            v["doing"], v["give"], v["want"] = move.data["doing"], {}, {}
        case "road" | "settlement" | "city":
            build(state, player, action, move.data["spot"])
        case "buy":
            pay(state, player, COSTS["card"])
            state.secret["bought"].append(state.move("deck", cards(player)).id)
            state.say(f"{player} buys a development card")
        case "play":
            play_card(state, player, move.piece)
        case "discard":
            discard(state, player, move.piece)
        case "robber":
            move_robber(state, player, move.data["spot"])
        case "steal":
            steal(state, player, move.data["from"])
        case "give" | "want":
            resource = move.data["resource"]
            v[action][resource] = v[action].get(resource, 0) + 1
        case "send":
            v["doing"], v["refused"] = "answer", []
            state.say(f"{player} offers {words(v['give'])} for {words(v['want'])}")
        case "accept":
            pay(state, v["turn"], v["give"], to=player)
            pay(state, player, v["want"], to=v["turn"])
            state.say(f"{player} trades {words(v['want'])} for {words(v['give'])} with {v['turn']}")
            v["doing"] = "main"
        case "refuse":
            v["refused"].append(player)
            if len(v["refused"]) == len(state.players) - 1:
                state.say(f"Nobody takes {v['turn']}’s offer")
                v["doing"] = "main"
        case "bank gives":
            v["bank_gives_for"], v["doing"] = move.data["resource"], "bank gets"
        case "bank gets":
            paid = {v["bank_gives_for"]: bank_rate(state, player, v["bank_gives_for"])}
            pay(state, player, paid)
            gain(state, player, {move.data["resource"]: 1})
            state.say(f"{player} trades {words(paid)} for 1 {move.data['resource']} with the bank")
            v["doing"] = "main"
        case "year of plenty":
            gain(state, player, {move.data["resource"]: 1})
            state.say(f"{player} takes 1 {move.data['resource']}")
            v["free_resources"] -= 1
            if not v["free_resources"] or not in_bank(state):
                carry_on(state)
        case "monopoly":
            monopoly(state, player, move.data["resource"])
        case "back":
            v["free_roads"] = 0
            carry_on(state)
        case "end":
            end_turn(state)
    redraw(state)


def carry_on(state: State) -> None:
    """Go back to the turn after finishing something. A card can be played before rolling."""
    state.vars["doing"] = "main" if state.vars["dice"] else "roll"


def end_turn(state: State) -> None:
    v = state.vars
    v["turn"] = state.players[(state.players.index(v["turn"]) + 1) % len(state.players)]
    v["doing"], v["dice"], v["played_card"] = "roll", None, False
    v["rounds"] += v["turn"] == state.players[0]
    state.secret["bought"] = []


def place_first_settlement(state: State, player: str, corner: int) -> None:
    v = state.vars
    v["settlements"][player].append(corner)
    v["last_corner"], v["doing"] = corner, "first road"
    state.say(f"{player} places a settlement")
    if len(v["settlements"][player]) == 2:
        earned = Counter(v["tiles"][t] for t in TILES_TOUCHING[corner] if v["tiles"][t] != "desert")
        state.say(f"{player} starts with {words(gain(state, player, earned)) or 'nothing'}")


def take_back_settlement(state: State, player: str) -> None:
    """For a mis-tap: undo placing a starting settlement, along with anything it earned."""
    state.vars["settlements"][player].pop()
    pay(state, player, holding(state, player))
    state.vars["last_corner"], state.vars["doing"] = None, "first settlement"
    state.say(f"{player} moves that settlement")


def roll(state: State, player: str) -> None:
    rng = state.rng()
    dice = state.vars["dice"] = [rng.randint(1, 6), rng.randint(1, 6)]
    total = sum(dice)
    if total != 7:
        state.say(f"{player} rolls {total}. {produce(state, total)}")
        state.vars["doing"] = "main"
        return
    state.say(f"{player} rolls 7. The robber strikes!")
    hands = {p: len(state.zones[hand(p)].pieces) for p in state.players}
    state.vars["discards"] = {p: n // 2 for p, n in hands.items() if n > 7}
    state.vars["doing"] = "discard" if state.vars["discards"] else "robber"


def produce(state: State, number: int) -> str:
    """Give out resources for a roll. Returns who got what."""
    v = state.vars
    earned = {p: Counter() for p in state.players}
    for tile, on_tile in enumerate(v["numbers"]):
        if on_tile == number and tile != v["robber"]:
            for corner in TILE_CORNERS[tile]:
                if owner := owner_of(state, corner):
                    earned[owner][v["tiles"][tile]] += 2 if corner in v["cities"][owner] else 1
    for resource in RESOURCES:
        owed = [p for p in state.players if earned[p][resource]]
        short = sum(earned[p][resource] for p in owed) > len(state.zones[bank(resource)].pieces)
        if short and len(owed) > 1:  # not enough to go round, so nobody gets any
            for p in owed:
                del earned[p][resource]
    got = [f"{p} gets {words(taken)}" for p in state.players if (taken := gain(state, p, earned[p]))]
    return ". ".join(got) or "Nobody gets anything"


def build(state: State, player: str, thing: str, place: int) -> None:
    v = state.vars
    if thing == "road" and v["free_roads"]:
        v["free_roads"] -= 1
    else:
        pay(state, player, COSTS[thing])
    if thing == "city":
        v["settlements"][player].remove(place)
        v["cities"][player].append(place)
    else:
        v["roads" if thing == "road" else "settlements"][player].append(place)
    state.say(f"{player} builds a {thing}")

    holder = v["longest_road"]
    update_longest_road(state)  # a settlement can break someone else's road, too
    if v["longest_road"] not in (holder, None):
        state.say(f"{v['longest_road']} now has the longest road")
    if not (v["free_roads"] and road_spots(state, player)):
        v["free_roads"] = 0
        carry_on(state)


def play_card(state: State, player: str, card_id: str) -> None:
    v = state.vars
    kind = state.move(cards(player), "played", card_id).data["kind"]
    v["played_card"] = True
    state.say(f"{player} plays {kind}")
    if kind == "knight":
        v["knights"][player] += 1
        most = max(n for p, n in v["knights"].items() if p != player)
        if v["knights"][player] >= 3 and v["knights"][player] > most and v["largest_army"] != player:
            v["largest_army"] = player
            state.say(f"{player} now has the largest army")
        v["doing"] = "robber"
    elif kind == "road building":
        v["free_roads"], v["doing"] = 2, "road"
    else:
        v["free_resources"], v["doing"] = 2, kind


def discard(state: State, player: str, card_id: str) -> None:
    v = state.vars
    card = state.zones[hand(player)].find(card_id)
    state.move(hand(player), bank(card.data["resource"]), card_id)
    v["discards"][player] -= 1
    if not v["discards"][player]:
        del v["discards"][player]
        state.say(f"{player} has discarded")
    if not v["discards"]:
        v["doing"] = "robber"


def move_robber(state: State, player: str, tile: int) -> None:
    v = state.vars
    v["robber"] = tile
    state.say(f"{player} moves the robber")
    there = {owner_of(state, corner) for corner in TILE_CORNERS[tile]}
    v["victims"] = [p for p in state.players if p in there and p != player and state.zones[hand(p)].pieces]
    if v["victims"]:
        v["doing"] = "steal"
    else:
        carry_on(state)


def steal(state: State, player: str, victim: str) -> None:
    card = state.rng().choice(state.zones[hand(victim)].pieces)
    state.move(hand(victim), hand(player), card.id)
    sort_hand(state, player)
    state.say(f"{player} steals a card from {victim}")
    carry_on(state)


def monopoly(state: State, player: str, resource: str) -> None:
    total = 0
    for other in state.players:
        if other != player:
            count = holding(state, other)[resource]
            pay(state, other, {resource: count}, to=player)
            total += count
    state.say(f"{player} takes everyone’s {resource}: {total} in all")
    carry_on(state)


# ---- Winning, and what everyone can see ----


def winners(state: State) -> list[str] | None:
    player = state.vars["turn"]
    if points(state, player) >= WIN:
        return [player]
    if state.vars["rounds"] >= MOST_ROUNDS:
        best = max(points(state, p) for p in state.players)
        return [p for p in state.players if points(state, p) == best]
    return None


def color_of(state: State, player: str) -> str:
    return PLAYER_COLORS[state.players.index(player)]


def status(state: State) -> dict:
    v = state.vars
    player = v["turn"]
    if won := winners(state):
        return {"text": f"{' and '.join(won)}: {points(state, won[0])} points", "fill": color_of(state, player), "scores": {p: points(state, p) for p in state.players}}
    match v["doing"]:
        case "first settlement" | "first road":
            text = f"{player} places a {v['doing'].split()[1]}"
        case "roll":
            text = f"{player} to roll"
        case "discard":
            text = "Discard " + ", ".join(f"{n} ({p})" for p, n in v["discards"].items())
        case "robber" | "steal":
            text = f"{player} moves the robber"
        case "offer":
            text = f"Giving {words(v['give']) or 'nothing yet'} for {words(v['want']) or 'nothing yet'}"
        case "answer":
            text = f"{player} offers {words(v['give'])} for {words(v['want'])}"
        case _:
            text = f"Rolled {sum(v['dice'])} ({v['dice'][0]} + {v['dice'][1]})" if v["dice"] else f"{player}’s turn"
    return {"text": text, "fill": color_of(state, player), "scores": {p: public_points(state, p) for p in state.players}}


# ---- Pictures ----

GROUND = {"wood": "#3c7d47", "brick": "#c0643b", "sheep": "#a5cf62", "wheat": "#eac04b", "ore": "#8c98a4", "desert": "#dcc794"}
SCENERY = {  # drawn above each tile's number, around the point 0, 0
    "wood": '<g fill="#1f4f2a"><path d="M-22 12L-11-14L0 12zM-4 12L8-20L20 12z"/></g>',
    "brick": '<g fill="#8b3c1d"><path d="M-22 2h18v9h-18zM-1 2h18v9H-1zM-12-10H6v9h-18z"/></g>',
    "sheep": '<ellipse rx="16" ry="10" fill="#fff"/><circle cx="16" cy="-4" r="6" fill="#3b3b3b"/><path d="M-8 8v8M8 8v8" stroke="#3b3b3b" stroke-width="3"/>',
    "wheat": '<g stroke="#a06f0c" stroke-width="4" stroke-linecap="round"><path d="M-14 12V-10M0 12V-16M14 12V-10M-14-2l-6-6M-14-2l6-6M0-8l-6-6M0-8l6-6M14-2l-6-6M14-2l6-6"/></g>',
    "ore": '<path d="M-26 12L-8-16L4 2L12-8L26 12z" fill="#5a6672"/><path d="M-8-16l-6 9l6 3l5-2z" fill="#fff"/>',
    "desert": '<path d="M0 14V-14M0 4h-10V-6M0 0h10v-8" fill="none" stroke="#5f8a45" stroke-width="6" stroke-linecap="round"/>',
}


def picture(drawing: str) -> dict:
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" font-family="system-ui,sans-serif">{drawing}</svg>'
    return {"svg": svg, "x": LEFT, "y": 0, "w": WIDTH, "h": HEIGHT}


def island_drawing(state: State) -> str:
    """Everything that stays the same for the whole game."""
    parts = [f'<rect width="{WIDTH}" height="{HEIGHT}" rx="24" fill="#2c7fa8"/>']
    for kind, edge in zip(state.vars["ports"], PORT_EDGES):
        x, y = middle(edge)
        distance = sqrt((x - WIDTH / 2) ** 2 + (y - HEIGHT / 2) ** 2)
        px, py = x + (x - WIDTH / 2) / distance * 35, y + (y - HEIGHT / 2) / distance * 35
        for corner in EDGES[edge]:
            cx, cy = CORNER_AT[corner]
            parts.append(f'<path d="M{px:.0f} {py:.0f}L{cx} {cy}" stroke="#e9d9b0" stroke-width="5"/>')
        fill, ink = ("#f7f1df", "#1d1a16") if kind == "any" else (RESOURCES[kind][0], "#fff")
        parts.append(f'<circle cx="{px:.0f}" cy="{py:.0f}" r="19" fill="{fill}" stroke="#e9d9b0" stroke-width="3"/>')
        parts.append(f'<text x="{px:.0f}" y="{py + 5:.0f}" font-size="15" font-weight="700" fill="{ink}" text-anchor="middle">{"3:1" if kind == "any" else "2:1"}</text>')
    for tile, kind in enumerate(state.vars["tiles"]):
        x, y = TILE_AT[tile]
        outline = " ".join(f"{CORNER_AT[c][0]},{CORNER_AT[c][1]}" for c in TILE_CORNERS[tile])
        parts.append(f'<polygon points="{outline}" fill="{GROUND[kind]}" stroke="#f0dfb4" stroke-width="5" stroke-linejoin="round"/>')
        parts.append(f'<g transform="translate({x:.0f} {y - 28:.0f})">{SCENERY[kind]}</g>')
    return "".join(parts)


def redraw(state: State) -> None:
    """Numbers, roads, buildings, the robber, and a summary of each player in the corners."""
    v = state.vars
    rolled = sum(v["dice"]) if v["dice"] else None
    parts = []
    for tile, number in enumerate(v["numbers"]):
        x, y = TILE_AT[tile]
        if number:
            ring = ' stroke="#ffcf33" stroke-width="6"' if number == rolled and tile != v["robber"] else ""
            ink = "#c22020" if number in (6, 8) else "#1d1a16"
            parts.append(f'<circle cx="{x:.0f}" cy="{y + 18:.0f}" r="20" fill="#fbf4e0"{ring}/>')
            parts.append(f'<text x="{x:.0f}" y="{y + 26:.0f}" font-size="23" font-weight="700" fill="{ink}" text-anchor="middle">{number}</text>')
        if tile == v["robber"]:
            parts.append(f'<g transform="translate({x:.0f} {y + 14:.0f})" fill="#17181c" stroke="#fff" stroke-width="2.5"><path d="M-17 24q0-34 17-34t17 34z"/><circle cy="-16" r="12"/></g>')
    for player in state.players:
        color = color_of(state, player)
        for edge in v["roads"][player]:
            (ax, ay), (bx, by) = (CORNER_AT[c] for c in EDGES[edge])
            # Stop short of the corners, so buildings stay clear.
            ax, ay, bx, by = ax + (bx - ax) * 0.17, ay + (by - ay) * 0.17, bx + (ax - bx) * 0.17, by + (ay - by) * 0.17
            line = f"M{ax:.0f} {ay:.0f}L{bx:.0f} {by:.0f}"
            parts.append(f'<path d="{line}" stroke="#1d1a16" stroke-width="15" stroke-linecap="round"/><path d="{line}" stroke="{color}" stroke-width="10" stroke-linecap="round"/>')
        for corner in v["settlements"][player]:
            parts.append(building(corner, color, "M-14 13V-3L0-16L14-3V13z"))
        for corner in v["cities"][player]:
            parts.append(building(corner, color, "M-21 15V-7L-11-19L-1-7V-3H21V15z"))
    for seat, player in enumerate(state.players):
        parts.append(summary(state, player, seat))
    state.art["buildings"] = picture("".join(parts))


def building(corner: int, color: str, shape: str) -> str:
    x, y = CORNER_AT[corner]
    return f'<path transform="translate({x:.0f} {y:.0f})" d="{shape}" fill="{color}" stroke="#1d1a16" stroke-width="3.5" stroke-linejoin="round"/>'


def summary(state: State, player: str, seat: int) -> str:
    """A small card in one corner of the sea: what everyone may know about a player."""
    v = state.vars
    width, height = 124, 104
    x = 8 if seat in (0, 3) else WIDTH - width - 8
    y = 8 if seat < 2 else HEIGHT - height - 8
    size = min(19, 180 / len(player))
    lines = [
        plural(len(state.zones[hand(player)].pieces), "resource"),
        plural(len(state.zones[cards(player)].pieces), "dev card"),
        plural(v["knights"][player], "knight") + (" ★" if v["largest_army"] == player else ""),
        f"road of {v['road_length'][player]}{' ★' if v['longest_road'] == player else ''}",
    ]
    text = "".join(f'<text x="{x + 12}" y="{y + 43 + i * 17}" font-size="15" fill="#fff">{line}</text>' for i, line in enumerate(lines))
    return (
        f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="10" fill="#0d3448"/>'
        f'<rect x="{x}" y="{y}" width="{width}" height="27" rx="10" fill="{color_of(state, player)}"/>'
        f'<text x="{x + 12}" y="{y + 20}" font-size="{size:.0f}" font-weight="700" fill="{"#1d1a16" if seat > 1 else "#fff"}">{escape(player)}</text>{text}'
    )
