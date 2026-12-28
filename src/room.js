// One table of players: seats, the current game, undo history and saving.
// Players and Claude both change the game through here, so every device always sees the same thing.
import { EventEmitter } from 'node:events'
import { randomBytes, randomInt } from 'node:crypto'
import { execFile } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, readdirSync, renameSync, statSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { act, helpers, legal, result, sees, start, view } from './kernel.js'
import { shapeProblems } from './check.js'

const CHECKER = fileURLToPath(new URL('./check.js', import.meta.url))
const MAX_SEATS = 12
const UNDO_LIMIT = 200
const SAVED_UNDO = 30
const NAME = /^[\p{L}\p{N}][\p{L}\p{N} .'’-]{0,15}$/u
const ZONE = /^[\p{L}\p{N}][\p{L}\p{N} .'’:_-]{0,59}$/u

const fail = text => { throw Object.assign(Error(text), { friendly: true }) }

export class Room extends EventEmitter {
  constructor({ gamesDir, dataDir, checkMs = 40000 }) {
    super()
    this.gamesDir = gamesDir
    this.checkMs = checkMs
    this.file = path.join(dataDir, 'session.json')
    mkdirSync(dataDir, { recursive: true })
    this.seats = [] // { name, key, online }
    this.game = null
    this.gameId = null
    this.state = null
    this.history = []
    this.round = 0
    this.notices = []
    this.highlight = null
    this.errors = []
  }

  // ---- saving ----
  async restore(defaultGame) {
    let saved = null
    try { saved = JSON.parse(readFileSync(this.file, 'utf8')) } catch (e) { if (e.code !== 'ENOENT') this.report(`The saved game couldn’t be read: ${e.message}`) }
    try {
      await this.install(saved?.gameId ?? defaultGame)
      if (saved) {
        this.seats = saved.seats.map(s => ({ ...s, online: 0 }))
        this.state = saved.state
        this.history = saved.history
        this.round = saved.round
        this.notices = saved.notices
      }
    } catch (e) {
      this.report(`Couldn’t load the last game: ${e.message}`)
      if (saved?.gameId !== defaultGame) await this.install(defaultGame)
    }
  }
  save() {
    clearTimeout(this.timer)
    this.timer = null
    const { gameId, state, round, notices } = this
    const seats = this.seats.map(({ name, key }) => ({ name, key }))
    writeFileSync(`${this.file}.tmp`, JSON.stringify({ gameId, state, round, notices, seats, history: this.history.slice(-SAVED_UNDO) }), { mode: 0o600 })
    renameSync(`${this.file}.tmp`, this.file)
  }
  changed() {
    this.timer ??= setTimeout(() => this.save(), 300)
    this.emit('change')
  }
  report(text) {
    this.errors.push(text)
    if (this.errors.length > 10) this.errors.shift()
    console.error(text)
  }

  // ---- seats ----
  get phase() { return !this.state ? 'lobby' : result(this.game, this.state) ? 'over' : 'playing' }
  seat(name) { return this.seats.find(s => s.name === name) }
  bySeatKey(key) { return typeof key === 'string' && key ? this.seats.find(s => s.key === key) : undefined }
  playing(name) { return !!this.state && this.state.players.includes(name) }

  join(rawName) {
    const name = String(rawName ?? '').normalize('NFC').trim().replace(/\s+/g, ' ')
    if (!NAME.test(name) || name in {}) fail('Use a name of up to 16 letters or numbers.')
    const key = randomBytes(16).toString('hex')
    const taken = this.seats.find(s => s.name.toLowerCase() === name.toLowerCase())
    if (taken?.key) fail(`${taken.name} is already taken. Try another name.`)
    if (taken) taken.key = key
    else {
      if (this.seats.length >= MAX_SEATS) fail('The table is full.')
      this.seats.push({ name, key, online: 0 })
    }
    this.changed()
    return taken ?? this.seats.at(-1)
  }
  // Frees a seat. Mid-game the hand stays put, and whoever joins next under that name picks it up.
  remove(name) {
    const seat = this.seat(name) ?? fail(`There is no player called ${name}.`)
    if (this.playing(name) && this.phase === 'playing') seat.key = null
    else this.seats = this.seats.filter(s => s !== seat)
    this.emit('unseat', name)
    this.changed()
    return this.seat(name) ? `${name}’s seat is open. Anyone who joins as “${name}” takes over that hand.` : `${name} has left the table.`
  }
  connection(name, delta) {
    const seat = this.seat(name)
    if (!seat) return
    seat.online = Math.max(0, seat.online + delta)
    this.emit('change')
  }

  // ---- games ----
  gameFile(id) {
    if (!/^[a-z0-9][a-z0-9-]{0,40}$/.test(id)) fail('Game ids use lowercase letters, numbers and dashes.')
    const file = path.join(this.gamesDir, `${id}.js`)
    if (!existsSync(file)) fail(`There is no games/${id}.js yet.`)
    return file
  }
  games() {
    return readdirSync(this.gamesDir).filter(f => /^[a-z0-9][a-z0-9-]*\.js$/.test(f)).map(f => f.slice(0, -3))
  }
  // Runs in its own process, so a game with an endless loop can’t freeze the table.
  check(id) {
    const file = this.gameFile(id)
    return new Promise(resolve => {
      execFile(process.execPath, [CHECKER, file], { timeout: this.checkMs, maxBuffer: 4e6 }, (error, stdout) => {
        if (error?.killed) return resolve({ ok: false, played: 0, problems: [{ problem: 'The check took too long and was stopped. The game probably has an endless loop.' }] })
        try { resolve(JSON.parse(stdout)) } catch { resolve({ ok: false, played: 0, problems: [{ problem: `The check didn’t finish: ${error?.message ?? 'no report'}` }] }) }
      })
    })
  }
  async read(id) {
    const file = this.gameFile(id)
    const { default: game } = await import(`${pathToFileURL(file).href}?v=${statSync(file).mtimeMs}`)
    const problems = shapeProblems(game)
    if (problems.length) fail(problems.join('. '))
    return game
  }
  async install(id) {
    this.game = await this.read(id)
    this.gameId = id
    this.state = null
    this.history = []
    this.highlight = null
  }
  async load(id, { keepState = false } = {}) {
    if (keepState && (id !== this.gameId || !this.state)) fail('keep_state only works for the game that is being played now.')
    const report = await this.check(id)
    if (!report.ok) return { loaded: false, report }
    if (keepState) {
      const game = await this.read(id)
      if (!this.state) fail('The game ended while the new rules were being checked.')
      this.probe(game, this.state)
      this.game = game
    } else await this.install(id)
    this.changed()
    return { loaded: true, report }
  }
  start(names) {
    if (this.phase === 'playing' && !names) fail('A game is already being played.')
    const { meta } = this.game
    let players = names ?? this.seats.filter(s => s.online).map(s => s.name)
    for (const n of players) if (!this.seat(n)) fail(`There is no player called ${n}.`)
    if (new Set(players).size !== players.length) fail('Each player can only be listed once.')
    if (!names && players.length) {
      // Whoever starts changes each round, and if there are too many people, so does who sits out.
      const k = this.round % players.length
      players = [...players.slice(k), ...players.slice(0, k)].slice(0, meta.max)
    }
    if (players.length < meta.min || players.length > meta.max) fail(`${meta.name} needs ${meta.min === meta.max ? meta.min : `${meta.min} to ${meta.max}`} players, and ${players.length === 1 ? '1 is' : `${players.length} are`} ready.`)
    this.state = start(this.game, players, randomInt(2 ** 31))
    this.history = []
    this.highlight = null
    this.notices = []
    this.round++
    this.changed()
  }
  commit(next) {
    this.history.push(this.state)
    if (this.history.length > UNDO_LIMIT) this.history.shift()
    this.state = next
    this.changed()
  }
  move(name, id) {
    if (!this.state) fail('The game hasn’t started yet.')
    let next
    try {
      next = act(this.game, this.state, name, id)
      this.probe(this.game, next)
    } catch (e) {
      if (e.illegal) fail(e.message)
      this.report(`${this.game.meta.name} broke when ${name} played ${id}: ${e.message}`)
      fail('Something in this game’s rules broke on that move, so it was cancelled. Ask Claude to fix it.')
    }
    this.highlight = null
    this.commit(next)
  }
  undo(steps = 1) {
    if (!this.history.length) fail('There’s nothing to undo.')
    const n = Math.min(steps, this.history.length)
    this.state = this.history.splice(-n)[0]
    this.highlight = null
    this.changed()
    return n
  }
  // Makes sure every device could still be drawn before a change goes live.
  probe(game, s) {
    view(game, s, null)
    for (const p of s.players) view(game, s, p)
  }

  // ---- direct control for Claude ----
  edit(ops) {
    if (!this.state) fail('Start a game first. For an empty table, load “freeform” and start it.')
    const s = structuredClone(this.state)
    const h = helpers(s)
    const zone = n => (Object.hasOwn(s.zones, n) ? s.zones[n] : fail(`There is no zone called “${n}”. Zones: ${Object.keys(s.zones).join(', ')}`))
    const find = id => Object.values(s.zones).flatMap(z => z.items).find(x => x.id === id) ?? fail(`There is no piece with the id “${id}”.`)
    const done = ops.map((op, i) => {
      try {
        switch (op.op) {
          case 'move': {
            const from = zone(op.from)
            zone(op.to)
            if (op.ids) {
              for (const id of op.ids) if (!h.move(op.from, op.to, id)) fail(`“${id}” isn’t in ${op.from}.`)
              return `moved ${op.ids.length} from ${op.from} to ${op.to}`
            }
            const n = Math.min(op.count ?? 1, from.items.length)
            for (let k = 0; k < n; k++) h.move(op.from, op.to, op.pick === 'random' ? from.items[h.int(from.items.length)].id : op.pick === 'bottom' ? from.items[0].id : undefined)
            return `moved ${n} from ${op.from} to ${op.to}`
          }
          case 'shuffle': h.shuffle(op.zone); return `shuffled ${op.zone}`
          case 'add_items': {
            const z = zone(op.zone)
            for (const item of op.items) {
              s._n = (s._n ?? 0) + 1
              z.items.push({ ...item, id: item.id ?? `new-${s._n}` })
            }
            return `added ${op.items.length} to ${op.zone}`
          }
          case 'set_item': {
            const { id, ...set } = op.set
            Object.assign(find(op.id), set)
            return `changed ${op.id}`
          }
          case 'remove_items':
            for (const id of op.ids) { find(id); for (const z of Object.values(s.zones)) z.items = z.items.filter(x => x.id !== id) }
            return `removed ${op.ids.length}`
          case 'set_zone': {
            if (!ZONE.test(op.zone)) fail(`“${op.zone}” can’t be used as a zone name.`)
            const { items, ...set } = op.set
            const isNew = !Object.hasOwn(s.zones, op.zone)
            s.zones[op.zone] = { see: 'all', items: [], ...s.zones[op.zone], ...set }
            return `${isNew ? 'added' : 'changed'} zone ${op.zone}`
          }
          case 'remove_zone': zone(op.zone); delete s.zones[op.zone]; return `removed zone ${op.zone}`
          case 'set_vars': Object.assign(s.vars, op.set); return `set ${Object.keys(op.set).join(', ')}`
          case 'set_secret': Object.assign(s.secret, op.set); return `set secret ${Object.keys(op.set).join(', ')}`
        }
        fail(`Unknown change “${op.op}”.`)
      } catch (e) { fail(`Change ${i + 1} (${op.op}) failed, so nothing was changed: ${e.message}`) }
    })
    const ids = Object.values(s.zones).flatMap(z => z.items.map(x => x.id))
    if (new Set(ids).size !== ids.length) fail('Two pieces would share an id, so nothing was changed.')
    try { this.probe(this.game, s) } catch (e) { fail(`The game’s rules can’t handle that change, so nothing was changed: ${e.message}`) }
    this.commit(s)
    return done
  }
  draw(id, picture) {
    if (!this.state) fail('Start a game first. For an empty table, load “freeform” and start it.')
    const s = structuredClone(this.state)
    if (picture) s.art[id] = picture
    else if (Object.hasOwn(s.art, id)) delete s.art[id]
    else fail(`There is no drawing called “${id}”.`)
    this.commit(s)
  }
  say(text, to = null) {
    if (to && !this.seat(to)) fail(`There is no player called ${to}.`)
    this.notices = this.notices.filter(n => n.to !== to)
    if (text) this.notices.push({ text, to })
    this.changed()
  }
  point({ zones = [], items = [] }) {
    if (!this.state) fail('There’s no game on the table.')
    for (const z of zones) if (!Object.hasOwn(this.state.zones, z)) fail(`There is no zone called “${z}”.`)
    this.highlight = zones.length || items.length ? { zones, items } : null
    this.changed()
  }

  // ---- what each device is sent ----
  roster() {
    const { state } = this
    const waiting = state ? state.players.filter(p => legal(this.game, state, p).length) : []
    return this.seats.map(({ name, online }) => ({
      name,
      online: online > 0,
      playing: this.playing(name),
      turn: waiting.includes(name),
      cards: state ? Object.values(state.zones).filter(z => z.owner === name && z.see === 'owner').reduce((n, z) => n + z.items.length, 0) : 0,
    }))
  }
  snapshot(name = null) {
    const { meta } = this.game
    const seen = this.state && view(this.game, this.state, name)
    let highlight = null
    if (seen && this.highlight) {
      const visible = new Set(Object.values(seen.zones).flatMap(z => (z.items ?? []).map(x => x.id)))
      highlight = { zones: this.highlight.zones, items: this.highlight.items.filter(id => visible.has(id)) }
    }
    return {
      t: 'view',
      me: name,
      phase: this.phase,
      game: { id: this.gameId, name: meta.name, min: meta.min, max: meta.max, rules: meta.rules },
      players: this.roster(),
      notice: this.notices.findLast(n => n.to === null || (name !== null && n.to === name)) ?? null,
      highlight,
      view: seen,
    }
  }
  // Claude’s view. Hidden zones stay hidden unless they’re named, because its terminal may be on the big screen.
  describe(reveal = []) {
    const s = this.state
    const everything = reveal.includes('all')
    for (const z of reveal) if (z !== 'all' && !(s && Object.hasOwn(s.zones, z))) fail(`There is no zone called “${z}”.`)
    return {
      phase: this.phase,
      game: { id: this.gameId, name: this.game.meta.name },
      players: this.roster(),
      ...(s && {
        info: this.game.info?.(s) ?? {},
        result: result(this.game, s),
        vars: s.vars,
        ...(everything && { secret: s.secret }),
        zones: Object.fromEntries(Object.entries(s.zones).map(([n, { items, ...z }]) => {
          const open = everything || reveal.includes(n) || sees(z, null)
          return [n, { ...z, count: items.length, ...(open ? { items: z.layout === 'stack' && !reveal.length ? items.slice(-1) : items } : { hidden: true }) }]
        })),
        drawings: Object.keys(s.art),
        recent: s.log.slice(-8),
        undoSteps: this.history.length,
      }),
      notices: this.notices,
      problems: this.errors,
    }
  }
}
