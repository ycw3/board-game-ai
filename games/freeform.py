"""A blank table with no rules. Claude adds zones and pieces with edit_board and runs the game by hand.

Players may put a piece from their hand into any zone marked drop, or take the top
piece of any zone marked take.
"""

from table.engine import Move, State, Zone

NAME = "Blank table"
MIN_PLAYERS = 0
MAX_PLAYERS = 12
RULES = ["There are no fixed rules. Claude sets up the table and runs the game."]
FREEFORM = True


def hand(player: str) -> str:
    return f"hand:{player}"


def setup(state: State) -> None:
    for player in state.players:
        state.zones[hand(player)] = Zone(see="owner", owner=player, label="Your hand")


def moves(state: State, player: str) -> list[Move]:
    options = []
    if hand(player) in state.zones:
        for piece in state.zones[hand(player)].pieces:
            for name, zone in state.zones.items():
                if zone.drop:
                    options.append(Move(f"drop:{piece.id}:{name}", f"Put on {zone.label or name}", piece=piece.id, data={"to": name}, target=name if zone.at else None))
        for name, zone in state.zones.items():
            if zone.take and zone.pieces:
                options.append(Move(f"take:{name}", f"Take from {zone.label or name}", data={"from": name}, target=name if zone.at else None))
    return options


def apply(state: State, player: str, move: Move) -> None:
    if "from" in move.data:
        source = move.data["from"]
        state.move(source, hand(player))
        state.say(f"{player} takes from {state.zones[source].label or source}")
    else:
        target = move.data["to"]
        state.move(hand(player), target, move.piece)
        state.say(f"{player} puts a piece on {state.zones[target].label or target}")


def winners(state: State) -> None:
    return None
