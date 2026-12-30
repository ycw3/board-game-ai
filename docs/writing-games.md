# Writing a game

A game is one Python file, `games/<id>.py`, that describes its pieces and rules. It must work on its own, so you can copy it to another repository: import only `table.engine` and Python’s standard library, and don’t share code between games. The check enforces this.

Writing a game never requires changing anything outside `games/`. Use lowercase letters, numbers and underscores for the id. The server handles shuffling, turns, hidden cards, undo, saving and drawing.

## A complete example

```python
from table.engine import Move, Piece, State, Zone

NAME = "High Card"
MIN_PLAYERS = 2
MAX_PLAYERS = 6
RULES = ["On your turn, play one card.", "The highest card wins. Ties share the win."]


def setup(state: State) -> None:
    deck = [Piece(f"c{i}", text=str(i % 13 + 1), fill="#7a1f3d", data={"value": i % 13 + 1}) for i in range(52)]
    state.zones["deck"] = Zone(see="none", label="Deck", layout="stack", at=[60, 160, 200, 290], pieces=deck)
    state.zones["played"] = Zone(label="Played", at=[320, 160, 1220, 290])
    state.shuffle("deck")
    for player in state.players:
        state.zones[f"hand:{player}"] = Zone(see="owner", owner=player, label="Your hand")
        for _ in range(3):
            state.move("deck", f"hand:{player}")
    state.vars["turn"] = 0


def moves(state: State, player: str) -> list[Move]:
    if state.players[state.vars["turn"]] != player:
        return []
    return [Move(card.id, f"Play {card.text}", piece=card.id) for card in state.zones[f"hand:{player}"].pieces]


def apply(state: State, player: str, move: Move) -> None:
    card = state.move(f"hand:{player}", "played", move.piece)
    card.data["by"] = player
    state.say(f"{player} plays {card.text}")
    state.vars["turn"] += 1


def winners(state: State) -> list[str] | None:
    cards = state.zones["played"].pieces
    if len(cards) < len(state.players):
        return None
    best = max(card.data["value"] for card in cards)
    return [card.data["by"] for card in cards if card.data["value"] == best]


def status(state: State) -> dict:
    return {"text": f"Card {len(state.zones['played'].pieces)} of {len(state.players)}"}
```

## What the file provides

| Part | What it does |
| --- | --- |
| `NAME`, `MIN_PLAYERS`, `MAX_PLAYERS` | The game's name and how many can play |
| `RULES` | The rules in plain words, shown before the game so people can confirm them |
| `setup(state)` | Creates the zones and pieces, and deals |
| `moves(state, player)` | Lists everything this player may do right now, or `[]`. This is what makes a move legal |
| `apply(state, player, move)` | Carries out one of those moves |
| `winners(state)` | `None` while playing, then a list of names. An empty list is a draw |
| `status(state)` | Optional. A short public status: `{"text": ..., "fill": color, "scores": {name: number}}` |
| `SPOILERS` | Optional. Set it to `True` if reading the file would give answers away, as in a quiz |

When a player asks Claude something on their phone, Claude reads this file to explain the rules, along with what the phone shows. Clear labels on pieces, zones and moves make its answers better. With `SPOILERS`, it gets `RULES` and not the file.

Only `setup` and `apply` may change `state`. When everyone acts at once, return moves for each player who hasn't acted yet.

## State

- `state.players`: names in seating order.
- `state.zones`: named places that hold pieces.
- `state.vars`: public facts, such as the turn.
- `state.secret`: anything a player shouldn't know. Claude doesn't see it by default either.

The game is saved as JSON. In `vars`, `secret` and a piece's `data`, use lists rather than tuples or sets, and text rather than numbers as dictionary keys.

These helpers do the work:

- `state.move(source, target, piece_id)` moves a piece, or the top one if you leave out the id. It returns the piece, or `None` if the zone was empty.
- `state.shuffle(zone)` shuffles a zone. For dice and other chance, use `state.rng()`, which works like Python's `random`: `state.rng().randint(1, 6)`. Don't use the `random` module or the time, because undo and replay depend on this.
- `state.say(text)` adds to the public play-by-play. Never name a hidden piece.

## Zones

