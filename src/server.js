// The game server. Phones and the big screen connect to the public port.
// Claude’s controls are on a second port that only this computer can reach, and need a token.
import './node-version.js'
import http from 'node:http'
import { readFileSync, rmSync, writeFileSync } from 'node:fs'
import { randomBytes, timingSafeEqual } from 'node:crypto'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { WebSocketServer } from 'ws'
import QRCode from 'qrcode'
import { Room } from './room.js'
import { tools } from './host-tools.js'
import { addresses } from './address.js'

const ROOT = fileURLToPath(new URL('..', import.meta.url))
const PAGES = {
  '/': ['index.html', 'text/html'], '/table': ['table.html', 'text/html'], '/style.css': ['style.css', 'text/css'],
  '/board.js': ['board.js', 'text/javascript'], '/connect.js': ['connect.js', 'text/javascript'], '/phone.js': ['phone.js', 'text/javascript'], '/table.js': ['table.js', 'text/javascript'],
}
const HEADERS = {
  'cache-control': 'no-store', 'x-content-type-options': 'nosniff', 'referrer-policy': 'no-referrer',
  'content-security-policy': "default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; connect-src 'self' ws: wss:; base-uri 'none'; frame-ancestors 'none'",
}
const listen = (server, port, host) => new Promise((ok, bad) => server.once('error', bad).listen(port, host, () => ok(server.address().port)))

