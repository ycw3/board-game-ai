import { chatBox } from './chat.js'
import { connect } from './connect.js'
import { drawBoard, html } from './board.js'
import { language, languageLists, tr, useWords } from './language.js'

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
  onOpen: () => send({ t: 'hello', role: 'table', language: language() }),
  onStatus: up => { $('offline').hidden = up },
  onMessage: m => {
    if (m.t === 'view') { last = m; render(m) }
    else if (m.t === 'chat') { chat.show(m); offerTranslation() }
    else if (m.t === 'words') useWords(m)
  },
})
languageLists(send)

// The chat sits beside the board, which shrinks to make room.
function showChat(open) {
  $('chat').hidden = !open
  document.body.classList.toggle('chatting', open)
  if (last) render(last)
}
const chat = chatBox(send, { open: () => showChat(true), close: () => showChat(false), isOpen: () => !$('chat').hidden })

// If the game is still in English, offer to have Claude translate it. That needs the chat, which only the host's computer has.
function offerTranslation() {
  $('untranslated').hidden = !last || last.translated
  $('translate').hidden = $('chatOpen').hidden
}
$('translate').onclick = () => {
  showChat(true)
  send({ t: 'ask', text: tr('Please translate this game into my language.') })
}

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
      !p.online ? tr('phone asleep') : p.turn ? tr('their turn') : view && !p.playing ? tr('watching') : null,
      p.cards ? (p.cards === 1 ? tr('1 card') : tr('{n} cards', { n: p.cards })) : null,
      Object.hasOwn(scores, p.name) ? tr('{n} points', { n: scores[p.name] }) : null,
    ].filter(Boolean).join(' · ') || (phase === 'lobby' ? tr('ready') : phase === 'over' ? tr('done') : tr('waiting')) }))))

  if (!view) {
    $('rules').replaceChildren(...game.rules.map(r => html('li', { textContent: r })))
    const here = players.filter(p => p.online).length
    const missing = game.min - here
    $('ready').textContent = missing > 1 ? tr('Waiting for {n} more players.', { n: missing }) : missing === 1 ? tr('Waiting for 1 more player.') : game.max === 1 ? tr('Tap Start on your phone.') : tr('Tap Start on any phone when everyone’s in.')
    offerTranslation()
    fitRules()
    return
  }
  drawBoard($('board'), view, m.highlight)
  $('winner').hidden = phase !== 'over'
  if (phase === 'over') $('winner').replaceChildren(html('b', { textContent: view.result }), html('span', { textContent: game.max === 1 ? tr('Tap Play again on your phone.') : tr('Tap Play again on any phone.') }))
}
