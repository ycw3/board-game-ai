import test from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync } from 'node:fs'
import { check } from '../src/check.js'
import { act, helpers, legal, start, view } from '../src/kernel.js'
import uno from '../games/uno.js'
import four from '../games/connect-four.js'

for (const file of readdirSync(new URL('../games', import.meta.url))) {
  test(`${file} survives bot play`, async () => {
    const report = check((await import(`../games/${file}`)).default, { games: 100 })
    assert.deepEqual(report.problems, [])
    assert.ok(report.ok)
  })
}

// Everyone chooses at once, and bids stay secret until all are in.
const bidding = {
  meta: { name: 'Bidding', min: 2, max: 3, rules: ['Highest bid takes the prize.'] },
  setup(s, h) {
    let n = 0
    const suit = () => Array.from({ length: 6 }, (_, i) => ({ id: `b${n++}`, text: String(i + 1), value: i + 1 }))
    s.zones.prizes = { see: 'none', items: suit() }
    s.zones.up = { see: 'all', items: [] }
    s.zones.used = { see: 'all', items: [] }
    s.vars.score = Object.fromEntries(s.players.map(p => [p, 0]))
    for (const p of s.players) { s.zones[`hand:${p}`] = { see: 'owner', owner: p, items: suit() }; s.zones[`bid:${p}`] = { see: 'owner', owner: p, items: [] } }
    h.shuffle('prizes'); h.move('prizes', 'up')
  },
  moves: (s, p) => (s.zones[`bid:${p}`].items.length ? [] : s.zones[`hand:${p}`].items.map(c => ({ id: c.id, item: c.id, label: `Bid ${c.text}` }))),
  apply(s, p, m, h) {
    h.move(`hand:${p}`, `bid:${p}`, m.item)
    if (s.players.some(q => !s.zones[`bid:${q}`].items.length)) return
    const bids = s.players.map(q => [q, s.zones[`bid:${q}`].items[0].value]), high = Math.max(...bids.map(b => b[1])), best = bids.filter(b => b[1] === high)
    if (best.length === 1) { s.vars.score[best[0][0]] += s.zones.up.items.reduce((t, x) => t + x.value, 0); while (h.move('up', 'used')); }
    for (const q of s.players) h.move(`bid:${q}`, 'used')
    h.move('prizes', 'up')
  },
  over: s => (s.players.every(p => !s.zones[`hand:${p}`].items.length) ? { winners: s.players.filter(p => s.vars.score[p] === Math.max(...Object.values(s.vars.score))) } : null),
}
test('games where everyone moves at once work, and bids stay secret', () => {
  assert.deepEqual(check(bidding).problems, [])
  let s = start(bidding, ['Ann', 'Ben'], 1)
  assert.deepEqual(view(bidding, s).waitingFor, ['Ann', 'Ben'])
  const [m] = legal(bidding, s, 'Ann')
  s = act(bidding, s, 'Ann', m.id)
  assert.deepEqual(view(bidding, s).waitingFor, ['Ben'])
  assert.equal(view(bidding, s, 'Ben').zones['bid:Ann'].items, null)
  assert.ok(!JSON.stringify(view(bidding, s, 'Ben')).includes(`"${m.id}"`))
})

const broken = {
  'named in public information': { ...uno, apply(s, ...a) { uno.apply(s, ...a); s.vars.peek = s.zones.deck.items.at(-1)?.id } },
  'names a piece they can’t see': { ...uno, moves: (s, p) => uno.moves(s, p).map((m, i) => (i ? m : { ...m, hint: s.zones.deck.items[0]?.id })) },
  'lost, added or duplicated': { ...uno, apply(s, p, m, h) { uno.apply(s, p, m, h); if (m.item) s.zones.discard.items.shift() } },
  'gives a different game': { ...uno, apply(s, ...a) { uno.apply(s, ...a); s.vars.x = Math.random() } },
  'gets stuck': { ...four, moves: (s, p) => (p === 'Bot 2' ? [] : four.moves(s, p)) },
  'never ends': { meta: { name: 'Loop', min: 2, max: 2, rules: ['x'] }, setup() {}, moves: () => [{ id: 'a', label: 'a' }], apply() {}, over: () => null },
  'only apply() may': { ...four, moves(s, p) { s.vars.count = (s.vars.count ?? 0) + 1; return four.moves(s, p) } },
  'crashes': { ...four, apply() { throw Error('oops') } },
  'meta.rules': { ...four, meta: { ...four.meta, rules: [] } },
}
for (const [expected, game] of Object.entries(broken)) {
  test(`the checker catches: ${expected}`, () => {
    const report = check(game, { games: 10, maxMoves: 600 })
    assert.equal(report.ok, false)
    assert.ok(report.problems.some(p => p.problem.includes(expected)), JSON.stringify(report.problems))
  })
}

