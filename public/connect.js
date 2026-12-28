// One live connection to the game server, which reconnects by itself.
export function connect({ onOpen, onMessage, onStatus }) {
  let ws, timer, wait = 500
  const open = () => {
    clearTimeout(timer)
    ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`)
    const mine = ws
    ws.onopen = () => { wait = 500; onStatus(true); onOpen() }
    ws.onmessage = e => { if (mine === ws) onMessage(JSON.parse(e.data)) }
    ws.onclose = () => {
      if (mine !== ws) return
      onStatus(false)
      timer = setTimeout(open, wait)
      wait = Math.min(wait * 1.6, 4000)
    }
  }
  open()
  // Phones drop the connection while asleep, so check as soon as the page is back.
  document.addEventListener('visibilitychange', () => { if (!document.hidden && ws.readyState > 1) { wait = 500; open() } })
  return data => { if (ws.readyState === 1) { ws.send(JSON.stringify(data)); return true } return false }
}
