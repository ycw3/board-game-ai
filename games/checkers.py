from table.engine import Move, Piece, State, Zone

NAME = "Checkers"
MIN_PLAYERS = 2
MAX_PLAYERS = 2
RULES = [
    "Red moves first. Pieces move diagonally forward, one square at a time.",
    "Jump over a neighboring enemy piece to capture it. If you can jump, you must, but you may choose which jump.",
    "If the piece that jumped can jump again, it must keep going in the same turn.",
    "A piece that reaches the far side becomes a king, and its turn ends. Kings also move and jump backward.",
    "You win when the other player has no pieces left or can’t move.",
    "It’s a draw after 40 moves each with no captures and no moves by ordinary pieces.",
]

SIDES = [("Red", "#d3202f", "#ffffff"), ("White", "#f6efe0", "#1d1a16")]  # name, piece color, crown color
FORWARD = [-1, 1]  # red starts at the bottom and moves up the screen; white moves down
DRAW_AFTER = 80  # turns, counting both players

LEFT, TOP, SQUARE = 484, 8, 79  # where the board sits on the big screen
SIZE = 8 * SQUARE


def side(state: State, player: str) -> int:
    """0 for red, 1 for white."""
    return state.players.index(player)


def other(state: State, player: str) -> str:
    return state.players[1 - side(state, player)]


def place(piece: Piece, row: int, column: int) -> None:
    piece.data["at"] = [row, column]
    piece.x, piece.y = column * SQUARE + 7, row * SQUARE + 7


def square(row: int, column: int) -> list[float]:
    """Where a square is on the big screen."""
    return [LEFT + column * SQUARE, TOP + row * SQUARE, SQUARE, SQUARE]


def board_picture() -> str:
    dark = "".join(f'<rect x="{c}" y="{r}" width="1" height="1"/>' for r in range(8) for c in range(8) if (r + c) % 2)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8" shape-rendering="crispEdges">'
        f'<rect width="8" height="8" fill="#e3c594"/><g fill="#5f3b22">{dark}</g></svg>'
    )


def setup(state: State) -> None:
    state.art["board"] = {"svg": board_picture(), "x": LEFT, "y": TOP, "w": SIZE, "h": SIZE}
    pieces = []
    for number, (name, fill, ink) in enumerate(SIDES):
        rows = range(5, 8) if number == 0 else range(3)
        for row in rows:
            for column in range(8):
                if (row + column) % 2:
                    piece = Piece(
                        f"p{len(pieces)}", label=f"{name.lower()} piece", shape="disc", fill=fill, ink=ink,
                        w=SQUARE - 14, h=SQUARE - 14, data={"side": number, "king": False},
                    )  # fmt: skip
                    place(piece, row, column)
                    pieces.append(piece)
    state.zones["board"] = Zone(layout="free", at=[LEFT, TOP, SIZE, SIZE], pieces=pieces)
    state.zones["captured"] = Zone()
    state.vars = {
        "turn": state.players[0],
        "jumping": None,  # the id of a piece partway through several jumps
        "quiet_turns": 0,  # turns since the last capture or move by an ordinary piece
    }


def steps_and_jumps(state: State, player: str) -> tuple[list[Move], list[Move]]:
    """Everything this player's pieces could do, before applying the rule that jumps come first."""
    mine = side(state, player)
    squares = {tuple(p.data["at"]): p for p in state.zones["board"].pieces}
    steps, jumps = [], []
    for (row, column), piece in squares.items():
        if piece.data["side"] != mine:
            continue
        for down in (-1, 1) if piece.data["king"] else (FORWARD[mine],):
            for across in (-1, 1):
                name = f"{'up' if down < 0 else 'down'} {'left' if across < 0 else 'right'}"
                near, far = (row + down, column + across), (row + 2 * down, column + 2 * across)
                neighbor = squares.get(near)
                if neighbor is None and on_board(near):
                    steps.append(Move(f"{piece.id}:step {name}", f"Move {name}", piece=piece.id, data={"to": list(near)}, target=square(*near)))
                elif neighbor and neighbor.data["side"] != mine and on_board(far) and far not in squares:
                    jumps.append(Move(f"{piece.id}:jump {name}", f"Jump {name}", piece=piece.id, data={"to": list(far), "over": neighbor.id}, target=square(*far)))
    return steps, jumps


def on_board(square: tuple[int, int]) -> bool:
    return all(0 <= n < 8 for n in square)


def moves(state: State, player: str) -> list[Move]:
    if state.vars["turn"] != player:
        return []
    steps, jumps = steps_and_jumps(state, player)
    if state.vars["jumping"]:
        return [j for j in jumps if j.piece == state.vars["jumping"]]
    return jumps or steps


def apply(state: State, player: str, move: Move) -> None:
    piece = state.zones["board"].find(move.piece)
    captured = "over" in move.data
    state.vars["quiet_turns"] = 0 if captured or not piece.data["king"] else state.vars["quiet_turns"] + 1
    place(piece, *move.data["to"])
    if captured:
        state.move("board", "captured", move.data["over"])

    crowned = not piece.data["king"] and move.data["to"][0] == (0 if side(state, player) == 0 else 7)
    if crowned:
        piece.data["king"] = True
        piece.text = "♛"
        piece.label = piece.label.replace("piece", "king")
    state.say(f"{player} {'captures a piece' if captured else 'moves'}{' and gets a king' if crowned else ''}")

    if captured and not crowned and any(j.piece == piece.id for j in steps_and_jumps(state, player)[1]):
        state.vars["jumping"] = piece.id
    else:
        state.vars["jumping"] = None
        state.vars["turn"] = other(state, player)


def winners(state: State) -> list[str] | None:
    player = state.vars["turn"]
    if not moves(state, player):
        return [other(state, player)]
    return [] if state.vars["quiet_turns"] >= DRAW_AFTER else None


def status(state: State) -> dict:
    left = [sum(p.data["side"] == n for p in state.zones["board"].pieces) for n in (0, 1)]
    text = " · ".join(f"{name}: {player}, {count} left" for (name, _, _), player, count in zip(SIDES, state.players, left))
    return {"text": text, "fill": SIDES[side(state, state.vars["turn"])][1]}
