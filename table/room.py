"""One table of players: seats, the current game, undo history and saving.

Players and Claude both change the game through here, so every device always sees
the same thing.
"""

from __future__ import annotations

import ast
import asyncio
import copy
import hashlib
import json
import logging
import re
import secrets
import sys
import unicodedata
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from .check import load_game, shape_problems, where
from .engine import IllegalMove, State, TableError, legal_moves, new_game, play, public_fields, result, status, view
from .language import ENGLISH, Translate, game_pack, languages, pack_problems, translator

log = logging.getLogger("table")

ROOT = Path(__file__).resolve().parent.parent
MAX_SEATS = 12
UNDO_LIMIT = 200
SAVED_UNDO = 30
MENU_FIELDS = ("NAME", "MIN_PLAYERS", "MAX_PLAYERS", "FREEFORM")
NAME = re.compile(r"[^\W_][^\W_]*(?:[ .'’-]+[^\W_]+)*\.?")


@dataclass
class Seat:
    name: str
    key: str | None  # lets a phone return to its hand. None means the seat is free to claim
    online: int = 0  # connected devices


def _nothing(*_) -> None:
    pass


class Room:
    def __init__(self, games_dir: Path, data_dir: Path, check_seconds: float = 40) -> None:
        self.games_dir = games_dir
        self.save_file = data_dir / "saved_game.json"
        self.check_seconds = check_seconds
        data_dir.mkdir(parents=True, exist_ok=True)

        self.seats: list[Seat] = []
        self.game = None  # the loaded game module
        self.game_id: str | None = None
        self.state: State | None = None  # None until a game starts
        self.history: list[State] = []
        self.round = 0
        self.notices: list[dict] = []  # {"text", "to", "translations"}
        self.highlight: dict | None = None
        self.problems: list[str] = []
        self.passed: dict[str, dict] = {}  # reports of game files that passed the check, by fingerprint

        self.on_change: Callable[[], None] = _nothing
        self.on_unseat: Callable[[str], None] = _nothing
        self._save_timer: asyncio.TimerHandle | None = None

    # ---- saving ----

    def restore(self) -> None:
        """Bring back the last game, or load the first one on the menu."""
        try:
            saved = json.loads(self.save_file.read_text("utf-8"))
        except FileNotFoundError:
            saved = None
        except (OSError, ValueError) as error:
            self.report(f"The saved game couldn’t be read: {error}")
            saved = None
        if saved:
            try:
                self.passed = saved.get("passed", {})
                self.install(saved["game_id"])
                self.seats = [Seat(**s) for s in saved["seats"]]
                self.round = saved["round"]
                self.notices = saved["notices"]
                self.history = [State.from_json(s) for s in saved["history"]]
                self.state = State.from_json(saved["state"]) if saved["state"] else None
                if self.state:
                    self.probe(self.game, self.state)
                self._clear_if_everyone_left()
                return
            except Exception as error:
                self.report(f"Couldn’t bring back the last game: {where(error, self._path(saved.get('game_id')))}", error)
        self._install_first()

    def _install_first(self) -> None:
        choices = [g["id"] for g in self.menu()]
        for game_id in choices + [g for g in self.games() if g not in choices]:
            try:
                return self.install(game_id)
            except TableError as error:
                self.report(str(error))
        raise TableError(f"There are no games that work in {self.games_dir}. Add at least one game file.")

    def save(self) -> None:
        if self._save_timer:
            self._save_timer.cancel()
            self._save_timer = None
        data = {
            "game_id": self.game_id,
            "state": self.state.to_json() if self.state else None,
            "history": [s.to_json() for s in self.history[-SAVED_UNDO:]],
            "round": self.round,
            "notices": self.notices,
            "passed": dict(list(self.passed.items())[-50:]),
            "seats": [{"name": s.name, "key": s.key} for s in self.seats],
        }
        draft = self.save_file.with_suffix(".tmp")
        draft.touch(mode=0o600)
        draft.write_text(json.dumps(data), "utf-8")
        draft.replace(self.save_file)

    def changed(self) -> None:
        if self._save_timer is None:
            self._save_timer = asyncio.get_running_loop().call_later(0.3, self.save)
        self.on_change()

    def report(self, text: str, error: BaseException | None = None) -> None:
        """Log a problem in the terminal, with its traceback, and keep it for Claude's get_state."""
        log.error(text, exc_info=error)
        self.problems = [*self.problems, text][-10:]

    # ---- seats ----

    @property
    def phase(self) -> str:
        if self.state is None:
            return "lobby"
        return "playing" if result(self.game, self.state) is None else "over"

    def seat(self, name: str) -> Seat | None:
        return next((s for s in self.seats if s.name == name), None)

    def seat_for_key(self, key: object) -> Seat | None:
        return next((s for s in self.seats if s.key and s.key == key), None)

    def is_playing(self, name: str) -> bool:
        return self.state is not None and name in self.state.players

    def join(self, raw_name: object) -> Seat:
        name = " ".join(unicodedata.normalize("NFC", str(raw_name or "")).split())
        if len(name) > 16 or not NAME.fullmatch(name):
            raise TableError("Use a name of up to 16 letters or numbers.")
        key = secrets.token_hex(16)
        seat = next((s for s in self.seats if s.name.casefold() == name.casefold()), None)
        if seat and seat.key:
            raise TableError(f"{seat.name} is already taken. Try another name.")
        if seat:
            seat.key = key
        else:
            if len(self.seats) >= MAX_SEATS:
                raise TableError("The table is full.")
            seat = Seat(name, key)
            self.seats.append(seat)
        log.info("%s joined", seat.name)
        self.changed()
        return seat

    def remove(self, name: str) -> str:
        """Free a seat. Mid-game the hand stays, and whoever joins next under that name picks it up."""
        seat = self.seat(name)
        if seat is None:
            raise TableError(f"There is no player called {name}.")
        keep_hand = self.is_playing(name) and self.phase == "playing"
        if keep_hand:
            seat.key = None
        else:
            self.seats.remove(seat)
            self._clear_if_everyone_left()
        self.on_unseat(name)
        self.changed()
        log.info("%s left", name)
        return f"{name}’s seat is open. Anyone who joins as “{name}” takes over that hand." if keep_hand else f"{name} has left the table."

    def _clear_if_everyone_left(self) -> None:
        """Put a finished game away once nobody is left to look at it, so the join screen comes back.

        Phones that are only asleep still have their seats, so they don't count as gone.
        """
        if not self.seats and self.phase == "over":
            self._put_away()
            self.notices = []

    def connection(self, name: str, change: int) -> None:
        if seat := self.seat(name):
            seat.online = max(0, seat.online + change)
            self.on_change()

    # ---- games ----

    def _path(self, game_id: object) -> Path:
        return self.games_dir / f"{game_id}.py"

    def game_file(self, game_id: str) -> Path:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", game_id):
            raise TableError("Game ids use lowercase letters, numbers and underscores.")
        path = self._path(game_id)
        if not path.exists():
            raise TableError(f"There is no games/{game_id}.py yet.")
        return path

    def games(self) -> list[str]:
        return sorted(p.stem for p in self.games_dir.glob("[a-z]*.py"))

    def menu(self) -> list[dict]:
        """The games people can choose from their phones: id, name, min and max players.

        This only reads the constants at the top of each file. It doesn't run the file,
        so one that is broken or half-written is simply left out.
        """
        menu = []
        for game_id in self.games():
            try:
                tree = ast.parse(self._path(game_id).read_text("utf-8"))
                constants = {
                    target.id: ast.literal_eval(line.value)
                    for line in tree.body
                    if isinstance(line, ast.Assign)
                    for target in line.targets
                    if isinstance(target, ast.Name) and target.id in MENU_FIELDS
                }
            except (OSError, SyntaxError, ValueError):
                continue
            if {"NAME", "MIN_PLAYERS", "MAX_PLAYERS"} <= constants.keys() and not constants.get("FREEFORM"):
                menu.append({"id": game_id, "name": constants["NAME"], "min": constants["MIN_PLAYERS"], "max": constants["MAX_PLAYERS"]})
        return sorted(menu, key=lambda g: (g["min"], g["name"]))

    async def pick(self, game_id: str) -> None:
        """Someone chose a game on their phone. Unlike load(), this never interrupts a game."""
        if self.phase == "playing":
            raise TableError("Finish this game first.")
        report = await self.check(game_id)
        if self.phase == "playing":
            raise TableError("A game started while that one was being checked.")
        if not report["ok"]:
            self.report(f"games/{game_id}.py has a problem: {report['problems'][0]['problem']}")
            raise TableError("That game has a problem, so it wasn’t loaded. The details are in the terminal.")
        self.install(game_id)
        log.info("Loaded %s", self.game.NAME)
        self.changed()

    async def check(self, game_id: str) -> dict:
        """Play the game with bots, in its own process so an endless loop can't freeze the table.

        This can take a while for a long game, so a file that passed isn't checked again until it changes.
        """
        path = self.game_file(game_id)
        fingerprint = self._fingerprint(path)
        if fingerprint in self.passed:
            return self.passed[fingerprint]
        report = await self._run_check(path)
        if report["ok"]:
            self.passed[fingerprint] = report
        return report

    @staticmethod
    def _fingerprint(path: Path) -> str:
        """Changes if the game or its language packs change, or the code that runs and checks games."""
        files = [path, *sorted(path.parent.glob(f"{path.stem}.*.json")), *(ROOT / "table" / f"{name}.py" for name in ("engine", "check", "language"))]
        return hashlib.sha256(b"".join([*(f.name.encode() + f.read_bytes() for f in files), *map(str.encode, languages())])).hexdigest()

    async def _run_check(self, path: Path) -> dict:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "table.check", "--json", str(path),
            cwd=ROOT, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
        try:
            output, errors = await asyncio.wait_for(process.communicate(), self.check_seconds)
            return json.loads(output.splitlines()[-1])
        except TimeoutError:
            problem = "The check took too long and was stopped. The game probably has an endless loop."
        except (ValueError, IndexError):
            problem = f"The check didn’t finish: {errors.decode(errors='replace')[-2000:]}"
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        return {"ok": False, "games_played": 0, "problems": [{"problem": problem}]}

    def read_game(self, game_id: str):
        path = self.game_file(game_id)
        try:
            game = load_game(path)
        except Exception as error:
            raise TableError(f"games/{game_id}.py doesn’t load: {where(error, path)}") from error
        if problems := shape_problems(game):
            raise TableError(". ".join(problems))
        return game

    def install(self, game_id: str) -> None:
        self.game = self.read_game(game_id)
        self.game_id = game_id
        self._report_packs()
        self._put_away()

    def _put_away(self) -> None:
        """Clear the board. The game stays loaded, ready to start again."""
        self.seats = [s for s in self.seats if s.key]  # a freed seat only matters while its hand is in play
        self.state = None
        self.history = []
        self.highlight = None

    async def load(self, game_id: str, keep_state: bool = False) -> dict:
        if keep_state and (game_id != self.game_id or self.state is None):
            raise TableError("keep_state only works for the game that is being played now.")
        report = await self.check(game_id)
        if not report["ok"]:
            return {"loaded": False, "report": report}
        if keep_state:
            game = self.read_game(game_id)
            if self.state is None or game_id != self.game_id:
                raise TableError("The game ended while the new rules were being checked.")
            try:
                self.probe(game, self.state)
            except Exception as error:
                raise TableError(f"The new rules don’t work with the game in progress: {where(error, self._path(game_id))}") from error
            self.game = game
            self._report_packs()
        else:
            self.install(game_id)
        log.info("Loaded %s", self.game.NAME)
        self.changed()
        return {"loaded": True, "report": report}

    def _report_packs(self) -> None:
        for problem in pack_problems(self._path(self.game_id)):
            self.report(problem)

    def start(self, names: list[str] | None = None) -> None:
        if names is None and self.phase == "playing":
            raise TableError("A game is already being played.")
        game = self.game
        players = names if names is not None else [s.name for s in self.seats if s.online]
        for name in players:
            if self.seat(name) is None:
                raise TableError(f"There is no player called {name}.")
        if len(set(players)) != len(players):
            raise TableError("Each player can only be listed once.")
        if names is None and players:
            # Whoever starts changes each round, and if there are too many people, so does who sits out.
            first = self.round % len(players)
            players = (players[first:] + players[:first])[: game.MAX_PLAYERS]
        if not game.MIN_PLAYERS <= len(players) <= game.MAX_PLAYERS:
            needs = str(game.MIN_PLAYERS) if game.MIN_PLAYERS == game.MAX_PLAYERS else f"{game.MIN_PLAYERS} to {game.MAX_PLAYERS}"
            raise TableError(f"{game.NAME} needs {needs} players, and {len(players)} {'is' if len(players) == 1 else 'are'} ready.")
        try:
            state = new_game(game, players, secrets.randbelow(2**31))
            self.probe(game, state)
        except Exception as error:
            self._broke("starting", error)
        self.state = state
        self.history = []
        self.highlight = None
        self.notices = []
        self.round += 1
        log.info("Started %s with %s", game.NAME, ", ".join(players) or "nobody")
        self.changed()

    def move(self, name: str, move_id: str) -> None:
        if self.state is None:
            raise TableError("The game hasn’t started yet.")
        try:
            after = play(self.game, self.state, name, move_id)
            self.probe(self.game, after)
        except IllegalMove:
            raise
        except Exception as error:
            self._broke(f"when {name} played {move_id}", error)
        self.highlight = None
        self.commit(after)
        log.info(after.log[-1] if after.log else f"{name} moved")

    def _broke(self, when: str, error: Exception) -> None:
        self.report(f"{self.game.NAME} broke {when}: {where(error, self._path(self.game_id))}", error)
        raise TableError("Something in this game’s rules broke, so that was cancelled. Ask Claude to fix it.") from error

    def commit(self, after: State) -> None:
        self.history = [*self.history, self.state][-UNDO_LIMIT:]
        self.state = after
        self.changed()

    def undo(self, steps: int = 1) -> int:
        if not self.history:
            raise TableError("There’s nothing to undo.")
        steps = min(steps, len(self.history))
        self.state = self.history[-steps]
        del self.history[-steps:]
        self.highlight = None
        self.changed()
        return steps

    def can_undo_alone(self, name: str | None) -> bool:
        """In a solo game the player may undo freely, because it affects nobody else."""
        return bool(self.state and self.history and self.state.players == [name])

    def undo_alone(self, name: str) -> None:
        if not self.can_undo_alone(name):
            raise TableError("There’s nothing you can undo.")
        self.undo()

    def can_end(self, name: str | None) -> bool:
        """Any player may end the game. Someone watching may too, but only once every player's phone is gone."""
        if self.phase != "playing" or name is None or self.seat(name) is None:
            return False
        return self.is_playing(name) or not any(s.online for s in self.seats if self.is_playing(s.name))

    def end(self, name: str) -> None:
        """Stop the game with no winner and go back to the join screen."""
        if not self.can_end(name):
            raise TableError("Only someone who is playing can end the game.")
        log.info("%s ended the game", name)
        self._put_away()
        self.notices = []
        self.changed()

    @staticmethod
    def probe(game, state: State) -> None:
        """Make sure every device could be drawn and the game could be saved before a change goes live."""
        json.dumps([view(game, state, player) for player in (None, *state.players)])
        json.dumps(state.to_json())

    # ---- direct control for Claude ----

    def _copy_to_edit(self) -> State:
        if self.state is None:
            raise TableError("Start a game first.")
        return copy.deepcopy(self.state)

    def edit(self, changes: list) -> list[str]:
        """Apply several changes together. If one fails, none of them happen."""
        after = self._copy_to_edit()
        done = []
        for number, change in enumerate(changes, 1):
            try:
                done.append(change.apply(after))
            except (TableError, LookupError, ValueError) as error:
                raise TableError(f"Change {number} ({change.op}) failed, so nothing was changed: {error}") from error
        ids = [p.id for z in after.zones.values() for p in z.pieces]
        if len(set(ids)) != len(ids):
            raise TableError("Two pieces would share an id, so nothing was changed.")
        try:
            self.probe(self.game, after)
        except Exception as error:
            raise TableError(f"The game’s rules can’t handle that, so nothing was changed: {where(error, self._path(self.game_id))}") from error
        self.commit(after)
        return done

    def draw(self, name: str, picture: dict | None) -> None:
        after = self._copy_to_edit()
        if picture:
            after.art[name] = picture
        elif after.art.pop(name, None) is None:
            raise TableError(f"There is no drawing called “{name}”.")
        self.commit(after)

    def say(self, text: str, to: str | None = None, translations: dict[str, str] | None = None) -> None:
        if to is not None and self.seat(to) is None:
            raise TableError(f"There is no player called {to}.")
        self.notices = [n for n in self.notices if n["to"] != to]
        if text:
            self.notices.append({"text": text, "to": to, "translations": translations or {}})
        self.changed()

    def point_at(self, zones: list[str], pieces: list[str]) -> None:
        if self.state is None:
            raise TableError("There’s no game on the table.")
        for name in zones:
            if name not in self.state.zones:
                raise TableError(f"There is no zone called “{name}”.")
        self.highlight = {"zones": zones, "pieces": pieces} if zones or pieces else None
        self.changed()

    # ---- what each device is sent ----

    def roster(self) -> list[dict]:
        state = self.state
        return [
            {
                "name": seat.name,
                "online": seat.online > 0,
                "playing": self.is_playing(seat.name),
                "turn": self.is_playing(seat.name) and bool(legal_moves(self.game, state, seat.name)),
                "cards": sum(len(z.pieces) for z in state.zones.values() if z.owner == seat.name and z.see == "owner") if state else 0,
            }
            for seat in self.seats
        ]

    def translator(self, language: str) -> Translate:
        """Puts English words on the table into another language, leaving people's names alone."""
        names = [s.name for s in self.seats] + (self.state.players if self.state else [])
        return translator(language, self._path(self.game_id), names)

    def language_packs(self, game_id: str) -> list[str]:
        """The languages a game can be shown in, besides English."""
        return [code for code in languages() if game_pack(self._path(game_id), code).words]

    def snapshot(self, name: str | None = None, language: str = ENGLISH) -> dict:
        """Everything one device needs to draw itself. `name` is None for the big screen."""
        translate = self.translator(language)
        seen = view(self.game, self.state, name, translate) if self.state else None
        highlight = None
        if seen and self.highlight:
            visible = {p["id"] for z in seen["zones"].values() for p in z["pieces"] or []}
            highlight = {"zones": self.highlight["zones"], "pieces": [p for p in self.highlight["pieces"] if p in visible]}
        mine = [n for n in self.notices if n["to"] is None or n["to"] == name]
        notice = {"text": mine[-1].get("translations", {}).get(language, mine[-1]["text"]), "to": mine[-1]["to"]} if mine else None
        menu = [{**g, "name": game_pack(self._path(g["id"]), language).words.get(g["name"], g["name"])} for g in self.menu()] if self.phase != "playing" else []
        return {
            "t": "view",
            "me": name,
            "phase": self.phase,
            "language": language,
            "translated": language == ENGLISH or language in self.language_packs(self.game_id),
            "game": {
                "id": self.game_id,
                "name": translate(self.game.NAME),
                "min": self.game.MIN_PLAYERS,
                "max": self.game.MAX_PLAYERS,
                "rules": [translate(rule) for rule in self.game.RULES],
            },
            "menu": menu,
            "canUndo": self.can_undo_alone(name),
            "canEnd": self.can_end(name),
            "players": self.roster(),
            "notice": notice,
            "highlight": highlight,
            "view": seen,
        }

    def describe(self, reveal: list[str]) -> dict:
        """Claude's view. Hidden zones stay hidden unless named, because its terminal may be on the big screen."""
        state = self.state
        everything = "all" in reveal
        for name in reveal:
            if name != "all" and (state is None or name not in state.zones):
                raise TableError(f"There is no zone called “{name}”.")
        about = {"phase": self.phase, "game": {"id": self.game_id, "name": self.game.NAME}, "players": self.roster()}
        if state:
            zones = {}
            for name, zone in state.zones.items():
                zones[name] = {**public_fields(zone), "count": len(zone.pieces)}
                if everything or name in reveal or zone.visible_to(None):
                    shown = zone.pieces[-1:] if zone.layout == "stack" and not reveal else zone.pieces
                    zones[name]["pieces"] = [{k: v for k, v in asdict(p).items() if v not in (None, {})} for p in shown]
                else:
                    zones[name]["hidden"] = True
            about |= {
                "status": status(self.game, state),
                "winners": result(self.game, state),
                "vars": state.vars,
                "zones": zones,
                "drawings": list(state.art),
                "recent": state.log[-8:],
                "undo_steps": len(self.history),
            }
            if everything:
                about["secret"] = state.secret
        return about | {"notices": self.notices, "problems": self.problems}
