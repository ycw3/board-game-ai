const COLORS = { red: '#c8102e', yellow: '#ffcf33', green: '#237a3b', blue: '#0b72c4' }
const SYMBOL = { skip: '⊘', reverse: '⇄', wild: 'Wild' }

const card = (id, color, value) => ({
  id, color, value,
  text: SYMBOL[value] ?? value,
  sub: color === 'wild' ? 'any color' : color,
  label: color === 'wild' ? (value === 'wild' ? 'a wild' : 'a wild +4') : `${color} ${value}`,
  fill: COLORS[color] ?? '#1d1a16',
  ink: color === 'yellow' ? '#1d1a16' : '#ffffff',
})
const hand = p => `hand:${p}`
const top = s => s.zones.discard.items.at(-1)
const seat = (s, from, steps) => {
  const n = s.players.length
  return s.players[(((s.players.indexOf(from) + s.vars.direction * steps) % n) + n) % n]
}
const pass = (s, steps = 1) => { s.vars.turn = seat(s, s.vars.turn, steps) }

function draw(s, h, player, count) {
  let drawn = 0
  for (; drawn < count; drawn++) {
    if (!s.zones.deck.items.length) {
      const showing = s.zones.discard.items.pop()
      while (h.move('discard', 'deck'));
      s.zones.discard.items.push(showing)
      h.shuffle('deck')
    }
    if (!h.move('deck', hand(player))) break
  }
  return drawn
}

export default {
  meta: {
    name: 'Uno', min: 2, max: 10,
    rules: [
      'Everyone starts with 7 cards. Play a card that matches the top card’s color, number or symbol.',
      'If you can’t or don’t want to play, draw one card. You may play that card straight away or keep it.',
      '+2 and wild +4 make the next player draw and lose their turn. They can’t be stacked.',
      'You can only play a wild +4 when you have no card of the current color.',
      'With two players, reverse works like skip.',
      'First to empty their hand wins. There’s no need to call “Uno”.',
    ],
  },
  setup(s, h) {
    const items = []
    const add = (color, value) => items.push(card(`c${items.length}`, color, value))
    for (const color of Object.keys(COLORS)) {
      add(color, '0')
      for (const v of ['1', '2', '3', '4', '5', '6', '7', '8', '9', 'skip', 'reverse', '+2']) { add(color, v); add(color, v) }
    }
    for (let i = 0; i < 4; i++) { add('wild', 'wild'); add('wild', '+4') }
    s.zones.deck = { see: 'none', label: 'Deck', layout: 'stack', at: { x: 450, y: 60, w: 330, h: 495 }, items }
    s.zones.discard = { see: 'all', label: 'Discard', layout: 'stack', at: { x: 850, y: 60, w: 330, h: 495 }, items: [] }
    h.shuffle('deck')
    for (const p of s.players) {
      s.zones[hand(p)] = { see: 'owner', owner: p, label: 'Your hand', items: [] }
      for (let i = 0; i < 7; i++) h.move('deck', hand(p))
    }
    do h.move('deck', 'discard'); while (!/^\d$/.test(top(s).value))
    s.vars = { turn: s.players[0], direction: 1, color: top(s).color }
    s.secret.drew = null // [player, card id] while someone decides whether to play the card they drew
  },
  moves(s, p) {
    if (s.vars.turn !== p) return []
    const mine = s.zones[hand(p)].items
    const drew = s.secret.drew?.[0] === p ? s.secret.drew[1] : null
    const hasColor = mine.some(c => c.color === s.vars.color)
    const out = []
    for (const c of drew ? mine.filter(c => c.id === drew) : mine) {
      if (c.color === 'wild') {
        if (c.value === '+4' && hasColor) continue
        for (const [color, fill] of Object.entries(COLORS)) out.push({ id: `${c.id}:${color}`, item: c.id, color, fill, label: `Make it ${color}` })
      } else if (c.color === s.vars.color || c.value === top(s).value) {
        out.push({ id: c.id, item: c.id, label: `Play ${c.label}` })
      }
    }
    out.push(drew ? { id: 'keep', label: 'Keep it' } : { id: 'draw', label: 'Draw a card' })
    return out
  },
  apply(s, p, move, h) {
    if (move.id === 'draw') {
      h.say(`${p} draws a card`)
      if (draw(s, h, p, 1)) s.secret.drew = [p, s.zones[hand(p)].items.at(-1).id]
      else pass(s)
      return
    }
    s.secret.drew = null
    if (move.id === 'keep') return pass(s)
    const c = h.move(hand(p), 'discard', move.item)
    s.vars.color = move.color ?? c.color
    h.say(`${p} plays ${c.label}${move.color ? ` and picks ${move.color}` : ''}`)
    if (c.value === 'reverse') {
      s.vars.direction *= -1
      return pass(s, s.players.length === 2 ? 2 : 1)
    }
    if (c.value === 'skip') return pass(s, 2)
    if (c.value === '+2' || c.value === '+4') {
      const next = seat(s, p, 1)
      h.say(`${next} draws ${draw(s, h, next, Number(c.value[1]))} and misses a turn`)
      return pass(s, 2)
    }
    pass(s)
  },
  over(s) {
    const winner = s.players.find(p => !s.zones[hand(p)].items.length)
    return winner ? { winners: [winner] } : null
  },
  info: s => ({ text: `Color: ${s.vars.color}`, fill: COLORS[s.vars.color] }),
}
