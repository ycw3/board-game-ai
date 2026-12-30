"""Language packs: what's on each screen, in the language that device chose.

The pages, the server and the games are all written in English. A pack is a JSON file
that pairs that English with a translation:

    languages/ko.json       the pages and the server's messages
    games/<id>.ko.json      one game

Words are translated just before they're sent to a device. The game itself never
changes, so people at the same table can each use their own language. Anything without a
translation is shown in English.

The English may have blanks, as in "{player} plays {card}":

    {player}         the name of someone at the table, which is never translated
    {n}              a number
    {anything else}  any other words, which are translated too

For two of a kind, add a number: {player2}, {n2}.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from html import escape, unescape
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent / "languages"
ENGLISH = "en"  # what everything is written in, so it needs no pack
OWN_NAME = "Name of this language"  # the entry in languages/*.json that says what to call it in the list

BLANK = re.compile(r"\{([a-z]+\d*)\}")
WORD = re.compile(r"[A-Za-z]{2}")  # text with nothing like this, such as "7" or "K♠", needs no translation
DRAWN_WORDS = re.compile(r"(<(?:text|tspan)\b[^>]*>)([^<]+)")

Translate = Callable[[str], str]


# ---- reading packs ----


@dataclass(frozen=True, eq=False)
class Pack:
    words: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def read_pack(path: Path) -> Pack:
    """The pack in a file, or an empty one. The file is only read again after it changes."""
    try:
        about = path.stat()
    except FileNotFoundError:
        return Pack()
    return _read(path, about.st_mtime_ns, about.st_size)


@lru_cache(maxsize=200)
def _read(path: Path, changed: int, size: int) -> Pack:
    pairs: list[tuple] = []

    def keep_all(found: list[tuple]) -> dict:
        pairs[:] = found  # the outermost { } is read last
        return dict(found)

    try:
        if not isinstance(json.loads(path.read_text("utf-8"), object_pairs_hook=keep_all), dict):
            raise ValueError('it must be one { } of "English": "translation" pairs')
    except (OSError, ValueError) as error:
        return Pack(problems=[f"{path.name} can’t be read: {error}"])
    words, problems = {}, []
    for english, translation in pairs:
        if problem := _pair_problem(english, translation, words):
            problems.append(f"{path.name}, {english!r}: {problem}")
        else:
            words[english] = translation
    return Pack(words, problems)


def _pair_problem(english: str, translation: object, words: dict) -> str | None:
    if english in words:
        return "this is in the file twice"
    if not isinstance(translation, str) or not translation:
        return "the translation must be text"
    blanks = BLANK.findall(english)
    if len(set(blanks)) != len(blanks):
        return "two blanks have the same name. Add a number, such as {player2}"
    if blanks and not re.search(r"\S", BLANK.sub("", english)):
        return "it needs some words or punctuation besides the blanks"
    if extra := set(BLANK.findall(translation)) - set(blanks):
        return f"the translation has a blank the English doesn’t: {', '.join(sorted(extra))}"
    return None


def languages() -> dict[str, str]:
    """Every language people can choose, and what it calls itself."""
    packs = {path.stem: read_pack(path).words for path in sorted(FOLDER.glob("*.json"))}
    return {ENGLISH: "English", **{code: words.get(OWN_NAME, code) for code, words in packs.items()}}


def closest(wanted: object) -> str:
    """The language to use for what a browser asks for, such as "ko-KR"."""
    code = str(wanted or "")
    return next((c for c in (code, code.split("-")[0].lower()) if c in languages()), ENGLISH)


def page_words(language: str) -> dict[str, str]:
    return {} if language == ENGLISH else read_pack(FOLDER / f"{language}.json").words


def game_pack(game_file: Path, language: str) -> Pack:
    """The pack that sits beside a game file."""
    return Pack() if language == ENGLISH else read_pack(game_file.with_name(f"{game_file.stem}.{language}.json"))


def pack_problems(game_file: Path) -> list[str]:
    """Mistakes in the packs a game is shown with. The rest of each pack still works."""
    return [p for code in languages() if code != ENGLISH for pack in (read_pack(FOLDER / f"{code}.json"), game_pack(game_file, code)) for p in pack.problems]


# ---- translating ----


def translator(language: str, game_file: Path, names: Iterable[str]) -> Translate:
    """Something to call with English text to get it in this language. `names` are the people at the table."""
    if language == ENGLISH:
        return str
    return _translator(read_pack(FOLDER / f"{language}.json"), game_pack(game_file, language), frozenset(names))


@lru_cache(maxsize=50)
def _translator(pages: Pack, game: Pack, names: frozenset[str]) -> Translator:
    return Translator({**pages.words, **game.words}, names)


class Translator:
    def __init__(self, words: dict[str, str], names: Iterable[str]) -> None:
        self.words = words
        self.names = set(names)
        # Try the English with the most words of its own first, so "{player} plays {card} and picks
        # {color}" is tried before "{player} plays {card}".
        with_blanks = sorted((e for e in words if BLANK.search(e)), key=lambda e: -len(BLANK.sub("", e)))
        self.patterns = [(self._pattern(english), words[english]) for english in with_blanks]
        self.remembered: dict[str, tuple[str, list[str]]] = {}

    def __call__(self, text: str) -> str:
        return self.look_up(str(text))[0]

    def look_up(self, text: str) -> tuple[str, list[str]]:
        """The translation, and whichever parts of the text had none."""
        if text not in self.remembered:
            if len(self.remembered) > 5000:
                self.remembered.clear()
            self.remembered[text] = self._work_out(text)
        return self.remembered[text]

    def _work_out(self, text: str) -> tuple[str, list[str]]:
        if text in self.names:
            return text, []
        if text in self.words:
            return with_endings(self.words[text]), []
        nearly = None
        for pattern, translation in self.patterns:
            if match := pattern.fullmatch(text):
                filled = {blank: (value, []) if _kind(blank) in ("player", "n") else self.look_up(value) for blank, value in match.groupdict().items()}
                missing = [part for _, parts in filled.values() for part in parts]
                answer = with_endings(BLANK.sub(lambda blank: filled[blank[1]][0], translation)), missing
                if not missing:
                    return answer
                nearly = nearly or answer
        return nearly or (text, [text] if WORD.search(text) else [])

    def _pattern(self, english: str) -> re.Pattern:
        someone = "|".join(map(re.escape, self.names)) or "(?!)"  # (?!) matches nothing
        kinds = {"player": someone, "n": r"-?\d+"}
        # Splitting on the blanks gives plain text and blank names in turn.
        parts = BLANK.split(english)
        return re.compile("".join(f"(?P<{part}>{kinds.get(_kind(part), '.+?')})" if i % 2 else re.escape(part) for i, part in enumerate(parts)), re.DOTALL)


def _kind(blank: str) -> str:
    return blank.rstrip("0123456789")


def in_drawing(svg: str, translate: Translate) -> str:
    """The same picture, with the words written on it translated."""
    return DRAWN_WORDS.sub(lambda found: found[1] + escape(translate(unescape(found[2]))), svg)


def words_in_drawing(svg: str) -> list[str]:
    return [unescape(words) for _, words in DRAWN_WORDS.findall(svg)]


# ---- Korean endings ----
#
# Some Korean endings depend on whether the word before them ends in a consonant. A pack
# gives both, such as 을(를), and this keeps the right one. After a word in another alphabet
# both stay, which is how Korean usually writes it when it can't tell.

ENDINGS = {"은(는)": ("은", "는"), "이(가)": ("이", "가"), "을(를)": ("을", "를"), "과(와)": ("과", "와"), "(으)로": ("으로", "로")}
BEFORE_ENDING = re.compile(rf"([가-힣0-9])([”’\"')]*)({'|'.join(map(re.escape, ENDINGS))})")
DIGITS = "영일이삼사오육칠팔구"  # how 0 to 9 are said


def with_endings(text: str) -> str:
    def choose(found: re.Match) -> str:
        letter, quotes, both = found.groups()
        spoken = DIGITS[int(letter)] if letter.isdigit() else letter
        last_sound = (ord(spoken) - ord("가")) % 28  # 0 means it ends in a vowel, and 8 means ㄹ
        after_consonant, after_vowel = ENDINGS[both]
        vowel = last_sound == 0 or (both == "(으)로" and last_sound == 8)
        return letter + quotes + (after_vowel if vowel else after_consonant)

    return BEFORE_ENDING.sub(choose, text) if "(" in text else text
