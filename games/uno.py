from table.engine import Move, Piece, State, Zone

NAME = "Uno"
MIN_PLAYERS = 2
MAX_PLAYERS = 10
RULES = [
    "Everyone starts with 7 cards. Play a card that matches the top card’s color, number or symbol.",
    "If you can’t or don’t want to play, draw one card. You may play that card straight away or keep it.",
    "+2 and wild +4 make the next player draw and lose their turn. They can’t be stacked.",
    "You can only play a wild +4 when you have no card of the current color.",
    "With two players, reverse works like skip.",
    "First to empty their hand wins. There’s no need to call “Uno”.",
]

COLORS = {"red": "#c8102e", "yellow": "#ffcf33", "green": "#237a3b", "blue": "#0b72c4"}
SYMBOLS = {"skip": "⊘", "reverse": "⇄", "wild": "Wild"}


def make_card(number: int, color: str, value: str) -> Piece:
    wild = color == "wild"
    return Piece(
        id=f"c{number}",
        label=("a wild" if value == "wild" else "a wild +4") if wild else f"{color} {value}",
        text=SYMBOLS.get(value, value),
        sub="any color" if wild else color,
        fill=COLORS.get(color, "#1d1a16"),
        ink="#1d1a16" if color == "yellow" else "#ffffff",
        data={"color": color, "value": value},
    )


def make_deck() -> list[Piece]:
    faces = []
    for color in COLORS:
        faces.append((color, "0"))
        for value in ["1", "2", "3", "4", "5", "6", "7", "8", "9", "skip", "reverse", "+2"]:
            faces += [(color, value)] * 2
    faces += [("wild", "wild"), ("wild", "+4")] * 4
    return [make_card(i, color, value) for i, (color, value) in enumerate(faces)]


def hand(player: str) -> str:
    return f"hand:{player}"


def top_card(state: State) -> Piece:
    return state.zones["discard"].pieces[-1]


def player_after(state: State, player: str, steps: int = 1) -> str:
    seat = state.players.index(player) + steps * state.vars["direction"]
    return state.players[seat % len(state.players)]


def end_turn(state: State, steps: int = 1) -> None:
    state.vars["turn"] = player_after(state, state.vars["turn"], steps)


def draw(state: State, player: str, count: int) -> int:
    """Draw up to `count` cards, reshuffling the discard pile if the deck runs out."""
    for drawn in range(count):
        if not state.zones["deck"].pieces:
            discard = state.zones["discard"].pieces
            state.zones["deck"].pieces, discard[:] = discard[:-1], discard[-1:]
            state.shuffle("deck")
        if state.move("deck", hand(player)) is None:
            return drawn
    return count


def setup(state: State) -> None:
    state.zones["deck"] = Zone(see="none", label="Deck", layout="stack", at=[450, 60, 330, 495], pieces=make_deck())
    state.zones["discard"] = Zone(label="Discard", layout="stack", at=[850, 60, 330, 495])
    state.shuffle("deck")
    for player in state.players:
        state.zones[hand(player)] = Zone(see="owner", owner=player, label="Your hand")
        for _ in range(7):
            state.move("deck", hand(player))
    state.move("deck", "discard")
    while not top_card(state).data["value"].isdigit():
        state.move("deck", "discard")
    state.vars = {"turn": state.players[0], "direction": 1, "color": top_card(state).data["color"]}
    state.secret["drew"] = None  # the id of a card just drawn, while its player decides whether to play it


def moves(state: State, player: str) -> list[Move]:
    if state.vars["turn"] != player:
        return []
    cards = state.zones[hand(player)].pieces
    color = state.vars["color"]
    has_color = any(c.data["color"] == color for c in cards)
    just_drew = [c for c in cards if c.id == state.secret["drew"]]
    options = []
    for card in just_drew or cards:
        value = card.data["value"]
        if card.data["color"] == "wild":
            if value == "+4" and has_color:
                continue
            for name, fill in COLORS.items():
                options.append(Move(f"{card.id}:{name}", f"Make it {name}", piece=card.id, fill=fill, data={"color": name}))
        elif card.data["color"] == color or value == top_card(state).data["value"]:
            options.append(Move(card.id, f"Play {card.label}", piece=card.id))
    options.append(Move("keep", "Keep it") if just_drew else Move("draw", "Draw a card"))
    return options


def apply(state: State, player: str, move: Move) -> None:
    if move.id == "draw":
        state.say(f"{player} draws a card")
        if draw(state, player, 1):
            state.secret["drew"] = state.zones[hand(player)].pieces[-1].id
        else:
            end_turn(state)
        return

    state.secret["drew"] = None
    if move.id == "keep":
        end_turn(state)
        return

    card = state.move(hand(player), "discard", move.piece)
    value = card.data["value"]
    picked = move.data.get("color")
    state.vars["color"] = picked or card.data["color"]
    state.say(f"{player} plays {card.label}" + (f" and picks {picked}" if picked else ""))

    if value == "reverse":
        state.vars["direction"] *= -1
        end_turn(state, 2 if len(state.players) == 2 else 1)
    elif value == "skip":
        end_turn(state, 2)
    elif value in ("+2", "+4"):
        victim = player_after(state, player)
        state.say(f"{victim} draws {draw(state, victim, int(value[1]))} and misses a turn")
        end_turn(state, 2)
    else:
        end_turn(state)


def winners(state: State) -> list[str] | None:
    done = [p for p in state.players if not state.zones[hand(p)].pieces]
    return done or None


def status(state: State) -> dict:
    return {"text": f"Color: {state.vars['color']}", "fill": COLORS[state.vars["color"]]}