// Uno situations set up by hand, so the rules are checked against what the rules list says.
function unoWith({ players = ['Ann', 'Ben', 'Cy'], hands, top, color = top.split(' ')[0] }) {
  const s = start(uno, players, 7)
  const all = Object.values(s.zones).flatMap(z => z.items.splice(0))
  const take = name => all.splice(all.findIndex(c => c.label === name), 1)[0]
  s.zones.discard.items.push(take(top))
  for (const [p, names] of Object.entries(hands)) s.zones[`hand:${p}`].items.push(...names.map(take))
  s.zones.deck.items = all
  s.vars.color = color
  return s
}
const labels = (s, p) => legal(uno, s, p).map(m => m.label)
const play = (s, p, label) => act(uno, s, p, legal(uno, s, p).find(m => m.label === label).id)
const count = (s, p) => s.zones[`hand:${p}`].items.length

test('Uno: matching, and wild +4 only without the current color', () => {
  const others = { Ben: ['blue 1'], Cy: ['blue 2'] }
  let s = unoWith({ top: 'red 5', hands: { Ann: ['red 9', 'green 5', 'blue 8', 'a wild +4'], ...others } })
  assert.deepEqual(labels(s, 'Ann'), ['Play red 9', 'Play green 5', 'Draw a card'])
  assert.deepEqual(labels(s, 'Ben'), [])
  s = unoWith({ top: 'red 5', hands: { Ann: ['blue 8', 'a wild +4'], ...others } })
  assert.equal(labels(s, 'Ann').filter(l => l.startsWith('Make it')).length, 4)
  s = play(s, 'Ann', 'Make it green')
  assert.deepEqual([s.vars.color, count(s, 'Ben'), s.vars.turn], ['green', 5, 'Cy'])
})
test('Uno: skip, reverse and +2', () => {
  const hands = { Ann: ['red skip', 'red reverse', 'red +2', 'red 1'], Ben: ['blue 1', 'red 3'], Cy: ['blue 2', 'red 4'] }
  const s = unoWith({ top: 'red 5', hands })
  assert.equal(play(s, 'Ann', 'Play red skip').vars.turn, 'Cy')
  assert.equal(play(s, 'Ann', 'Play red reverse').vars.turn, 'Cy')
  const plus = play(s, 'Ann', 'Play red +2')
  assert.deepEqual([plus.vars.turn, count(plus, 'Ben')], ['Cy', 4])
  const two = unoWith({ players: ['Ann', 'Ben'], top: 'red 5', hands: { Ann: ['red reverse', 'red 1'], Ben: ['blue 1'] } })
  assert.equal(play(two, 'Ann', 'Play red reverse').vars.turn, 'Ann')
})
test('Uno: a drawn card can be played or kept, and nothing else', () => {
  let s = unoWith({ top: 'red 5', hands: { Ann: ['red 9', 'blue 8'], Ben: ['blue 1'], Cy: ['blue 2'] } })
  const i = s.zones.deck.items.findIndex(c => c.label === 'red 2')
  s.zones.deck.items.push(...s.zones.deck.items.splice(i, 1))
  s = play(s, 'Ann', 'Draw a card')
  assert.deepEqual(labels(s, 'Ann'), ['Play red 2', 'Keep it'])
  s = play(s, 'Ann', 'Keep it')
  assert.deepEqual([s.vars.turn, count(s, 'Ann')], ['Ben', 3])
})
test('Uno: the discard pile is reshuffled when the deck runs out', () => {
  let s = unoWith({ top: 'red 5', hands: { Ann: ['blue 8'], Ben: ['blue 1'], Cy: ['blue 2'] } })
  s.zones.discard.items.unshift(...s.zones.deck.items.splice(0))
  s = play(s, 'Ann', 'Draw a card')
  assert.deepEqual([count(s, 'Ann'), s.zones.discard.items.length, s.zones.discard.items[0].label], [2, 1, 'red 5'])
})
test('a move that isn’t legal changes nothing', () => {
  const s = start(uno, ['Ann', 'Ben'], 3)
  const before = JSON.stringify(s)
  assert.throws(() => act(uno, s, 'Ben', 'draw'), { illegal: true })
  assert.equal(JSON.stringify(s), before)
  assert.throws(() => helpers(s).move('deck', 'nowhere'), /no zone/)
})