| Field | Meaning |
| --- | --- |
| `see` | Who can see the pieces: `"all"` (default), `"owner"` or `"none"`. Everyone else gets only the count |
| `owner` | A player's name |
| `at` | `[x, y, width, height]` on the big screen, which is 1600 wide and 650 high. Leave about 30 below for the label. Zones without `at` appear only on their owner's phone |
| `layout` | `"row"` (default), `"stack"` (only the top shows), `"grid"` (set `cols`), `"up"` (fills from the bottom; set `slots`), or `"free"` (each piece has its own `x` and `y`, measured from the zone) |
| `label`, `fill` | A caption and a background color |

The last piece in `zone.pieces` is the top one.

## Pieces

Each needs a unique `id`. It must not hint at what the piece is, so use `c17`, not `red-7`. To draw it, set `text`, `sub` (small text), `fill`, `ink` and `shape` (`"card"`, `"tile"` or `"disc"`), or `svg` for a full picture. Set `label` to what you'd say aloud, such as "red 7".

Put facts your rules need in `data`. It never leaves the server. Everything else is sent to everyone who can see the piece.

## Moves

`Move(id, label)` becomes a button on the phone. Add `piece` with a piece's id to make that piece tappable instead, whether it's in the player's hand or on the shared board. If a piece has several moves, the phone asks which one. Anything in `data` comes back to `apply` and is never sent to phones.

If a move lands somewhere on the board, set `target` to that place, so people can tap it. Use a zone's name, or `[x, y, width, height]` for a spot such as one square:

- **With `piece`:** the player taps the piece, the places it can go light up, and they tap one. If only one piece can move, it's picked already.
- **Without `piece`:** the place lights up straight away, such as a column in Connect Four.

Give every move of a piece a `target`, or none of them. `games/checkers.py` and `games/connect_four.py` are examples.

Phones zoom in on the part of the board in use, and keep it small while the player holds cards unless something on it can be tapped. Anything people tap should be at least 80 wide if the game uses about 650 of the board's width, and 160 if it uses about 1300.

## Solo games

Set `MIN_PLAYERS` and `MAX_PLAYERS` to 1. Return `[]` from `winners` when the player loses, which shows as "Game over", and put the details in `status`, such as "4 pegs left". The player can undo from their phone. `games/peg_solitaire.py` is a short example.

## Other languages

Write games in English. Everyone can choose a language on their own screen, and a language pack beside the game, `games/<id>.<language>.json`, gives the translations. It's optional, and anything it leaves out is shown in English. This one would be `games/high_card.ko.json`:

```json
{
  "High Card": "하이 카드",
  "On your turn, play one card.": "자기 차례에 카드를 1장 내세요.",
  "The highest card wins. Ties share the win.": "가장 높은 카드가 이겨요. 같으면 함께 이겨요.",
  "Deck": "카드 더미",
  "Played": "낸 카드",
  "Your hand": "내 카드",
  "Play {card}": "{card} 내기",
  "{player} plays {card}": "{player}님이 {card} 카드를 냈어요",
  "Card {n} of {n2}": "카드 {n}/{n2}"
}
```

The left side is the finished English exactly as the game shows it, not the Python that makes it. Blanks stand for the parts that change:

| Blank | Matches |
| --- | --- |
| `{player}` | Someone's name. Names are never translated |
| `{n}` | A number |
| Anything else, such as `{card}` | Any other words, which are then looked up in the pack too |

- For two of a kind, add a number: `{player2}`, `{n2}`.
- When several entries fit, the one with the most words of its own is used, so `{player} plays {card} and picks {color}` comes before `{player} plays {card}`.
- For a list such as "2 wood, 1 brick", add `"{one}, {rest}": "{one}, {rest}"` and an entry for each part. `games/qatan.ko.json` is an example.
- In Korean, write both forms of an ending that depends on the word before it: `은(는)`, `이(가)`, `을(를)`, `과(와)` or `(으)로`. The right one is chosen. After a name, `님` avoids the question.

To write a pack, run the check below. For a language with no pack it says so, and Claude's `check_game` tool lists every text the bots saw, with the blanks already in place. Once there's a pack, both list only what's missing. Bots don't see everything, so look through the game file for the rest. In a game with no fixed rules only the name and rules are listed.

The game's wording is the link between the two files, so when you change a game's English, change its packs too.

## Checking it

```bash
python -m table.check games/<id>.py
```

Bots play up to 200 games and report crashes with their line number, dead ends, games that never end, lost pieces and leaked ids. They can't tell whether the rules are right, or whether a message gives away a card in words, so check those yourself. In games that are hard to survive, random bots lose early and may never reach the end, so play one through yourself before relying on it.

Pieces can't be created or destroyed during play. Put spare ones in a supply zone and move them.
