"""The rules engine every game runs on.

It owns randomness, legality and secrecy, so a game file only describes its pieces
and rules. A game is a Python module in games/ (see docs/writing-games.md).
"""

from __future__ import annotations

import copy
import random
from dataclasses import asdict, dataclass, field
from typing import Any

from .language import Translate, in_drawing

LOG_LINES = 20


class TableError(Exception):
    """A problem to explain to people at the table, rather than a bug."""


class IllegalMove(TableError):
    pass


def _one_of(name: str, value: Any, allowed: tuple[str, ...]) -> None:
    if value not in allowed:
        raise ValueError(f"{name} must be one of {', '.join(allowed)}, not {value!r}")


@dataclass
class Piece:
    """A card, tile or disc. Everyone who can see it gets every field except `data`."""

    id: str
    label: str | None = None  # what you'd say aloud: "red 7"
    text: str | None = None  # large text on the piece
    sub: str | None = None  # small text under it
    fill: str | None = None  # background color
    ink: str | None = None  # text color
    shape: str = "card"  # card, tile or disc
    svg: str | None = None  # a full picture instead
    x: float | None = None  # position, for zones with the "free" layout
    y: float | None = None
    w: float | None = None
    h: float | None = None
    data: dict[str, Any] = field(default_factory=dict)  # your own facts, never sent to any device

    def __post_init__(self) -> None:
        _one_of("shape", self.shape, ("card", "tile", "disc"))


@dataclass
class Zone:
    """A named place that holds pieces. The last piece in the list is the top one."""

    see: str = "all"  # who can see the pieces: all, owner or none
    pieces: list[Piece] = field(default_factory=list)
    owner: str | None = None
    label: str | None = None
    at: list[float] | None = None  # [x, y, width, height] on the big screen
    layout: str = "row"  # row, stack, grid, up or free
    cols: int | None = None  # for grid
    slots: int | None = None  # for up
    fill: str | None = None
    drop: bool = False  # blank table only: players may put pieces here
    take: bool = False  # blank table only: players may take the top piece

    def __post_init__(self) -> None:
        _one_of("see", self.see, ("all", "owner", "none"))
        _one_of("layout", self.layout, ("row", "stack", "grid", "up", "free"))
        if self.at is not None:
            self.at = list(self.at)
            if len(self.at) != 4:
                raise ValueError("at must be [x, y, width, height]")

    def visible_to(self, player: str | None) -> bool:
        return self.see == "all" or (self.see == "owner" and player is not None and player == self.owner)

    def find(self, piece_id: str) -> Piece | None:
        return next((p for p in self.pieces if p.id == piece_id), None)


@dataclass
class Move:
    """Something a player may do right now."""

    id: str
    label: str
    piece: str | None = None  # the id of a piece they can see, to make it tappable
    fill: str | None = None  # a color swatch on the button
    data: dict[str, Any] = field(default_factory=dict)  # passed back to apply(), never sent to any device
    target: str | list[float] | None = None  # where it lands, to be tapped: a zone's name or [x, y, width, height]

    def __post_init__(self) -> None:
        if self.target is not None and not isinstance(self.target, str):
            self.target = list(self.target)
            if len(self.target) != 4:
                raise ValueError("target must be a zone's name or [x, y, width, height]")