export async function serve({ port = 3000, gamesDir = path.join(ROOT, 'games'), dataDir = path.join(ROOT, 'data'), url, checkMs, messageLimit = 60 } = {}) {
  const room = new Room({ gamesDir, dataDir, checkMs })
  await room.restore('uno')

  // ---- phones and the big screen ----
  const site = http.createServer((req, res) => {
    const page = PAGES[req.url.split('?')[0]]
    if (!page || !['GET', 'HEAD'].includes(req.method)) { res.writeHead(404, HEADERS); return res.end('Not found') }
    res.writeHead(200, { ...HEADERS, 'content-type': `${page[1]}; charset=utf-8` })
    res.end(readFileSync(path.join(ROOT, 'public', page[0])))
  })
  // Listen first: once attached, the socket server would turn “port in use” into a crash.
  const publicPort = await listen(site, port, '0.0.0.0')
  const sockets = new WebSocketServer({
    server: site, path: '/ws', maxPayload: 4096,
    // Stops other websites open on the same network from connecting to the table.
    verifyClient: ({ origin, req }) => { try { return !origin || new URL(origin).host === req.headers.host } catch { return false } },
  })
  const found = addresses()
  const joinUrl = url ?? `http://${found[0] ?? 'localhost'}:${publicPort}`
  const qr = await QRCode.toString(joinUrl, { type: 'svg', margin: 1 })

  const send = (ws, data) => { if (ws.readyState === 1) ws.send(JSON.stringify(data)) }
  const refresh = ws => {
    if (ws.role === 'table') send(ws, { ...room.snapshot(), join: { url: joinUrl, qr } })
    else if (ws.role === 'player') send(ws, room.snapshot(ws.name))
  }
  const sit = (ws, seat) => {
    if (ws.role === 'player') room.connection(ws.name, -1)
    ws.role = 'player'
    ws.name = seat.name
    room.connection(seat.name, 1)
  }
  // Several changes in the same tick become one update.
  let queued = false
  room.on('change', () => {
    if (queued) return
    queued = true
    setImmediate(() => { queued = false; for (const ws of sockets.clients) refresh(ws) })
  })
  room.on('unseat', name => {
    for (const ws of sockets.clients) if (ws.role === 'player' && ws.name === name) { room.connection(name, -1); ws.role = null; ws.name = null; send(ws, { t: 'unseated' }) }
  })

  const handle = {
    hello(ws, m) {
      if (m.role === 'table') { ws.role = 'table'; return refresh(ws) }
      const seat = room.bySeatKey(m.key)
      if (!seat) return send(ws, { t: 'unseated' })
      sit(ws, seat)
      refresh(ws)
    },
    join(ws, m) {
      if (ws.role === 'player') return refresh(ws)
      const seat = room.join(m.name)
      send(ws, { t: 'seat', key: seat.key })
      sit(ws, seat)
    },
    start(ws) { if (ws.role === 'player') room.start() },
    move(ws, m) { if (ws.role === 'player') room.move(ws.name, String(m.id)) },
    leave(ws) { if (ws.role === 'player') room.remove(ws.name) },
  }
  sockets.on('connection', ws => {
    ws.alive = true
    ws.budget = messageLimit
    ws.on('pong', () => { ws.alive = true })
    ws.on('error', () => {})
    ws.on('close', () => { if (ws.role === 'player') room.connection(ws.name, -1); ws.role = null })
    ws.on('message', raw => {
      // Always answer: the phone keeps its buttons off until it hears back.
      if (--ws.budget < 0) return send(ws, { t: 'error', text: 'That was a lot of taps. Wait a few seconds and try again.' })
      try {
        const m = JSON.parse(raw)
        if (m && Object.hasOwn(handle, m.t)) handle[m.t](ws, m)
      } catch (e) {
        if (!e.friendly) console.error(e)
        send(ws, { t: 'error', text: e.friendly ? e.message : 'Something went wrong. Try again.' })
      }
    })
  })
  const heartbeat = setInterval(() => {
    for (const ws of sockets.clients) {
      if (!ws.alive) { ws.terminate(); continue }
      ws.alive = false
      ws.budget = messageLimit
      ws.ping()
    }
  }, 5000)

  // ---- Claude’s controls ----
  const token = randomBytes(24).toString('hex')
  const allowed = req => {
    const given = Buffer.from(String(req.headers['x-host-token'] ?? ''))
    const real = Buffer.from(token)
    return !req.headers.origin && given.length === real.length && timingSafeEqual(given, real)
  }
  const host = http.createServer(async (req, res) => {
    const reply = (code, body) => { res.writeHead(code, { 'content-type': 'application/json' }); res.end(JSON.stringify(body)) }
    if (!allowed(req)) return reply(403, { error: 'Not allowed' })
    const tool = tools.find(t => req.method === 'POST' && req.url === `/${t.name}`)
    if (!tool) return reply(404, { error: 'No such tool' })
    try {
      const chunks = []
      let size = 0
      for await (const c of req) { size += c.length; if (size > 5e6) return reply(413, { error: 'That is too large' }); chunks.push(c) }
      const args = tool.schema.safeParse(JSON.parse(Buffer.concat(chunks).toString() || '{}'))
      if (!args.success) return reply(400, { error: args.error.issues.map(i => `${i.path.join('.') || 'input'}: ${i.message}`).join('; ') })
      const out = await tool.run(room, args.data)
      reply(200, tool.name === 'get_state' ? { joinUrl, bigScreen: `http://localhost:${publicPort}/table`, ...out } : out)
    } catch (e) {
      if (!e.friendly) console.error(e)
      reply(400, { error: e.message })
    }
  })
  const hostPort = await listen(host, 0, '127.0.0.1')
  const hostFile = path.join(dataDir, 'host.json')
  rmSync(hostFile, { force: true })
  writeFileSync(hostFile, JSON.stringify({ port: hostPort, token }), { mode: 0o600 })

  return {
    room, joinUrl, port: publicPort, hostPort, token, others: found.slice(1),
    async close() {
      clearInterval(heartbeat)
      room.save()
      rmSync(hostFile, { force: true })
      for (const ws of sockets.clients) ws.terminate()
      await Promise.all([site, host].map(s => new Promise(done => { s.close(done); s.closeAllConnections() })))
    },
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const port = Number(process.env.PORT ?? 3000)
  try {
    const app = await serve({ port, url: process.env.BOARD_URL })
    console.log(`\nBig screen:  http://localhost:${app.port}/table\nPhones:      ${app.joinUrl}`)
    if (!process.env.BOARD_URL && app.others.length) console.log(`If phones can’t connect, try: ${app.others.map(a => `http://${a}:${app.port}`).join('  ')}`)
    console.log('\nPhones must be on the same network as this computer. Press Ctrl+C to stop; the game is saved.\n')
    for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => app.close().then(() => process.exit(0)))
  } catch (e) {
    console.error(e.code === 'EADDRINUSE' ? `Port ${port} is already in use. The table may already be running, or try: PORT=${port + 1} npm start` : e)
    process.exit(1)
  }
}
