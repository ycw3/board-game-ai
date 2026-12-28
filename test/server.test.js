import test from 'node:test'
import assert from 'node:assert/strict'
import { cpSync, mkdtempSync, readFileSync, rmSync, statSync, utimesSync, writeFileSync } from 'node:fs'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import WebSocket from 'ws'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js'
import { serve } from '../src/server.js'
import { sees } from '../src/kernel.js'
import { addresses } from '../src/address.js'

const ROOT = fileURLToPath(new URL('..', import.meta.url))
const until = async (ok, what) => { for (let i = 0; i < 300; i++) { const r = ok(); if (r) return r; await new Promise(r => setTimeout(r, 10)) } throw Error(`Timed out waiting for ${what}`) }

async function table(t, options = {}) {
  const dir = mkdtempSync(path.join(os.tmpdir(), 'table-'))
  const gamesDir = path.join(dir, 'games')
  cpSync(path.join(ROOT, 'games'), gamesDir, { recursive: true })
  writeFileSync(path.join(dir, 'package.json'), '{"type":"module"}')
  const settings = { port: 0, dataDir: path.join(dir, 'data'), gamesDir, ...options }
  const box = { dir, gamesDir, settings, app: await serve(settings) }
  const sockets = []
  t.after(async () => { sockets.forEach(s => s.ws.terminate()); await box.app.close(); rmSync(dir, { recursive: true, force: true }) })
  box.device = async hello => {
    const d = { ws: new WebSocket(`ws://localhost:${box.app.port}/ws`), inbox: [], view: null, key: null }
    sockets.push(d)
    d.ws.on('message', raw => { const m = JSON.parse(raw); d.inbox.push(m); if (m.t === 'view') d.view = m; if (m.t === 'seat') d.key = m.key })
    d.send = m => d.ws.send(JSON.stringify(m))
    d.error = () => until(() => d.inbox.find(m => m.t === 'error')?.text, 'an error')
    await new Promise((ok, bad) => d.ws.once('open', ok).once('error', bad))
    d.send(hello)
    return d
  }
  box.player = async name => { const d = await box.device({ t: 'join', name }); await until(() => d.view, `${name} to join`); return d }
  box.host = async (tool, args = {}, headers = { 'x-host-token': box.app.token }) => {
    const res = await fetch(`http://127.0.0.1:${box.app.hostPort}/${tool}`, { method: 'POST', headers, body: JSON.stringify(args) })
    return { status: res.status, ...(await res.json()) }
  }
  return box
}