@dataclass
class State:
    """Everything about a game in progress. Saved as JSON, so vars, secret and data need plain values."""

    players: list[str]
    seed: int
    zones: dict[str, Zone] = field(default_factory=dict)
    vars: dict[str, Any] = field(default_factory=dict)  # public facts, such as the turn
    secret: dict[str, Any] = field(default_factory=dict)  # anything a player shouldn't know
    art: dict[str, dict] = field(default_factory=dict)  # pictures on the board
    log: list[str] = field(default_factory=list)  # public play-by-play
    random_count: int = 0

    # ---- helpers for game files ----

    def zone(self, name: str) -> Zone:
        if name not in self.zones:
            raise LookupError(f"There is no zone called {name!r}. Zones: {', '.join(self.zones)}")
        return self.zones[name]

    def move(self, source: str, target: str, piece_id: str | None = None) -> Piece | None:
        """Move one piece: the named one, or the top one. Returns it, or None if the zone was empty."""
        pieces, destination = self.zone(source).pieces, self.zone(target).pieces
        if piece_id is None:
            if not pieces:
                return None
            piece = pieces.pop()
        else:
            piece = self.zone(source).find(piece_id)
            if piece is None:
                raise LookupError(f"There is no piece {piece_id!r} in {source!r}")
            pieces.remove(piece)
        destination.append(piece)
        return piece

    def rng(self) -> random.Random:
        """The only source of randomness. It is seeded, so undo and replay give the same results."""
        self.random_count += 1
        return random.Random(f"{self.seed}/{self.random_count}")

    def shuffle(self, zone: str) -> None:
        self.rng().shuffle(self.zone(zone).pieces)

    def say(self, text: str) -> None:
        """Add a line to the public play-by-play. Never mention a hidden piece here."""
        self.log.append(str(text))
        del self.log[:-LOG_LINES]

    # ---- saving ----

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, saved: dict) -> State:
        zones = {
            name: Zone(**{**zone, "pieces": [Piece(**piece) for piece in zone["pieces"]]})
            for name, zone in saved["zones"].items()
        }
        return cls(**{**saved, "zones": zones})


def new_game(game, players: list[str], seed: int) -> State:
    state = State(players=list(players), seed=seed)
    game.setup(state)
    return state


def result(game, state: State) -> list[str] | None:
    """None while the game is going, then the winners. An empty list is a draw."""
    return game.winners(state)


def result_text(state: State, winners: list[str]) -> str:
    """The result in words, for the big screen and phones."""
    if winners:
        *others, last = winners
        return f"{', '.join(others)} and {last} win" if others else f"{last} wins"
    return "Game over" if len(state.players) == 1 else "It’s a draw"


def legal_moves(game, state: State, player: str) -> list[Move]:
    return [] if result(game, state) is not None else list(game.moves(state, player))


def apply_move(game, state: State, player: str, move_id: str) -> None:
    """Carry out a legal move by changing `state`."""
    move = next((m for m in legal_moves(game, state, player) if m.id == move_id), None)
    if move is None:
        raise IllegalMove("That move isn’t allowed right now.")
    game.apply(state, player, move)


def play(game, state: State, player: str, move_id: str) -> State:
    """Like apply_move, but leaves `state` alone, so a move that crashes changes nothing."""
    after = copy.deepcopy(state)
    apply_move(game, after, player, move_id)
    return after


def status(game, state: State) -> dict:
    """The game's optional public status line: text, fill and scores."""
    return (game.status(state) if hasattr(game, "status") else None) or {}


def public_fields(thing: Any, translate: Translate = str) -> dict:
    """The fields of a Piece, Zone or Move that devices may see. `data` stays on the server."""
    fields = {k: v for k, v in vars(thing).items() if k not in ("data", "pieces") and v is not None}
    for name in ("label", "text", "sub"):
        if name in fields:
            fields[name] = translate(fields[name])
    if "svg" in fields:
        fields["svg"] = in_drawing(fields["svg"], translate)
    return fields


def view(game, state: State, player: str | None = None, translate: Translate = str) -> dict:
    """What one device may know. `player` is None for the big screen.

    Hidden zones become a count only. Not even ids are sent, so nobody can follow a
    card through a shuffle. `translate` puts the words in the device's language, and is
    only given what the device may see. Without it they stay in English.
    """
    zones = {}
    for name, zone in state.zones.items():
        pieces = None
        if zone.visible_to(player):
            shown = zone.pieces[-3:] if zone.layout == "stack" else zone.pieces
            pieces = [public_fields(p, translate) for p in shown]
        zones[name] = {**public_fields(zone, translate), "count": len(zone.pieces), "pieces": pieces}
    moves = {p: legal_moves(game, state, p) for p in state.players}
    winners = result(game, state)
    line = status(game, state)
    return {
        "zones": zones,
        "art": {name: {**drawing, "svg": in_drawing(drawing["svg"], translate)} for name, drawing in state.art.items()},
        "log": [translate(text) for text in state.log[-6:]],
        "status": {**line, "text": translate(line["text"])} if line.get("text") else line,
        "result": None if winners is None else translate(result_text(state, winners)),
        "waitingFor": [p for p in state.players if moves[p]],
        "moves": [public_fields(m, translate) for m in moves.get(player, [])],
    }
