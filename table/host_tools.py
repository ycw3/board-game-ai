"""The controls Claude has over the table.

Each function below is one tool. Its docstring is what Claude reads, and its
arguments become the tool's inputs. The server runs them; bridge.py offers them to
Claude Code.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, create_model

from .changes import Change
from .check import describe_pack
from .engine import TableError, legal_moves
from .room import Room


@dataclass
class Tool:
    name: str
    description: str
    arguments: type[BaseModel]
    run: Callable[..., Any]

    async def call(self, room: Room, given: dict) -> Any:
        arguments = self.arguments.model_validate(given)
        answer = self.run(room, **{name: getattr(arguments, name) for name in type(arguments).model_fields})
        return await answer if inspect.isawaitable(answer) else answer


TOOLS: dict[str, Tool] = {}


def tool(function: Callable) -> Callable:
    _, *parameters = inspect.signature(function, eval_str=True).parameters.values()
    fields = {p.name: (p.annotation, ... if p.default is p.empty else p.default) for p in parameters}
    arguments = create_model(function.__name__, __config__=ConfigDict(extra="forbid"), **fields)
    TOOLS[function.__name__] = Tool(function.__name__, inspect.cleandoc(function.__doc__), arguments, function)
    return function


@tool
def get_state(room: Room, reveal: Annotated[list[str], Field(description='names of hidden zones to look inside, or ["all"]')] = []):
    """See the table: join link, players, whose turn it is, zones, scores and recent problems.

    Hidden zones show only a count. Your output may be visible on the big screen, so
    use reveal only when a fix or a question truly needs it.
    """
    return room.describe(reveal)


@tool
def list_games(room: Room):
    """List the games that are ready to load, from the games folder, and the languages each has besides English."""
    return {"games": {game: room.language_packs(game) for game in room.games()}, "loaded": room.game_id}


@tool
async def check_game(room: Room, id: str):
    """Have bots play games/<id>.py many times to find crashes, dead ends, lost pieces and leaked secrets.

    It can't tell whether the rules are the right ones. For each language it also lists the
    English that has no translation yet, ready to use in the game's language pack.
    """
    return await room.check(id)


@tool
async def load_game(room: Room, id: str, keep_state: bool = False):
    """Check games/<id>.py and put it on the table, ready to start. This ends any game being played.

    With keep_state it swaps in edited rules or language packs for the current game and
    keeps everyone's cards.
    """
    answer = await room.load(id, keep_state)
    packs = {code: "; ".join([describe_pack(about), *about["problems"]]) for code, about in answer["report"].get("languages", {}).items()}
    return {**answer, "report": {**answer["report"], "languages": packs}}


@tool
def start_game(room: Room, players: list[str] | None = None):
    """Start the loaded game, or restart it.

    By default everyone who is connected plays. Pass players, in seating order, to choose.
    """
    if players is None and room.phase == "playing":
        players = room.state.players
    room.start(players)
    return {"started": room.game.NAME, "players": room.state.players}


@tool
def play_for(room: Room, player: str, move: str | None = None):
    """Make a legal move for a player, for example when their phone has died.

    Leave out move to list their options, which reveals cards in their hand.
    """
    if not room.is_playing(player):
        raise TableError(f"{player} isn’t playing.")
    if move is None:
        return {"moves": [{"id": m.id, "label": m.label, "piece": m.piece} for m in legal_moves(room.game, room.state, player)]}
    room.move(player, move)
    return {"done": True, "recent": room.state.log[-2:]}


@tool
def edit_board(room: Room, changes: Annotated[list[Change], Field(min_length=1, max_length=100)]):
    """Change the live game directly, ignoring the rules.

    Move or deal pieces, add or restyle pieces and zones, shuffle, or set variables such
    as turn or score. All changes in one call happen together and count as one undo step.
    To deal from a hidden pile, use move with count.
    """
    return {"done": room.edit(changes)}


@tool
def undo(room: Room, steps: Annotated[int, Field(gt=0)] = 1):
    """Take back the last move or change, or several."""
    return {"undone": room.undo(steps)}


@tool
def say(
    room: Room,
    text: Annotated[str, Field(max_length=600)],
    to: Annotated[str | None, Field(description="a player's name")] = None,
    translations: Annotated[dict[str, Annotated[str, Field(max_length=600)]], Field(description='the same message for screens in other languages, such as {"ko": "..."}')] = {},
):
    """Show a message on the big screen and every phone, or on one player's phone only.

    It stays until replaced. Send empty text to clear it. Messages aren't translated for
    you, so if get_state shows several languages in use, give each one.
    """
    room.say(text, to, translations)
    return {"shown": bool(text)}


@tool
def highlight(room: Room, zones: list[str] = [], pieces: list[str] = []):
    """Draw attention to zones or pieces while explaining something.

    It clears after the next move. Call it with nothing to clear it.
    """
    room.point_at(zones, pieces)
    return {"done": True}


@tool
def draw(
    room: Room,
    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,40}$")],
    svg: Annotated[str, Field(max_length=200_000, description='a complete <svg xmlns="http://www.w3.org/2000/svg" viewBox="..."> document. Scripts, links and outside images don\'t work')],
    x: float,
    y: float,
    w: Annotated[float, Field(gt=0)],
    h: Annotated[float, Field(gt=0)],
    over: Annotated[bool, Field(description="draw on top of the pieces instead of under them")] = False,
):
    """Draw any picture on the board: a map, track, timer or scoreboard.

    The board is 1600 wide and 650 high. Reuse an id to replace a drawing.
    """
    room.draw(id, {"svg": svg, "x": x, "y": y, "w": w, "h": h, "over": over})
    return {"drawn": id}


@tool
def erase(room: Room, id: str):
    """Remove a drawing from the board."""
    room.draw(id, None)
    return {"erased": id}


@tool
def remove_player(room: Room, player: str):
    """Free someone's seat.

    During a game their hand is kept, and whoever joins under the same name takes it
    over, which also helps someone who lost their place.
    """
    return {"result": room.remove(player)}