test('a whole game over the network, with nobody sent a card they shouldn’t see', async t => {
  const b = await table(t, { messageLimit: Infinity })
  const devices = { Ann: await b.player('Ann'), Ben: await b.player('Ben'), Cy: await b.player('Cy') }
  const screen = await b.device({ t: 'hello', role: 'table' })
  await until(() => screen.view, 'the big screen')
  assert.match(screen.view.join.url, /^http:\/\//)
  devices.Ben.send({ t: 'start' })
  let moves = 0
  while (b.app.room.phase !== 'over' && moves < 2000) {
    const s = await until(() => b.app.room.state, 'the start')
    const all = [[null, screen], ...Object.entries(devices)]
    await until(() => all.every(([, d]) => d.view.view && d.view.players.every(p => p.cards === s.zones[`hand:${p.name}`].items.length)), 'every device to update')
    for (const [who, d] of all) {
      const sent = JSON.stringify(d.view)
      for (const z of Object.values(s.zones)) if (!sees(z, who)) for (const c of z.items) assert.ok(!sent.includes(`"${c.id}"`), `${who ?? 'the big screen'} was sent ${c.id}`)
    }
    const turn = s.vars.turn
    const options = b.app.room.snapshot(turn).view.moves
    devices[turn].send({ t: 'move', id: (options.find(m => m.item) ?? options[0]).id })
    await until(() => b.app.room.state !== s, 'the move')
    moves++
  }
  assert.equal(b.app.room.phase, 'over')
  assert.equal(b.app.room.errors.length, 0)
})

test('players can’t act for others, out of turn, or without a seat', async t => {
  const b = await table(t)
  const ann = await b.player('Ann')
  const ben = await b.player('Ben')
  const stranger = await b.device({ t: 'hello', role: 'player', key: 'nope' })
  await until(() => stranger.inbox.some(m => m.t === 'unseated'), 'the stranger to be turned away')
  stranger.send({ t: 'start' })
  ann.send({ t: 'start' })
  await until(() => b.app.room.state, 'the start')
  const before = b.app.room.state
  stranger.send({ t: 'move', id: 'draw' })
  ben.send({ t: 'move', id: 'draw' })
  assert.match(await ben.error(), /isn’t allowed/)
  assert.equal(b.app.room.state, before)
  for (const name of ['ann', '', '__proto__', 'constructor', '<b>x</b>', 'x'.repeat(40)]) {
    const d = await b.device({ t: 'join', name })
    await d.error()
  }
  assert.equal(b.app.room.seats.length, 2)
})

test('too many messages are refused with an answer, never silently', async t => {
  const b = await table(t, { messageLimit: 5 })
  const ann = await b.player('Ann')
  for (let i = 0; i < 6; i++) ann.send({ t: 'move', id: 'draw' })
  await until(() => ann.inbox.filter(m => m.t === 'error').length === 6, 'an answer to every message')
  assert.match(ann.inbox.at(-1).text, /lot of taps/)
})

test('a phone that drops keeps its hand, even if the server restarts', async t => {
  const b = await table(t)
  const ann = await b.player('Ann')
  await b.player('Ben')
  ann.send({ t: 'start' })
  await until(() => ann.view.view, 'the start')
  const hand = ann.view.view.zones['hand:Ann'].items.map(c => c.id)
  ann.ws.terminate()
  await until(() => !b.app.room.seat('Ann').online, 'Ann to drop')
  let back = await b.device({ t: 'hello', role: 'player', key: ann.key })
  await until(() => back.view, 'Ann to return')
  assert.deepEqual(back.view.view.zones['hand:Ann'].items.map(c => c.id), hand)
  await b.app.close()
  b.app = await serve(b.settings)
  back = await b.device({ t: 'hello', role: 'player', key: ann.key })
  await until(() => back.view, 'Ann to return after the restart')
  assert.deepEqual(back.view.view.zones['hand:Ann'].items.map(c => c.id), hand)
})

test('a freed seat keeps its hand for whoever joins under that name', async t => {
  const b = await table(t)
  const ann = await b.player('Ann')
  await b.player('Ben')
  await b.host('start_game')
  await until(() => ann.view.view, 'the start')
  const hand = ann.view.view.zones['hand:Ann'].items.map(c => c.id)
  await b.host('remove_player', { player: 'Ann' })
  await until(() => ann.inbox.some(m => m.t === 'unseated'), 'Ann to be unseated')
  const again = await b.player('ann')
  assert.deepEqual(again.view.view.zones['hand:Ann'].items.map(c => c.id), hand)
  assert.equal(b.app.room.seat('Ann').online, 1)
})

test('Claude’s controls are closed to the network, to web pages and without the token', async t => {
  const b = await table(t)
  assert.equal((await b.host('get_state', {}, {})).status, 403)
  assert.equal((await b.host('get_state', {}, { 'x-host-token': b.app.token, origin: 'http://localhost:3000' })).status, 403)
  assert.equal((await b.host('get_state')).status, 200)
  assert.equal(statSync(path.join(b.settings.dataDir, 'host.json')).mode & 0o077, 0)
  const [lan] = addresses()
  if (lan) await assert.rejects(new Promise((ok, bad) => net.connect(b.app.hostPort, lan, ok).once('error', bad)))
  const evil = new WebSocket(`ws://localhost:${b.app.port}/ws`, { origin: 'https://example.com' })
  await assert.rejects(new Promise((ok, bad) => evil.once('open', ok).once('error', bad)))
  for (const p of ['/../package.json', '/data/session.json', '/host.json']) assert.equal((await fetch(`http://localhost:${b.app.port}${p}`)).status, 404)
})

test('Claude can change the live game, all or nothing, and undo it', async t => {
  const b = await table(t)
  const ann = await b.player('Ann')
  await b.player('Ben')
  await b.host('start_game', { players: ['Ann', 'Ben'] })
  const seen = await b.host('get_state')
  assert.deepEqual([seen.zones['hand:Ann'].hidden, seen.zones['hand:Ann'].items, seen.secret], [true, undefined, undefined])
  assert.equal((await b.host('get_state', { reveal: ['hand:Ann'] })).zones['hand:Ann'].items.length, 7)
  await b.host('edit_board', { changes: [{ op: 'move', from: 'deck', to: 'hand:Ann', count: 2 }, { op: 'set_vars', set: { turn: 'Ben' } }] })
  await until(() => ann.view.view?.zones['hand:Ann'].count === 9, 'Ann to get two cards')
  assert.deepEqual(ann.view.view.waitingFor, ['Ben'])
  const bad = await b.host('edit_board', { changes: [{ op: 'move', from: 'deck', to: 'hand:Ann' }, { op: 'remove_zone', zone: 'discard' }] })
  assert.match(bad.error, /nothing was changed/)
  assert.equal(b.app.room.state.zones['hand:Ann'].items.length, 9)
  await b.host('undo')
  await until(() => ann.view.view.zones['hand:Ann'].count === 7, 'the undo')
  await b.host('say', { text: 'Just for Ben', to: 'Ben' })
  await b.host('say', { text: 'For everyone' })
  await until(() => ann.view.notice?.text === 'For everyone', 'the message')
  assert.ok(!JSON.stringify(ann.inbox).includes('Just for Ben'))
})

test('rules can be changed mid-game', async t => {
  const b = await table(t)
  await b.player('Ann')
  await b.player('Ben')
  await b.host('start_game', { players: ['Ann', 'Ben'] })
  const hand = b.app.room.state.zones['hand:Ann'].items.map(c => c.id)
  const file = path.join(b.gamesDir, 'uno.js')
  const source = readFileSync(file, 'utf8')
  writeFileSync(file, source.replace("label: 'Draw a card'", "label: 'Draw a card (new rules)'"))
  utimesSync(file, new Date(), new Date(Date.now() + 5000))
  assert.equal((await b.host('load_game', { id: 'uno', keep_state: true })).loaded, true)
  assert.deepEqual(b.app.room.state.zones['hand:Ann'].items.map(c => c.id), hand)
  assert.ok(b.app.room.snapshot('Ann').view.moves.some(m => m.label.includes('new rules')))
})

test('broken games never reach the table', async t => {
  // A short limit, so the endless loop is caught quickly.
  const b = await table(t, { checkMs: 4000 })
  await b.player('Ann')
  await b.player('Ben')
  await b.host('start_game')
  writeFileSync(path.join(b.gamesDir, 'loop.js'), "export default { meta: { name: 'Loop', min: 1, max: 1, rules: ['x'] }, setup() { for (;;); }, moves: () => [], apply() {}, over: () => null }")
  writeFileSync(path.join(b.gamesDir, 'typo.js'), 'export default {')
  const reports = await Promise.all(['loop', 'typo'].map(id => b.host('load_game', { id })))
  assert.deepEqual(reports.map(r => r.loaded), [false, false])
  assert.match(reports[0].report.problems[0].problem, /endless loop/)
  assert.match((await b.host('load_game', { id: '../src/server' })).error, /ids use/)
  assert.equal(b.app.room.gameId, 'uno')
  assert.equal(b.app.room.phase, 'playing')
})

test('Claude Code’s bridge offers the tools, and explains when the table isn’t running', async t => {
  const b = await table(t)
  const client = new Client({ name: 'test', version: '1' })
  await client.connect(new StdioClientTransport({ command: process.execPath, args: [path.join(ROOT, 'src/bridge.js')], env: { ...process.env, BOARD_DATA: b.settings.dataDir } }))
  t.after(() => client.close())
  assert.ok((await client.listTools()).tools.length >= 12)
  assert.match((await client.callTool({ name: 'get_state', arguments: {} })).content[0].text, /"phase": "lobby"/)
  await b.app.close()
  const off = await client.callTool({ name: 'get_state', arguments: {} })
  assert.ok(off.isError)
  assert.match(off.content[0].text, /npm start/)
  b.app = await serve(b.settings)
})

test('the join address prefers Wi-Fi over virtual adapters', () => {
  const v4 = address => [{ family: 'IPv4', internal: false, address }]
  assert.equal(addresses({ docker0: v4('172.17.0.1'), utun3: v4('10.8.0.2'), en0: v4('192.168.1.20'), lo0: [{ family: 'IPv4', internal: true, address: '127.0.0.1' }] })[0], '192.168.1.20')
})
