from table.engine import Move, Piece, State, Zone

NAME = "Peg Solitaire"
MIN_PLAYERS = 1
MAX_PLAYERS = 1
RULES = [
    "Every hole starts with a peg except the center.",
    "Jump a peg over its neighbor, left, right, up or down, into an empty hole. The peg you jumped over is removed.",
    "You win if you finish with one peg. It’s a perfect game if that peg is in the center.",
    "The game ends when no more jumps are possible.",
]

# The board is a plus sign, 7 holes across and 7 down, without its 2 by 2 corners.
HOLES = [(column, row) for row in range(7) for column in range(7) if column in (2, 3, 4) or row in (2, 3, 4)]
CENTER = (3, 3)
DIRECTIONS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}

LEFT, TOP, SPACE = 486, 11, 90  # where the board sits on the big screen, and the distance between holes
SIZE = 7 * SPACE


def place(peg: Piece, column: int, row: int) -> None:
    peg.data["at"] = [column, row]
    peg.x, peg.y = column * SPACE + 9, row * SPACE + 9


def hole(column: int, row: int) -> list[float]:
    """Where a hole is on the big screen."""
    return [LEFT + column * SPACE, TOP + row * SPACE, SPACE, SPACE]


def board_picture() -> str:
    holes = "".join(f'<circle cx="{c + 0.5}" cy="{r + 0.5}" r="0.3" fill="#4d2b14"/>' for c, r in HOLES)
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 7 7"><rect width="7" height="7" rx="1.6" fill="#a8683a"/>{holes}</svg>'


def setup(state: State) -> None:
    state.art["board"] = {"svg": board_picture(), "x": LEFT, "y": TOP, "w": SIZE, "h": SIZE}
    pegs = []
    for number, (column, row) in enumerate(HOLES):
        if (column, row) != CENTER:
            peg = Piece(f"peg{number}", label="peg", shape="disc", fill="#2f7fd1", w=SPACE - 18, h=SPACE - 18)
            place(peg, column, row)
            pegs.append(peg)
    state.zones["board"] = Zone(layout="free", at=[LEFT, TOP, SIZE, SIZE], pieces=pegs)
    state.zones["removed"] = Zone()


def moves(state: State, player: str) -> list[Move]:
    pegs = {tuple(peg.data["at"]): peg for peg in state.zones["board"].pieces}
    jumps = []
    for (column, row), peg in pegs.items():
        for name, (x, y) in DIRECTIONS.items():
            over, landing = (column + x, row + y), (column + 2 * x, row + 2 * y)
            if over in pegs and landing in HOLES and landing not in pegs:
                jumps.append(Move(f"{peg.id}:{name}", f"Jump {name}", piece=peg.id, data={"over": pegs[over].id, "to": list(landing)}, target=hole(*landing)))
    return jumps


def apply(state: State, player: str, move: Move) -> None:
    state.move("board", "removed", move.data["over"])
    place(state.zones["board"].find(move.piece), *move.data["to"])


def winners(state: State) -> list[str] | None:
    if moves(state, state.players[0]):
        return None
    return list(state.players) if len(state.zones["board"].pieces) == 1 else []


def status(state: State) -> dict:
    pegs = state.zones["board"].pieces
    if len(pegs) == 1:
        return {"text": "One peg left, in the center. Perfect!" if tuple(pegs[0].data["at"]) == CENTER else "One peg left"}
    return {"text": f"{len(pegs)} pegs left"}
