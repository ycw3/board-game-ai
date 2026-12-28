import { chatBox } from './chat.js'
import { connect } from './connect.js'
import { drawBoard, html } from './board.js'

const $ = id => document.getElementById(id)
let shownQr = null, last = null

// Makes long rules smaller until they fit, so they never push the join address off the screen.
function fitRules() {
  const about = document.querySelector('.about')
  for (let size = 1; size > 0.5; size -= 0.05) {
    about.style.fontSize = `${size}em`
    if ($('lobby').scrollHeight <= $('lobby').clientHeight) return
  }
}
addEventListener('resize', () => { if (last) render(last) })

const send = connect({
  onOpen: () => send({ t: 'hello', role: 'table' }),
  onStatus: up => { $('offline').hidden = up },
  onMessage: m => {
    if (m.t === 'view') { last = m; render(m) }
    else if (m.t === 'chat') chat.show(m)
  },
})

// The chat sits beside the board, which shrinks to make room.
function showChat(open) {
  $('chat').hidden = !open
  document.body.classList.toggle('chatting', open)
  if (last) render(last)
}
const chat = chatBox(send, { open: () => showChat(true), close: () => showChat(false), isOpen: () => !$('chat').hidden })

function render(m) {
  const { view, game, players, phase } = m
  $('game').textContent = game.name
  document.title = game.name
  $('notice').hidden = !m.notice
  $('notice').textContent = m.notice?.text ?? ''
  $('lobby').hidden = !!view
  $('play').hidden = !view
  $('mini').hidden = !view

  // The code comes from our own server, not from players.
  if (shownQr !== m.join.qr) {
    shownQr = m.join.qr
    for (const id of ['qr', 'mini']) $(id).replaceChildren(new DOMParser().parseFromString(m.join.qr, 'image/svg+xml').documentElement)
  }
  $('url').textContent = m.join.url.replace(/^http:\/\//, '')

  $('info').hidden = !view?.status.text
  $('infoText').textContent = view?.status.text ?? ''
  $('swatch').hidden = !view?.status.fill
  if (view?.status.fill) $('swatch').style.background = view.status.fill
  $('log').textContent = view?.log.at(-1) ?? ''

  const scores = view?.status.scores ?? {}
  $('players').replaceChildren(...players.map(p => html('li', { className: [p.turn && 'turn', !p.online && 'away'].filter(Boolean).join(' ') },
    html('b', { textContent: p.name }),
    html('span', { textContent: [
      !p.online ? 'phone asleep' : p.turn ? 'their turn' : view && !p.playing ? 'watching' : null,
      p.cards ? `${p.cards} card${p.cards === 1 ? '' : 's'}` : null,
      Object.hasOwn(scores, p.name) ? `${scores[p.name]} points` : null,
    ].filter(Boolean).join(' · ') || (phase === 'lobby' ? 'ready' : phase === 'over' ? 'done' : 'waiting') }))))

  if (!view) {
    $('rules').replaceChildren(...game.rules.map(r => html('li', { textContent: r })))
    const here = players.filter(p => p.online).length
    $('ready').textContent = here < game.min ? `Waiting for ${game.min - here} more ${game.min - here === 1 ? 'player' : 'players'}.` : game.max === 1 ? 'Tap Start on your phone.' : 'Tap Start on any phone when everyone’s in.'
    fitRules()
    return
  }
  drawBoard($('board'), view, m.highlight)
  $('winner').hidden = phase !== 'over'
  if (phase === 'over') $('winner').replaceChildren(html('b', { textContent: view.result }), html('span', { textContent: game.max === 1 ? 'Tap Play again on your phone.' : 'Tap Play again on any phone.' }))
}
