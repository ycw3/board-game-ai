from table.engine import Move, Piece, State, Zone

NAME = "Connect Four"
MIN_PLAYERS = 2
MAX_PLAYERS = 2
RULES = [
    "Take turns dropping a disc into one of the seven columns.",
    "First to line up four of their own discs in a row, column or diagonal wins.",
    "If the board fills up first, it’s a draw.",
]

COLUMNS = 7
ROWS = 6
COLORS = [("yellow", "#ffcf33"), ("red", "#e0364a")]
DIRECTIONS = [(1, 0), (0, 1), (1, 1), (1, -1)]


def column(number: int) -> str:
    return f"column:{number}"


def setup(state: State) -> None:
    state.vars["turn"] = state.players[0]
    for i, player in enumerate(state.players):
        name, fill = COLORS[i]
        discs = [Piece(f"d{i}-{n}", label=f"{name} disc", shape="disc", fill=fill, data={"by": player}) for n in range(21)]
        state.zones[f"pile:{player}"] = Zone(pieces=discs)
    for c in range(COLUMNS):
        state.zones[column(c)] = Zone(label=str(c + 1), layout="up", slots=ROWS, fill="#0b5cad", at=[436 + c * 104, 8, 104, 606])


def moves(state: State, player: str) -> list[Move]:
    if state.vars["turn"] != player:
        return []
    return [
        Move(f"drop:{c}", f"Column {c + 1}", data={"column": c}, target=column(c))
        for c in range(COLUMNS)
        if len(state.zones[column(c)].pieces) < ROWS
    ]


def apply(state: State, player: str, move: Move) -> None:
    c = move.data["column"]
    state.move(f"pile:{player}", column(c))
    state.say(f"{player} drops a disc in column {c + 1}")
    state.vars["turn"] = next(p for p in state.players if p != player)


def winners(state: State) -> list[str] | None:
    grid = {(c, r): disc.data["by"] for c in range(COLUMNS) for r, disc in enumerate(state.zones[column(c)].pieces)}
    for (c, r), player in grid.items():
        for x, y in DIRECTIONS:
            if all(grid.get((c + x * k, r + y * k)) == player for k in range(4)):
                return [player]
    return [] if len(grid) == COLUMNS * ROWS else None


def status(state: State) -> dict:
    text = " · ".join(f"{name.capitalize()}: {player}" for (name, _), player in zip(COLORS, state.players))
    return {"text": text, "fill": COLORS[state.players.index(state.vars["turn"])][1]}
