import { chatBox } from './chat.js'
import { connect } from './connect.js'
import { drawBoard, drawPiece, el, html } from './board.js'
import { language, languageLists, tr, useWords } from './language.js'

const $ = id => document.getElementById(id)
// The seat key lets this phone come back to the same hand after it sleeps or reloads.
let memory = null
const seatKey = {
  get() { try { return localStorage.getItem('seat') ?? memory } catch { return memory } },
  set(k) { memory = k; try { k ? localStorage.setItem('seat', k) : localStorage.removeItem('seat') } catch { /* private browsing: kept in memory */ } },
}
let last = null, waiting = false, wasTurn = false, toastTimer

const send = connect({
  onOpen: () => send({ t: 'hello', role: 'player', key: seatKey.get(), language: language() }),
  onStatus: up => { $('offline').hidden = up; waiting = false; if (last) render(last) },
  onMessage(m) {
    if (m.t === 'seat') seatKey.set(m.key)
    else if (m.t === 'words') useWords(m)
    else if (m.t === 'chat') chat.show(m)
    else if (m.t === 'unseated') { seatKey.set(null); last = null; chat.clear(); $('choose').close(); $('seat').hidden = true; $('join').hidden = false }
    else if (m.t === 'error') { toast(m.text); waiting = false; if (last) render(last) }
    else if (m.t === 'view') { waiting = false; last = m; render(m) }
  },
})
languageLists(send)

const chat = chatBox(send, { open: () => $('chat').showModal(), close: () => $('chat').close(), isOpen: () => $('chat').open })

function toast(text) {
  $('toast').textContent = text
  $('toast').hidden = false
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { $('toast').hidden = true }, 4000)
}
// Buttons stay off until the server answers, so a double tap can’t play twice.
function ask(message) {
  if (waiting) return
  if (!send(message)) return toast(tr('Not connected yet. Try again in a moment.'))
  waiting = true
  picked = null
  if (last) render(last)
}
const button = (label, onclick, className = '', fill) => {
  const b = html('button', { type: 'button', onclick, className, disabled: waiting })
  if (fill) { const i = html('i'); i.style.background = fill; b.append(i) }
  b.append(label)
  return b
}

// A pop-up question. Each choice is [label, message for the server, button style, color].
// `stillMakesSense` is checked after every update, and the pop-up closes once it's false.
let stillMakesSense = () => true
function popUp(title, note, choices, check) {
  $('chooseTitle').textContent = title
  $('chooseNote').textContent = note
  $('chooseNote').hidden = !note
  $('choices').replaceChildren(...choices.map(([label, message, style, fill]) => button(label, () => { $('choose').close(); ask(message) }, style, fill)))
  stillMakesSense = check
  $('choose').showModal()
}
const choose = (title, moves) => popUp(title, '', moves.map(m => [m.label, { t: 'move', id: m.id }, '', m.fill]), m => m.view?.waitingFor.includes(m.me))
$('cancel').onclick = () => $('choose').close()
$('leave').onclick = () => ask({ t: 'leave' })
$('undo').onclick = () => ask({ t: 'undo' })
$('end').onclick = () => {
  const alone = last.players.filter(p => p.playing).length === 1
  popUp(tr('End this game?'), alone ? tr('There won’t be a result.') : tr('This ends the game for everyone, with no winner.'), [[tr('End game'), { t: 'end' }, 'main']], m => m.canEnd)
}
$('join').onsubmit = e => {
  e.preventDefault()
  if (!send({ t: 'join', name: $('name').value })) toast(tr('Not connected yet. Try again in a moment.'))
}

// Plays the move, or asks which one if there are several.
const use = (label, moves) => (moves.length === 1 ? ask({ t: 'move', id: moves[0].id }) : choose(label, moves))

const nameOf = p => p.label ?? p.text ?? tr('piece')
// The id of a piece that was tapped and is waiting for the player to tap where it goes.
let picked = null
function tapPiece(p, moves) {
  if (!moves.every(m => m.target)) return use(nameOf(p), moves)
  picked = picked === p.id ? null : p.id
  render(last)
}

// The places to light up: where the picked piece can go, and moves that need no piece at all.
function findTargets(view) {
  const movable = new Set(view.moves.filter(m => m.piece && m.target).map(m => m.piece))
  if (movable.size === 1) [picked] = movable // nothing to choose between
  else if (!movable.has(picked)) picked = null
  const places = new Map()
  for (const m of view.moves) {
    const box = typeof m.target === 'string' ? view.zones[m.target]?.at : m.target
    if (!box || (m.piece && m.piece !== picked)) continue
    const key = box.join()
    places.set(key, { box, moves: [...(places.get(key)?.moves ?? []), m] })
  }
  return [...places.values()].map(({ box, moves }) => ({ box, moves, label: moves[0].label, action: () => use(moves[0].label, moves) }))
}
const howMany = g => (g.max === 1 ? tr('1 player') : g.min === g.max ? tr('{n} players', { n: g.min }) : tr('{n} to {n2} players', { n: g.min, n2: g.max }))

