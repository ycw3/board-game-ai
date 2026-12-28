"""Direct changes Claude can make to a live game with the edit_board tool."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .engine import Piece, State, TableError, Zone

Box = Annotated[list[float], Field(min_length=4, max_length=4, description="[x, y, width, height] on the big screen, which is 1600 wide and 650 high")]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class PieceFields(Model):
    id: str | None = None
    label: Annotated[str | None, Field(description="spoken name, such as 'red 7'")] = None
    text: Annotated[str | None, Field(description="large text on the piece")] = None
    sub: Annotated[str | None, Field(description="small text under it")] = None
    fill: str | None = None
    ink: str | None = None
    shape: Literal["card", "tile", "disc"] = "card"
    svg: Annotated[str | None, Field(max_length=200_000, description="a full <svg> document drawn on the piece")] = None
    x: float | None = None
    y: float | None = None
    w: float | None = None
    h: float | None = None
    data: Annotated[dict[str, Any], Field(description="facts the rules use, never shown to players")] = {}


class ZoneFields(Model):
    see: Annotated[Literal["all", "owner", "none"], Field(description="who can see the pieces")] = "all"
    owner: str | None = None
    label: str | None = None
    at: Annotated[Box | None, Field(description="[x, y, width, height] on the big screen. Leave out for hands")] = None
    layout: Literal["row", "stack", "grid", "up", "free"] = "row"
    cols: int | None = None
    slots: int | None = None
    fill: str | None = None
    drop: Annotated[bool, Field(description="blank table only: players may put pieces here")] = False
    take: Annotated[bool, Field(description="blank table only: players may take the top piece")] = False


def find_piece(state: State, piece_id: str) -> tuple[Zone, Piece]:
    for zone in state.zones.values():
        if piece := zone.find(piece_id):
            return zone, piece
    raise TableError(f"There is no piece with the id {piece_id!r}")


class MovePieces(Model):
    op: Literal["move"]
    source: Annotated[str, Field(alias="from")]
    target: Annotated[str, Field(alias="to")]
    ids: Annotated[list[str] | None, Field(description="particular pieces. Otherwise `count` pieces are taken")] = None
    count: Annotated[int, Field(gt=0)] = 1
    pick: Literal["top", "bottom", "random"] = "top"

    def apply(self, state: State) -> str:
        pieces = state.zone(self.source).pieces
        if self.ids is not None:
            chosen = self.ids
        else:
            count = min(self.count, len(pieces))
            if self.pick == "random":
                chosen = [p.id for p in state.rng().sample(pieces, count)]
            else:
                chosen = [p.id for p in (pieces[::-1] if self.pick == "top" else pieces)[:count]]
        for piece_id in chosen:
            state.move(self.source, self.target, piece_id)
        return f"moved {len(chosen)} from {self.source} to {self.target}"


class Shuffle(Model):
    op: Literal["shuffle"]
    zone: str

    def apply(self, state: State) -> str:
        state.shuffle(self.zone)
        return f"shuffled {self.zone}"


class AddPieces(Model):
    op: Literal["add_pieces"]
    zone: str
    pieces: Annotated[list[PieceFields], Field(min_length=1, max_length=300)]

    def apply(self, state: State) -> str:
        used = {p.id for z in state.zones.values() for p in z.pieces}
        number = 0
        for new in self.pieces:
            piece_id = new.id
            while piece_id is None or (new.id is None and piece_id in used):
                number += 1
                piece_id = f"new-{number}"
            used.add(piece_id)
            state.zone(self.zone).pieces.append(Piece(**{**new.model_dump(), "id": piece_id}))
        return f"added {len(self.pieces)} to {self.zone}"


class SetPiece(Model):
    op: Literal["set_piece"]
    id: str
    set: PieceFields

    def apply(self, state: State) -> str:
        _, piece = find_piece(state, self.id)
        for name, value in self.set.model_dump(exclude_unset=True, exclude={"id", "data"}).items():
            setattr(piece, name, value)
        piece.data.update(self.set.data)
        return f"changed {self.id}"


class RemovePieces(Model):
    op: Literal["remove_pieces"]
    ids: Annotated[list[str], Field(min_length=1)]

    def apply(self, state: State) -> str:
        for piece_id in self.ids:
            zone, piece = find_piece(state, piece_id)
            zone.pieces.remove(piece)
        return f"removed {len(self.ids)}"


class SetZone(Model):
    op: Literal["set_zone"]
    zone: Annotated[str, Field(pattern=r"^\w[\w .'’:-]{0,59}$")]
    set: ZoneFields

    def apply(self, state: State) -> str:
        new = self.zone not in state.zones
        zone = state.zones.setdefault(self.zone, Zone())
        for name, value in self.set.model_dump(exclude_unset=True).items():
            setattr(zone, name, value)
        return f"{'added' if new else 'changed'} zone {self.zone}"


class RemoveZone(Model):
    op: Literal["remove_zone"]
    zone: str

    def apply(self, state: State) -> str:
        state.zone(self.zone)
        del state.zones[self.zone]
        return f"removed zone {self.zone}"


class SetVars(Model):
    op: Annotated[Literal["set_vars", "set_secret"], Field(description="vars are public facts, such as the turn; secret holds hidden ones")]
    set: dict[str, Any]

    def apply(self, state: State) -> str:
        (state.vars if self.op == "set_vars" else state.secret).update(self.set)
        return f"set {', '.join(self.set)}"


Change = Annotated[
    MovePieces | Shuffle | AddPieces | SetPiece | RemovePieces | SetZone | RemoveZone | SetVars,
    Field(discriminator="op"),
]
