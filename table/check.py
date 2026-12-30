"""Plays a game many times with random bots and reports anything that would ruin it at the table.

    python -m table.check games/uno.py
"""

from __future__ import annotations

import ast
import json
import random
import re
import sys
import time
import traceback
import types
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .engine import Move, State, apply_move, legal_moves, new_game, result, status
from .language import ENGLISH, WORD, Translator, game_pack, languages, words_in_drawing

FUNCTIONS = ("setup", "moves", "apply", "winners")
MOST_LISTED = 150  # texts with no translation. The rest are usually combinations of these


@dataclass
class Report:
    ok: bool = False
    games_played: int = 0
    typical_moves: int | None = None
    longest_game: int | None = None
    problems: list[dict] = field(default_factory=list)
    note: str | None = None
    # For each language: {"pack": whether there is one, "missing": English with no translation, "more": how many
    # others there are, "problems": mistakes in the file}
    languages: dict[str, dict] = field(default_factory=dict)


def load_game(path: Path):
    """Run a game file and return it as a module. Always reads the file afresh, so edits take effect."""
    module = types.ModuleType(f"games.{path.stem}")
    module.__file__ = str(path)
    sys.modules[module.__name__] = module  # lets games define their own dataclasses
    module.__source__ = path.read_text("utf-8")  # what Claude reads to answer questions about the rules
    exec(compile(module.__source__, str(path), "exec"), module.__dict__)
    return module


def where(error: BaseException, path: str | Path | None) -> str:
    """Describe an error by its line in the game file: "KeyError: 'turn' (uno.py, line 84, in apply)"."""
    text = f"{type(error).__name__}: {error}"
    if isinstance(error, SyntaxError):
        return f"{type(error).__name__}: {error.msg} ({Path(error.filename or '?').name}, line {error.lineno})"
    frames = [f for f in traceback.extract_tb(error.__traceback__) if path and f.filename == str(path)]
    return f"{text} ({Path(frames[-1].filename).name}, line {frames[-1].lineno}, in {frames[-1].name})" if frames else text


def shape_problems(game) -> list[str]:
    """Check that a game file has every part it needs."""
    problems = []
    if not isinstance(getattr(game, "NAME", None), str) or not game.NAME:
        problems.append("NAME is missing")
    low, high = getattr(game, "MIN_PLAYERS", None), getattr(game, "MAX_PLAYERS", None)
    if not isinstance(low, int) or not isinstance(high, int) or low < 0 or high < max(1, low):
        problems.append("MIN_PLAYERS and MAX_PLAYERS must be whole numbers")
    if not isinstance(getattr(game, "RULES", None), list) or not game.RULES:
        problems.append("RULES must list the rules in plain words, so players can confirm them")
    problems += [f"{name}() is missing" for name in FUNCTIONS if not callable(getattr(game, name, None))]
    return problems


def _strings(thing):
    """Every string inside a value, however deeply nested."""
    if isinstance(thing, str):
        yield thing
    elif isinstance(thing, dict):
        for key, value in thing.items():
            yield str(key)
            yield from _strings(value)
    elif isinstance(thing, (list, tuple, set)):
        for value in thing:
            yield from _strings(value)


def _piece_ids(state: State) -> list[str]:
    return sorted(p.id for z in state.zones.values() for p in z.pieces)


class _Stop(Exception):
    """This bot game can't usefully go on."""


