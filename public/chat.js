// The chat box, shared by phones and the big screen. The server decides who has one and keeps what was said.
import { html } from './board.js'
import { tr } from './language.js'

const $ = id => document.getElementById(id)

// `panel` says how this page opens and closes the box.
export function chatBox(send, panel) {
  let shown = 0, busy = false, first = true

  function clear() {
    for (const line of $('chatLines').querySelectorAll('.said')) line.remove()
    shown = 0
    first = true
    $('question').value = ''
    $('chatOpen').classList.remove('unread')
    panel.close()
  }

  function show({ lines, doing }) {
    if (lines.length < shown) clear() // the table was restarted, so it's a new chat
    const added = lines.slice(shown)
    for (const line of added) $('chatLines').append(html('p', { className: `said ${line.from}`, textContent: line.text }))
    shown = lines.length
    busy = !!doing
    $('chatDoing').textContent = doing ?? ''
    $('chatSend').textContent = busy ? tr('Stop') : tr('Ask')
    $('chatOpen').hidden = false
    // A dot on the button says there's an answer waiting, unless the page has only just loaded.
    if (!first && !panel.isOpen() && added.some(line => line.from !== 'you')) $('chatOpen').classList.add('unread')
    first = false
    if (added.length) toLatest()
  }

  // Shows the newest message from its beginning, or the end of the chat if it all fits.
  function toLatest() {
    const latest = $('chatLines').lastElementChild
    $('chatLines').scrollTop = latest.offsetTop - $('chatLines').firstElementChild.offsetTop
  }

  $('chatOpen').onclick = () => {
    if (panel.isOpen()) return panel.close()
    const reading = $('chatOpen').classList.contains('unread')
    $('chatOpen').classList.remove('unread')
    panel.open()
    toLatest()
    // Typing brings up a phone's keyboard, which would cover an answer they came to read.
    if (reading) $('question').blur()
    else $('question').focus()
  }
  $('chatClose').onclick = () => panel.close()
  $('chatForm').onsubmit = e => {
    e.preventDefault()
    const text = $('question').value.trim()
    if (!busy && !text) return
    if (!send(busy ? { t: 'stop' } : { t: 'ask', text })) $('chatDoing').textContent = tr('Not connected. Try again in a moment.')
    else if (!busy) $('question').value = ''
  }
  // Enter sends. Shift and Enter starts a new line.
  $('question').onkeydown = e => {
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return
    e.preventDefault()
    if (!busy) $('chatForm').requestSubmit()
  }
  return { show, clear }
}
