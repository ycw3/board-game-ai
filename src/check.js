// Plays a game many times with random bots and reports anything that would ruin it at the table.
// Run directly: node src/check.js games/uno.js
import { pathToFileURL } from 'node:url'
import { start, act, legal, result, sees } from './kernel.js'

const pieceIds = s => Object.values(s.zones).flatMap(z => z.items.map(x => x.id))

export function shapeProblems(game) {
  const out = []
  if (!game || typeof game !== 'object') return ['The file must export a game as its default export']
  const { meta } = game
  if (typeof meta?.name !== 'string' || !meta.name) out.push('meta.name is missing')
  if (!Number.isInteger(meta?.min) || !Number.isInteger(meta?.max) || meta.min < 0 || meta.max < Math.max(1, meta.min)) out.push('meta.min and meta.max must be whole numbers of players')
  if (!Array.isArray(meta?.rules) || !meta.rules.length) out.push('meta.rules must list the rules in plain words, so players can confirm them')
  for (const f of ['setup', 'moves', 'apply', 'over']) if (typeof game[f] !== 'function') out.push(`${f}() is missing`)
  return out
}

// Every string a player could read outside the zones themselves.
function* strings(x) {
  if (typeof x === 'string') yield x
  else if (x && typeof x === 'object') for (const [k, v] of Object.entries(x)) { yield k; yield* strings(v) }
}

export function check(game, { games = 200, maxMoves = 5000, ms = 15000 } = {}) {
  const shape = shapeProblems(game)
  if (shape.length) return { ok: false, played: 0, problems: shape.map(problem => ({ problem })) }
  if (game.meta.freeform) return { ok: true, played: 0, problems: [], note: 'This game has no fixed rules, so there was nothing to play through.' }

  const found = new Map()
  const note = (problem, example) => { found.has(problem) ? found.get(problem).times++ : found.set(problem, { problem, times: 1, example }) }
  const lengths = []
  const deadline = Date.now() + ms
  let played = 0
  for (let seed = 0; seed < games && Date.now() < deadline; seed++, played++) {
    const min = Math.max(1, game.meta.min)
    const n = min + (seed % (Math.min(game.meta.max, 10) - min + 1))
    const players = Array.from({ length: n }, (_, i) => `Bot ${i + 1}`)
    let r = seed * 7919 + 1
    const pick = k => (r = (r * 48271) % 2147483647) % k
    let turn = 0
    const at = () => ({ seed, players: n, move: turn })
    try {
      let s = start(game, players, seed)
      const ids = pieceIds(s)
      if (new Set(ids).size !== ids.length) { note('Two pieces share an id', at()); continue }
      const all = [...ids].sort().join()
      const script = []
      while (!result(game, s)) {
        if (++turn > maxMoves) { note('The game never ends', at()); break }
        const watch = turn <= 5 || turn % 25 === 0
        const before = watch && JSON.stringify(s)
        const options = players.map(p => [p, legal(game, s, p)])
        game.info?.(s)
        if (watch && JSON.stringify(s) !== before) { note('moves(), over() or info() changes the game; only apply() may', at()); break }

        // Secrecy: a hidden piece's id must not appear in anything a player is sent.
        const shared = new Set([...strings(s.vars), ...strings(s.log), ...strings(s.art), ...strings(game.info?.(s))])
        for (const [name, z] of Object.entries(s.zones)) for (const { id } of z.items) {
          if (z.see !== 'all' && shared.has(id)) note(`A hidden piece in "${name.replace(/Bot \d+/, '<player>')}" is named in public information (vars, info, log or art)`, { ...at(), id })
        }
        for (const [p, moves] of options) {
          const told = new Set(strings(moves))
          for (const z of Object.values(s.zones)) if (!sees(z, p)) for (const { id } of z.items) if (told.has(id)) note('A player’s move list names a piece they can’t see', { ...at(), id })
          if (new Set(moves.map(m => m.id)).size !== moves.length) note('Two moves share an id', { ...at(), player: p })
          if (moves.some(m => typeof m.id !== 'string' || typeof m.label !== 'string')) note('Every move needs a text id and label', { ...at(), player: p })
        }

        const choices = options.flatMap(([p, moves]) => moves.map(m => [p, m]))
        if (!choices.length) { note('The game gets stuck: nobody can move, but it isn’t over', at()); break }
        // Prefer moves that use a piece, as people do. Pure random play can drag on for thousands of moves.
        const useful = choices.filter(([, m]) => m.item)
        const pool = useful.length && pick(10) ? useful : choices
        const [p, m] = pool[pick(pool.length)]
        s = act(game, s, p, m.id)
        script.push([p, m.id])
        if (pieceIds(s).sort().join() !== all) { note('Pieces are lost, added or duplicated during play', { ...at(), after: m.label }); break }
      }
      const over = result(game, s)
      if (over && (!Array.isArray(over.winners) || over.winners.some(w => !players.includes(w)))) note('over() must return { winners: [player names] }', at())
      if (over) lengths.push(turn)
      if (seed < 20) {
        const again = script.reduce((q, [p, id]) => act(game, q, p, id), start(game, players, seed))
        if (JSON.stringify(again) !== JSON.stringify(s)) note('Replaying the same moves gives a different game. Use the helpers for randomness, not Math.random() or dates', at())
      }
    } catch (e) {
      note(`The game crashes: ${e.message}`, at())
    }
  }
  lengths.sort((a, b) => a - b)
  return { ok: !found.size && played > 0, played, typicalMoves: lengths[lengths.length >> 1] ?? null, longestGame: lengths.at(-1) ?? null, problems: [...found.values()] }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const file = process.argv[2]
  if (!file) { console.error('Usage: npm run check -- games/uno.js'); process.exit(2) }
  let report
  try {
    report = check((await import(pathToFileURL(file).href)).default)
  } catch (e) {
    report = { ok: false, played: 0, problems: [{ problem: `The file doesn’t load: ${e.message}` }] }
  }
  console.log(JSON.stringify(report, null, 1))
  process.exit(report.ok ? 0 : 1)
}
