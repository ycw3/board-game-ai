// The rules engine every game runs on. It owns randomness, legality and secrecy,
// so a game file only has to describe its pieces and rules.
// Game state: { players, zones: {name: {see, owner, items, ...}}, vars, secret, art, log }

function random(s) {
  s._r = (s._r + 0x6d2b79f5) | 0
  let t = Math.imul(s._r ^ (s._r >>> 15), 1 | s._r)
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
  return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32
}

function zone(s, name) {
  if (!Object.hasOwn(s.zones, name)) throw Error(`There is no zone called "${name}"`)
  return s.zones[name]
}

// Helpers handed to a game's setup() and apply(). All randomness goes through these,
// which keeps games replayable and undo honest.
export const helpers = s => ({
  int: n => Math.floor(random(s) * n),
  shuffle(name) {
    const a = zone(s, name).items
    for (let i = a.length - 1; i > 0; i--) {
      const j = Math.floor(random(s) * (i + 1))
      ;[a[i], a[j]] = [a[j], a[i]]
    }
  },
  // Moves one piece: the named one, or the top (last) one. Returns it, or null if there was none.
  move(from, to, id) {
    const src = zone(s, from).items
    const dest = zone(s, to).items
    const i = id == null ? src.length - 1 : src.findIndex(x => x.id === id)
    if (i < 0) return null
    const [piece] = src.splice(i, 1)
    dest.push(piece)
    return piece
  },
  // Adds a line to the public play-by-play. Never mention a hidden piece here.
  say(text) {
    s.log.push(String(text))
    if (s.log.length > 20) s.log.shift()
  },
})

export function start(game, players, seed) {
  const s = { _r: seed | 0, players: [...players], zones: {}, vars: {}, secret: {}, art: {}, log: [] }
  game.setup(s, helpers(s))
  return s
}

export const result = (game, s) => game.over(s) || null
export const legal = (game, s, player) => (result(game, s) ? [] : game.moves(s, player))

// Returns the new state and leaves the old one untouched, so a move that throws changes nothing.
export function act(game, s, player, moveId) {
  const move = legal(game, s, player).find(m => m.id === moveId)
  if (!move) throw Object.assign(Error('That move isn’t allowed right now.'), { illegal: true })
  const next = structuredClone(s)
  game.apply(next, player, move, helpers(next))
  return next
}

export const sees = (z, player) => z.see === 'all' || (z.see === 'owner' && player != null && z.owner === player)

// What one device may know. `player` is null for the big screen.
// Hidden zones are sent as a count only: no ids, so nobody can track a card through a shuffle.
export function view(game, s, player = null) {
  const zones = {}
  for (const [name, z] of Object.entries(s.zones)) {
    const { items, ...rest } = z
    const open = sees(z, player)
    zones[name] = { ...rest, count: items.length, items: open ? (z.layout === 'stack' ? items.slice(-3) : items) : null }
  }
  return {
    players: s.players,
    zones,
    art: s.art,
    log: s.log.slice(-6),
    info: game.info?.(s) ?? {},
    over: result(game, s),
    waitingFor: s.players.filter(p => legal(game, s, p).length),
    moves: player != null && s.players.includes(player) ? legal(game, s, player) : [],
  }
}