def check(game, games: int = 200, max_moves: int = 5000, seconds: float = 8) -> Report:
    problems = shape_problems(game)
    if problems:
        return Report(problems=[{"problem": p} for p in problems])
    path = getattr(game, "__file__", None)
    written = dict.fromkeys([game.NAME, *game.RULES])  # all the English in the game. A dict keeps it in order
    if getattr(game, "FREEFORM", False):
        note = "This game has no fixed rules, so there was nothing to play through."
        return Report(ok=True, note=note, languages=_check_languages(path, written, []))

    found: dict[str, dict] = {}
    lengths = []
    report = Report()
    deadline = time.monotonic() + seconds

    def note(problem: str, **example) -> None:
        entry = found.setdefault(problem, {"problem": problem, "times": 0, "example": example})
        entry["times"] += 1

    for seed in range(games):
        if time.monotonic() > deadline:
            break
        fewest = max(1, game.MIN_PLAYERS)
        count = fewest + seed % (min(game.MAX_PLAYERS, 10) - fewest + 1)
        players = [f"Bot {i + 1}" for i in range(count)]
        at = {"seed": seed, "players": count, "move": 0}
        try:
            state, script = _bot_game(game, players, seed, max_moves, at, note, written)
            lengths.append(at["move"])
            if seed < 20:
                again = new_game(game, players, seed)
                for player, move_id in script:
                    apply_move(game, again, player, move_id)
                if again != state:
                    note("Replaying the same moves gives a different game. Use state.shuffle() or state.rng(), not the random module or the time", **at)
        except _Stop:
            pass
        except Exception as error:
            note(f"The game crashes: {where(error, path)}", **at, traceback=traceback.format_exc())
        report.games_played += 1

    lengths.sort()
    report.problems = list(found.values())
    report.ok = not found and report.games_played > 0
    if lengths:
        report.typical_moves, report.longest_game = lengths[len(lengths) // 2], lengths[-1]
    report.languages = _check_languages(path, written, [f"Bot {i + 1}" for i in range(10)])
    return report


def _bot_game(game, players, seed, max_moves, at, note, written):
    bot = random.Random(seed)
    state = new_game(game, players, seed)
    all_ids = _piece_ids(state)
    if len(set(all_ids)) != len(all_ids):
        note("Two pieces share an id", **at)
        raise _Stop
    script = []
    while (winners := result(game, state)) is None:
        at["move"] += 1
        if at["move"] > max_moves:
            note("The game never ends", **at)
            raise _Stop
        look_closely = at["move"] <= 5 or at["move"] % 25 == 0
        before = json.dumps(state.to_json(), default=repr) if look_closely else None
        options = {p: legal_moves(game, state, p) for p in players}
        shown = status(game, state)
        if look_closely:
            if json.dumps(state.to_json(), default=repr) != before:
                note("moves(), winners() or status() changes the game; only apply() may", **at)
                raise _Stop
            _check_saving(state, at, note)
        _check_secrets(state, options, shown, at, note)
        written.update(dict.fromkeys(_written(state, options, shown, whole_board=look_closely)))

        for player, moves in options.items():
            if len({m.id for m in moves}) != len(moves):
                note("Two moves share an id", **at, player=player)
            if not all(isinstance(m, Move) and isinstance(m.id, str) and isinstance(m.label, str) for m in moves):
                note("Every move must be a Move with a text id and label", **at, player=player)
                raise _Stop
            for m in moves:
                if isinstance(m.target, str) and not (m.target in state.zones and state.zones[m.target].at):
                    note("A move’s target names a zone that isn’t on the board, so nobody could tap it", **at, target=m.target)
        choices = [(p, m) for p, moves in options.items() for m in moves]
        if not choices:
            note("The game gets stuck: nobody can move, but it isn’t over", **at)
            raise _Stop
        # Prefer moves that use a piece, as people do. Pure random play can drag on for thousands of moves.
        useful = [c for c in choices if c[1].piece]
        player, move = bot.choice(useful if useful and bot.random() < 0.9 else choices)
        apply_move(game, state, player, move.id)
        script.append((player, move.id))
        if _piece_ids(state) != all_ids:
            note("Pieces are lost, added or duplicated during play", **at, after=move.label)
            raise _Stop
    if not isinstance(winners, list) or not set(winners) <= set(players):
        note("winners() must return None or a list of player names", **at)
    written.update(dict.fromkeys(_written(state, {}, status(game, state), whole_board=True)))
    return state, script


def _written(state: State, options, shown, whole_board: bool):
    """The game's own words that a screen could show right now."""
    if whole_board:
        for zone in state.zones.values():
            yield zone.label
            for piece in zone.pieces:
                yield from (piece.label, piece.text, piece.sub, *words_in_drawing(piece.svg or ""))
        for drawing in state.art.values():
            yield from words_in_drawing(drawing["svg"])
    for moves in options.values():
        yield from (m.label for m in moves)
    yield from state.log
    yield shown.get("text")


def _check_languages(path: str | None, written, names: list[str]) -> dict[str, dict]:
    """What each language pack for this game leaves out. A gap is shown in English, so it doesn't stop the game."""
    report = {}
    samples = [text for alike in _alike(written, names).values() for text in alike[:20]]
    for code in languages() if path else []:
        if code != ENGLISH:
            pack = game_pack(Path(path), code)
            look_up = Translator(pack.words, names).look_up
            missing = list(_alike(dict.fromkeys(part for text in samples for part in look_up(text)[1]), names))
            report[code] = {"pack": bool(pack.words), "missing": missing[:MOST_LISTED], "more": len(missing[MOST_LISTED:]), "problems": pack.problems}
    return report


def _alike(texts, names: list[str]) -> dict[str, list[str]]:
    """Group texts that differ only in names and numbers, by the English that a pack could use for all of them.

    For example, "{player} draws {n}": ["Bot 1 draws 2", "Bot 2 draws 4"]. A number that is
    always the same stays as it is.
    """
    someone = "|".join(rf"{re.escape(name)}\b" for name in names) or "(?!)"
    groups: dict[str, list[str]] = {}
    for text in texts:
        if text and WORD.search(str(text)):
            groups.setdefault(_with_blanks(str(text), rf"(?P<player>{someone})|(?P<n>-?\d+)"), []).append(str(text))
    return {shape if len(alike) > 1 and "{n" in shape else _with_blanks(alike[0], rf"(?P<player>{someone})"): alike for shape, alike in groups.items()}


def _with_blanks(text: str, pattern: str) -> str:
    seen: dict[str, int] = {}

    def blank(found: re.Match) -> str:
        kind = found.lastgroup
        seen[kind] = seen.get(kind, 0) + 1
        return f"{{{kind}{seen[kind] if seen[kind] > 1 else ''}}}"

    return re.sub(pattern, blank, text)


def _check_saving(state: State, at, note) -> None:
    advice = "Use plain values in vars, secret and data: lists rather than tuples or sets, and text rather than numbers as dictionary keys"
    try:
        same = State.from_json(json.loads(json.dumps(state.to_json()))) == state
    except TypeError as error:
        note(f"The game can’t be saved: {error}. {advice}", **at)
        raise _Stop from None
    if not same:
        note(f"Saving and reloading changes the game. {advice}", **at)
        raise _Stop


def _check_secrets(state: State, options, shown, at, note) -> None:
    """A hidden piece's id must not appear in anything a player could read."""
    public = {*_strings(state.vars), *_strings(state.log), *_strings(state.art), *_strings(shown)}
    for name, zone in state.zones.items():
        if zone.see == "all":
            continue
        place = name.replace(zone.owner, "<player>") if zone.owner else name
        for piece in zone.pieces:
            if piece.id in public:
                note(f"A hidden piece in {place!r} is named in public information (vars, status, log or art)", **at, id=piece.id)
    for player, moves in options.items():
        told = {text for m in moves for text in (m.id, m.label, m.piece)}
        for zone in state.zones.values():
            if not zone.visible_to(player):
                for piece in zone.pieces:
                    if piece.id in told:
                        note("A player’s move list names a piece they can’t see", **at, id=piece.id)


def outside_imports(path: Path) -> list[str]:
    """What a game file needs besides Python itself and table.engine.

    There should be nothing, so that any game can be copied somewhere else as a single file.
    """
    names = []
    for part in ast.walk(ast.parse(path.read_text("utf-8"), str(path))):
        if isinstance(part, ast.Import):
            names += [a.name for a in part.names]
        elif isinstance(part, ast.ImportFrom):
            module = "." * part.level + (part.module or "")
            names += [f"{module}.{a.name}" for a in part.names] if module == "table" else [module]
    return [n for n in names if n != "table.engine" and n.split(".")[0] not in sys.stdlib_module_names]


def check_file(path: Path) -> Report:
    try:
        if outside := outside_imports(path):
            return Report(problems=[{"problem": f"The file imports {', '.join(outside)}. A game must work as a single file, using only Python’s standard library and table.engine"}])
        game = load_game(path)
    except Exception as error:
        return Report(problems=[{"problem": f"The file doesn’t load: {where(error, path)}", "example": {"traceback": traceback.format_exc()}}])
    return check(game)


def describe_pack(about: dict) -> str:
    if not about["pack"]:
        return "no language pack, so the game is shown in English"
    count = len(about["missing"]) + about["more"]
    if not count:
        return "everything the bots saw is translated"
    return "1 text has no translation, so it’s shown in English" if count == 1 else f"{count} texts have no translation, so they’re shown in English"


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--json"]
    if len(args) != 1:
        sys.exit("Usage: python -m table.check games/uno.py")
    report = check_file(Path(args[0]).resolve())
    if "--json" in sys.argv:  # for the table, which reads the last line
        print(json.dumps(asdict(report)))
        sys.exit(0 if report.ok else 1)
    if report.ok:
        print(report.note or f"OK: {report.games_played} bot games, usually {report.typical_moves} moves, at most {report.longest_game}.")
    else:
        print(f"Problems found in {report.games_played} bot games:")
        for p in report.problems:
            example = dict(p.get("example", {}))
            trace = example.pop("traceback", "")
            print(f"\n- {p['problem']}")
            if example:
                print("  first seen: " + ", ".join(f"{k} {v}" for k, v in example.items()))
            if trace:
                print("  " + trace.strip().replace("\n", "\n  "))
    for code, about in report.languages.items():
        print(f"\n{languages()[code]} ({code}): {describe_pack(about)}")
        for line in about["problems"] + (about["missing"] if about["pack"] else []):
            print(f"- {line}")
    sys.exit(0 if report.ok else 1)


if __name__ == "__main__":
    main()