function hand(name, z, moves) {
  const box = html('div', { className: 'hand' })
  for (const p of z.pieces ?? []) {
    const mine = moves.filter(m => m.piece === p.id)
    const [w, h] = p.shape === 'disc' || p.shape === 'tile' ? [88, 88] : [88, 127]
    const label = nameOf(p)
    const b = html('button', { type: 'button', className: p.id === picked ? 'held picked' : 'held', disabled: waiting || !mine.length, onclick: () => tapPiece(p, mine) }, el('svg', { viewBox: `0 0 ${w} ${h}`, 'aria-hidden': 'true' }, drawPiece(p, w, h)))
    b.setAttribute('aria-label', mine.length ? label : tr('{card}, can’t be played now', { card: label }))
    if (last.highlight?.pieces.includes(p.id)) b.classList.add('lit')
    box.append(b)
  }
  return html('div', {}, html('h2', { textContent: `${z.label ?? name} (${z.count})` }), box)
}

function render(m) {
  const { view, game, phase, me } = m
  const player = m.players.find(p => p.name === me)
  const others = m.players.filter(p => p.turn && p.name !== me).map(p => p.name)
  const turn = phase === 'playing' && !!player?.turn
  $('join').hidden = true
  $('seat').hidden = false
  $('me').textContent = me
  $('status').textContent = phase === 'lobby' ? tr('You’re in') : phase === 'over' ? view.result : turn ? tr('Your turn') : others.length ? tr('Waiting for {names}', { names: others.join(', ') }) : ''
  $('chatTurn').textContent = turn ? tr('Your turn') : ''
  document.body.classList.toggle('turn', turn)
  if (turn && !wasTurn) try { navigator.vibrate?.(80) } catch { /* not supported */ }
  wasTurn = turn
  $('notice').hidden = !m.notice
  $('notice').textContent = m.notice?.text ?? ''
  $('lobby').hidden = !!view
  $('play').hidden = !view

  $('undo').hidden = !m.canUndo
  $('undo').disabled = waiting
  $('end').hidden = !m.canEnd
  $('end').disabled = waiting
  if ($('choose').open && !stillMakesSense(m)) $('choose').close()
  const choices = m.menu.filter(g => g.id !== game.id)
  $('menu').hidden = phase === 'playing'
  // Too few people for the loaded game? Then the other games are what they need to see first.
  const short = !view && m.players.filter(p => p.online).length < game.min
  document.body.classList.toggle('short', short)
  document.body.classList.toggle('playing', phase === 'playing')
  $('menuTitle').textContent = short ? tr('Choose a game') : tr('Other games')
  $('games').replaceChildren(...choices.map(g => button(`${g.name} · ${howMany(g)}`, () => { ask({ t: 'pick', id: g.id }); toast(tr('Getting {game} ready…', { game: g.name })) })))

  const ready = m.players.filter(p => p.online).length
  const start = label => button(ready < game.min ? tr('Waiting for {n} more to join', { n: game.min - ready }) : label, () => ask({ t: 'start' }), 'main')
  if (!view) {
    $('game').textContent = game.name
    $('rules').replaceChildren(...game.rules.map(r => html('li', { textContent: r })))
    $('untranslated').hidden = m.translated
    $('who').textContent = tr('At the table: {names}', { names: m.players.map(p => p.name).join(', ') })
    const b = start(tr('Start {game}', { game: game.name }))
    b.disabled ||= ready < game.min
    $('actions').replaceChildren(b)
    return
  }
  $('info').hidden = !view.status.text
  $('infoText').textContent = view.status.text ?? ''
  $('swatch').hidden = !view.status.fill
  if (view.status.fill) $('swatch').style.background = view.status.fill
  // Pieces and places on the shared board are tapped right there. Everything else becomes a button.
  const targets = findTargets(view)
  const onBoard = new Map()
  for (const z of Object.values(view.zones)) if (z.at) for (const p of (z.layout === 'stack' ? z.pieces?.slice(-1) : z.pieces) ?? []) {
    const mine = view.moves.filter(v => v.piece === p.id)
    if (mine.length) onBoard.set(p.id, () => tapPiece(p, mine))
  }
  drawBoard($('board'), view, m.highlight, { crop: true, taps: onBoard, picked, targets })
  $('log').textContent = !player?.playing ? tr('You’re watching this one. You’ll be in the next game.') : picked ? tr('Now tap where it goes.') : view.log.at(-1) ?? ''
  const held = Object.entries(view.zones).filter(([, z]) => z.owner === me && !z.at)
  // Keep the board small to leave room for the cards, unless there's something on it to tap.
  document.body.classList.toggle('holding', held.length > 0 && !targets.length && !onBoard.size)
  $('hands').replaceChildren(...held.map(([n, z]) => hand(n, z, view.moves)))
  const shown = new Set([...onBoard.keys(), ...held.flatMap(([, z]) => (z.pieces ?? []).map(p => p.id))])
  const tapped = new Set(targets.flatMap(t => t.moves).map(v => v.id))
  const rest = view.moves.filter(v => !shown.has(v.piece) && !tapped.has(v.id))
  if (phase === 'over') {
    const b = start(tr('Play again'))
    b.disabled ||= ready < game.min
    $('actions').replaceChildren(b)
  } else $('actions').replaceChildren(...rest.map(v => button(v.label, () => ask({ t: 'move', id: v.id }), rest.length === 1 ? 'main' : '', v.fill)))
}
