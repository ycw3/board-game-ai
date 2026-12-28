// One live connection to the game server, which reconnects by itself.
// The page and the server can differ if the table was updated and restarted while this page stayed open.
// Loading the page again fixes that. It tries only once for each version, so it can never get stuck reloading.
function reloadIfOutdated(version) {
  if (version === document.documentElement.dataset.version) return
  try {
    if (sessionStorage.getItem('reloaded for') === version) return
    sessionStorage.setItem('reloaded for', version)
  } catch { return }
  location.reload()
}

export function connect({ onOpen, onMessage, onStatus }) {
  let ws, timer, wait = 500
  const open = () => {
    clearTimeout(timer)
    ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`)
    const mine = ws
    ws.onopen = () => { wait = 500; onStatus(true); onOpen() }
    ws.onmessage = e => {
      if (mine !== ws) return
      const message = JSON.parse(e.data)
      if (message.t === 'version') reloadIfOutdated(message.version)
      else onMessage(message)
    }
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
