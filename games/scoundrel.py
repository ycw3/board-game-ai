"""Scoundrel, a solo card game by Zach Gage and Kurt Bieg (2011)."""

from table.engine import Move, Piece, State, Zone

NAME = "Scoundrel"
MIN_PLAYERS = 1
MAX_PLAYERS = 1
RULES = [
    "You start with 20 health, which is also the most you can have. Survive the whole dungeon to win.",
    "Each room has 4 cards. Deal with 3 of them, one at a time. The fourth stays for the next room.",
    "Monsters are spades and clubs, worth 2 to 14. Fight bare-handed and lose that much health, or use your weapon and lose only the difference.",
    "Weapons are diamonds. Taking one replaces the weapon you have.",
    "After a weapon kills a monster, it only works on monsters weaker than that one.",
    "Potions are hearts and restore health. Only the first potion in each room works.",
    "You can run from a room before dealing with any of it, but not from two rooms in a row. Its cards go to the bottom of the dungeon.",
    "If you survive, your score is your health, plus your last card if it was a potion that left you on 20. If you die, it’s minus the value of every monster left.",
]

FULL_HEALTH = 20
RANKS = {11: "J", 12: "Q", 13: "K", 14: "A"}
LOOKS = {"monster": "#30344d", "weapon": "#8a641c", "potion": "#b0263d"}


def make_dungeon() -> list[Piece]:
    faces = [("monster", suit, value) for suit in "♠♣" for value in range(2, 15)]
    faces += [("weapon", "♦", value) for value in range(2, 11)]
    faces += [("potion", "♥", value) for value in range(2, 11)]
    return [
        Piece(
            f"c{number}",
            label=f"{kind} {value}",
            text=str(value),
            sub=f"{kind} {RANKS.get(value, value)}{suit}",
            fill=LOOKS[kind],
            ink="#ffffff",
            data={"kind": kind, "value": value},
        )
        for number, (kind, suit, value) in enumerate(faces)
    ]


def value(card: Piece) -> int:
    return card.data["value"]


def weapon_strength(state: State) -> int | None:
    weapon = state.zones["weapon"].pieces
    return value(weapon[0]) if weapon else None


def weapon_works_on(state: State, monster: Piece) -> bool:
    slain = state.zones["slain"].pieces
    return weapon_strength(state) is not None and (not slain or value(monster) < value(slain[-1]))


def fill_room(state: State) -> None:
    while len(state.zones["room"].pieces) < 4 and state.move("dungeon", "room"):
        pass
    state.vars["touched"] = False  # whether any card in this room has been dealt with
    state.vars["drank"] = False


def setup(state: State) -> None:
    state.zones["dungeon"] = Zone(see="none", label="Dungeon", layout="stack", at=[300, 10, 180, 260], pieces=make_dungeon())
    state.zones["room"] = Zone(label="Room", at=[520, 10, 780, 260])
    state.zones["discard"] = Zone(label="Discard", layout="stack", at=[300, 330, 180, 260])
    state.zones["weapon"] = Zone(label="Weapon", at=[520, 330, 180, 260])
    state.zones["slain"] = Zone(label="Killed with it", at=[720, 330, 580, 260])
    state.vars = {"health": FULL_HEALTH, "ran": False, "bonus": 0}
    state.shuffle("dungeon")
    fill_room(state)


def moves(state: State, player: str) -> list[Move]:
    options = []
    health = state.vars["health"]
    for card in state.zones["room"].pieces:
        amount = value(card)
        if card.data["kind"] == "monster":
            if weapon_works_on(state, card):
                loss = max(0, amount - weapon_strength(state))
                options.append(Move(f"{card.id}:weapon", f"Use your weapon (lose {loss})", piece=card.id, data={"loss": loss}))
            options.append(Move(f"{card.id}:hands", f"Fight bare-handed (lose {amount})", piece=card.id, data={"loss": amount}))
        elif card.data["kind"] == "weapon":
            options.append(Move(card.id, f"Take weapon {amount}", piece=card.id))
        else:
            gain = 0 if state.vars["drank"] else min(amount, FULL_HEALTH - health)
            options.append(Move(card.id, f"Drink (gain {gain})", piece=card.id, data={"gain": gain}))
    if not state.vars["touched"] and not state.vars["ran"] and state.zones["dungeon"].pieces:
        options.append(Move("run", "Run from this room"))
    return options


def apply(state: State, player: str, move: Move) -> None:
    room, dungeon = state.zones["room"], state.zones["dungeon"]
    if move.id == "run":
        dungeon.pieces[:0] = room.pieces  # the start of the list is the bottom of the pile
        room.pieces = []
        fill_room(state)
        state.vars["ran"] = True
        state.say(f"{player} runs away")
        return

    card = room.find(move.piece)
    state.vars["touched"] = True
    state.vars["bonus"] = 0
    if card.data["kind"] == "monster":
        with_weapon = move.id.endswith(":weapon")
        state.move("room", "slain" if with_weapon else "discard", card.id)
        state.vars["health"] = max(0, state.vars["health"] - move.data["loss"])
        state.say(f"{player} kills monster {value(card)} {'with a weapon' if with_weapon else 'bare-handed'} and loses {move.data['loss']} health")
    elif card.data["kind"] == "weapon":
        for old in ("slain", "weapon"):
            while state.move(old, "discard"):
                pass
        state.move("room", "weapon", card.id)
        state.say(f"{player} takes weapon {value(card)}")
    else:
        state.move("room", "discard", card.id)
        state.vars["health"] += move.data["gain"]
        if state.vars["health"] == FULL_HEALTH and not state.vars["drank"]:
            state.vars["bonus"] = value(card)  # only counts if this turns out to be the last card
        state.vars["drank"] = True
        state.say(f"{player} drinks a potion and gains {move.data['gain']} health")

    if state.vars["health"] > 0 and len(room.pieces) <= 1 and dungeon.pieces:
        fill_room(state)
        state.vars["ran"] = False


def winners(state: State) -> list[str] | None:
    if state.vars["health"] <= 0:
        return []
    return None if state.zones["room"].pieces else list(state.players)


def score(state: State) -> int:
    if state.vars["health"] > 0:
        return state.vars["health"] + state.vars["bonus"]
    left = state.zones["room"].pieces + state.zones["dungeon"].pieces
    return -sum(value(card) for card in left if card.data["kind"] == "monster")


def status(state: State) -> dict:
    if winners(state) is not None:
        return {"text": f"{'You survived' if state.vars['health'] else 'You died'}. Score: {score(state)}"}
    text = f"Health {state.vars['health']} of {FULL_HEALTH}"
    if slain := state.zones["slain"].pieces:
        text += f" · Weapon works below {value(slain[-1])}"
    return {"text": text, "fill": "#2f9e58" if state.vars["health"] > 7 else "#e0364a"}
