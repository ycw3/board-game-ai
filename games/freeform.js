// A blank table with no rules. Claude adds zones and pieces with edit_board and runs the game by hand.
// Players may put a piece from their hand into any zone marked drop, or take the top piece of any zone marked take.
export default {
  meta: { name: 'Blank table', min: 0, max: 12, freeform: true, rules: ['There are no fixed rules. Claude sets up the table and runs the game.'] },
  setup(s) {
    for (const p of s.players) s.zones[`hand:${p}`] = { see: 'owner', owner: p, label: 'Your hand', items: [] }
  },
  moves(s, p) {
    const zones = Object.entries(s.zones)
    const out = []
    for (const item of s.zones[`hand:${p}`]?.items ?? []) for (const [name, z] of zones) if (z.drop) out.push({ id: `drop:${item.id}:${name}`, item: item.id, to: name, label: `Put on ${z.label ?? name}` })
    for (const [name, z] of zones) if (z.take && z.items.length) out.push({ id: `take:${name}`, from: name, label: `Take from ${z.label ?? name}` })
    return out
  },
  apply(s, p, move, h) {
    const hand = `hand:${p}`
    if (move.from) { h.move(move.from, hand); return h.say(`${p} takes from ${s.zones[move.from].label ?? move.from}`) }
    h.move(hand, move.to, move.item)
    h.say(`${p} puts a piece on ${s.zones[move.to].label ?? move.to}`)
  },
  over: () => null,
}
