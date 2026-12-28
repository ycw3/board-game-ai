# Writing a game

A game is one file, `games/<id>.js`, that describes its pieces and rules. The server handles shuffling, turns, hidden cards, undo, saving and drawing.

## A complete example

```js
// Everyone turns over one card. Highest wins.
export default {
  meta: { name: 'High Card', min: 2, max: 6, rules: ['On your turn, play one card.', 'The highest card wins. Ties share the win.'] },
  setup(s, h) {
    s.zones.deck = {
      see: 'none', label: 'Deck', layout: 'stack', at: { x: 60, y: 160, w: 200, h: 290 },
      items: Array.from({ length: 52 }, (_, i) => ({ id: `c${i}`, value: i % 13 + 1, text: String(i % 13 + 1), fill: '#7a1f3d' })),
    }
    s.zones.played = { see: 'all', label: 'Played', layout: 'row', at: { x: 320, y: 160, w: 1220, h: 290 }, items: [] }
    h.shuffle('deck')
    for (const p of s.players) {
      s.zones[`hand:${p}`] = { see: 'owner', owner: p, label: 'Your hand', items: [] }
      for (let i = 0; i < 3; i++) h.move('deck', `hand:${p}`)
    }
    s.vars.turn = 0
  },
  moves(s, p) {
    if (s.players[s.vars.turn] !== p) return []
    return s.zones[`hand:${p}`].items.map(c => ({ id: c.id, item: c.id, label: `Play ${c.text}` }))
  },
  apply(s, p, move, h) {
    const card = h.move(`hand:${p}`, 'played', move.item)
    card.by = p
    h.say(`${p} plays ${card.text}`)
    s.vars.turn++
  },
  over(s) {
    const cards = s.zones.played.items
    if (cards.length < s.players.length) return null
    const best = Math.max(...cards.map(c => c.value))
    return { winners: cards.filter(c => c.value === best).map(c => c.by) }
  },
  info: s => ({ text: `Card ${s.zones.played.items.length} of ${s.players.length}` }),
}
```

## What the file provides

| Part | What it does |
| --- | --- |
| `meta` | `name`, `min` and `max` players, and `rules`: the rules in plain words, shown before the game so people can confirm them |
| `setup(s, h)` | Creates the zones and pieces, and deals |
| `moves(s, player)` | Lists everything this player may do right now, or `[]`. This is what makes a move legal |
| `apply(s, player, move, h)` | Carries out one of those moves |
| `over(s)` | `null` while playing, then `{ winners: [names] }`. An empty list is a draw |
| `info(s)` | Optional. A short public status: `{ text, fill, scores: { name: number } }` |

Only `setup` and `apply` may change `s`. When everyone acts at once, return moves for each player who hasn't acted yet.

## State

- `s.players`: names in seating order.
- `s.zones`: named places that hold pieces.
- `s.vars`: public facts, such as the turn.
- `s.secret`: anything a player shouldn't know. Claude doesn't see it by default either.

State is saved as JSON, so use only plain values.

## Zones

| Field | Meaning |
| --- | --- |
| `see` | Who can see the pieces: `'all'`, `'owner'` or `'none'`. Everyone else gets only the count |
| `owner` | A player's name |
| `at` | `{ x, y, w, h }` on the big screen, which is 1600 wide and 650 high. Leave about 30 below for the label. Zones without `at` appear only on their owner's phone |
| `layout` | `'row'` (default), `'stack'` (only the top shows), `'grid'` (set `cols`), `'up'` (fills from the bottom; set `slots`), or `'free'` (each piece has its own `x` and `y`, measured from the zone) |
| `label`, `fill` | A caption and a background color |

The last piece in `items` is the top one.

## Pieces

Each needs a unique `id`. It must not hint at what the piece is, so use `c17`, not `red-7`. To draw it, set `text`, `sub` (small text), `fill`, `ink` and `shape` (`'card'`, `'tile'` or `'disc'`), or `svg` for a full picture. Set `label` to what you'd say aloud, such as "red 7". Add any other fields your rules need.

Everyone who can see a piece receives all of its fields, so don't put secrets on one.

## Moves

Each needs a unique `id` and a `label`. Add `item` with a piece's id to make that card tappable on the phone. If a card has several moves, the phone asks which one. Moves without an `item` in the player's hand become buttons. Extra fields are passed back to `apply`.

## Helpers

- `h.move(from, to, id)` moves a piece, or the top one if you leave out `id`. It returns the piece, or `null` if there was none.
- `h.shuffle(zone)` and `h.int(n)` are the only sources of randomness. Don't use `Math.random()` or dates, because undo and replay depend on this.
- `h.say(text)` adds to the public play-by-play. Never name a hidden piece.

## Checking it

```bash
npm run check -- games/<id>.js
```

Bots play up to 200 games and report crashes, dead ends, games that never end, lost pieces and leaked ids. They can't tell whether the rules are right, or whether a message gives away a card in words, so check those yourself.

Pieces can't be created or destroyed during play. Put spare ones in a supply zone and move them.
