// Draws any game from its zones and pieces. Nothing here knows about a particular game.
import { tr } from './language.js'

const NS = 'http://www.w3.org/2000/svg'
export const BOARD = { w: 1600, h: 650 }

export function el(name, attrs = {}, ...kids) {
  const n = document.createElementNS(NS, name)
  for (const [k, v] of Object.entries(attrs)) if (v != null) n.setAttribute(k, v)
  n.append(...kids)
  return n
}
export function html(name, props = {}, ...kids) {
  const n = Object.assign(document.createElement(name), props)
  n.append(...kids)
  return n
}
// Pictures are loaded as images, so nothing inside them can run or reach the network.
const picture = svg => `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`

const SIZE = { card: [150, 216], tile: [120, 120], disc: [100, 100] }
const natural = p => SIZE[p?.shape] ?? SIZE.card

// Korean, Chinese and Japanese letters are wider than others, so they need a smaller size to fit.
const WIDE = /[\u1100-\u11ff\u3000-\u9fff\uac00-\ud7af\uff00-\uff60]/
const wide = text => [...text].reduce((sum, letter) => sum + (WIDE.test(letter) ? 1 : 0.68), 0)
const fit = (text, w, h, share) => Math.min(h * share, (w * 0.8) / Math.max(0.68, wide(text)))
const words = (text, x, y, size, fill, weight = 700) => {
  const t = el('text', { x, y, 'font-size': size, 'font-weight': weight, fill, 'text-anchor': 'middle', 'dominant-baseline': 'central' })
  t.textContent = text
  return t
}

// One piece drawn in a w by h box. No piece means the back of a hidden one.
export function drawPiece(p, w, h) {
  const g = el('g')
  const fill = p ? p.fill ?? '#fffaf0' : '#243b6b'
  const ink = p?.ink ?? (p?.fill ? '#ffffff' : '#1d1a16')
  if (p?.shape === 'disc') g.append(el('circle', { cx: w / 2, cy: h / 2, r: Math.min(w, h) / 2 - 2, fill, stroke: '#00000040', 'stroke-width': 3 }))
  else {
    const e = Math.max(2, w * 0.045)
    g.append(
      el('rect', { x: 0, y: 0, width: w, height: h, rx: w * 0.1, fill: '#ffffff', stroke: '#00000055', 'stroke-width': 1 }),
      el('rect', { x: e, y: e, width: w - 2 * e, height: h - 2 * e, rx: w * 0.07, fill }),
    )
    if (!p) g.append(el('rect', { x: w * 0.16, y: h * 0.13, width: w * 0.68, height: h * 0.74, rx: w * 0.05, fill: 'none', stroke: '#8fa6d6', 'stroke-width': w * 0.025 }))
  }
  if (p?.svg) g.append(el('image', { href: picture(p.svg), x: w * 0.06, y: h * 0.05, width: w * 0.88, height: h * 0.9 }))
  if (p?.text) g.append(words(p.text, w / 2, h * (p.sub ? 0.45 : 0.5), fit(p.text, w, h, 0.42), ink))
  if (p?.sub) g.append(words(p.sub, w / 2, h * 0.84, fit(p.sub, w, h, 0.1), ink, 500))
  return g
}

// Where each visible piece of a zone goes: [piece, x, y, w, h]
function place(z) {
  const [x, y, w, h] = z.at
  const items = z.pieces ?? []
  const [iw, ih] = natural(items[0])
  if (z.layout === 'up') {
    const size = Math.min(w, h / (z.slots ?? Math.max(1, items.length)))
    const pad = size * 0.09
    return items.map((p, i) => [p, x + (w - size) / 2 + pad, y + h - (i + 1) * size + pad, size - 2 * pad, size - 2 * pad])
  }
  if (z.layout === 'grid') {
    const cols = z.cols ?? Math.ceil(Math.sqrt(items.length))
    const rows = Math.max(1, Math.ceil(items.length / cols))
    const k = Math.min(w / cols / iw, h / rows / ih) * 0.94
    return items.map((p, i) => [p, x + ((i % cols) + 0.5) * (w / cols) - (iw * k) / 2, y + (Math.floor(i / cols) + 0.5) * (h / rows) - (ih * k) / 2, iw * k, ih * k])
  }
  if (z.layout === 'free') return items.map(p => { const [a, b] = natural(p); return [p, x + (p.x ?? 0), y + (p.y ?? 0), p.w ?? a, p.h ?? b] })
  const k = Math.min(w / iw, h / ih)
  if (z.layout === 'stack') return items.map(p => [p, x + (w - iw * k) / 2, y + (h - ih * k) / 2, iw * k, ih * k])
  const step = items.length > 1 ? Math.min(iw * k * 1.06, (w - iw * k) / (items.length - 1)) : 0
  const from = x + (w - iw * k - step * (items.length - 1)) / 2
  return items.map((p, i) => [p, from + i * step, y + (h - ih * k) / 2, iw * k, ih * k])
}

// The part of the board that is in use, so a phone can show it larger.
function used(view) {
  const boxes = [
    ...Object.values(view.zones).filter(z => z.at).map(({ at: [x, y, w, h], label }) => [x, y, x + w, y + h + (label ? 40 : 0)]),
    ...Object.values(view.art).map(a => [a.x, a.y, a.x + a.w, a.y + a.h]),
  ]
  if (!boxes.length) return [0, 0, BOARD.w, BOARD.h]
  const left = Math.max(0, Math.min(...boxes.map(b => b[0])) - 20), top = Math.max(0, Math.min(...boxes.map(b => b[1])) - 20)
  const right = Math.min(BOARD.w, Math.max(...boxes.map(b => b[2])) + 20), bottom = Math.min(BOARD.h, Math.max(...boxes.map(b => b[3])) + 20)
  return [left, top, right - left, bottom - top]
}

// Makes a drawing work like a button, or stops it if there's no action.
function tappable(node, action, label) {
  node.onclick = action ?? null
  node.onkeydown = action ? e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); action() } } : null
  if (action) { node.setAttribute('role', 'button'); node.setAttribute('tabindex', 0); node.setAttribute('aria-label', label) }
  else for (const a of ['role', 'tabindex', 'aria-label']) node.removeAttribute(a)
  return node
}

// The last three are for phones. taps: a Map from piece id to what happens when it's tapped.
// picked: the id of the piece being moved. targets: places to tap, as { box, label, action }.
export function drawBoard(svg, view, highlight, { crop = false, taps = new Map(), picked = null, targets = [] } = {}) {
  svg.setAttribute('viewBox', (crop ? used(view) : [0, 0, BOARD.w, BOARD.h]).join(' '))
  const layers = (svg._layers ??= Object.fromEntries(['under', 'zones', 'items', 'over'].map(k => [k, svg.appendChild(el('g'))])))
  const pieces = (svg._pieces ??= new Map())
  const zones = [], under = [], over = [], spots = []
  const lit = new Set(highlight?.pieces)
  const ring = (x, y, w, h, r = 16) => el('rect', { class: 'ring', x: x - 9, y: y - 9, width: w + 18, height: h + 18, rx: r })

  for (const [id, a] of Object.entries(view.art)) (a.over ? over : under).push(el('image', { href: picture(a.svg), x: a.x, y: a.y, width: a.w, height: a.h, 'data-id': id }))

  for (const [name, z] of Object.entries(view.zones)) {
    if (!z.at) continue
    const [x, y, w, h] = z.at
    if (z.slots) {
      zones.push(el('rect', { x, y, width: w + 1, height: h, fill: z.fill ?? '#00000030' }))
      const size = Math.min(w, h / z.slots)
      for (let i = 0; i < z.slots; i++) zones.push(el('circle', { cx: x + w / 2, cy: y + h - (i + 0.5) * size, r: size * 0.41, fill: '#00000066' }))
    } else if (!z.count || z.fill) zones.push(el('rect', { x, y, width: w, height: h, rx: 18, fill: z.fill ?? '#00000022', stroke: '#ffffff55', 'stroke-width': 3, 'stroke-dasharray': z.fill ? null : '10 10' }))
    if (!z.pieces && z.count) {
      const [a, b] = SIZE.card
      const k = Math.min(w / a, h / b)
      for (let i = Math.min(2, z.count - 1); i >= 0; i--) {
        const back = drawPiece(null, a * k, b * k)
        back.setAttribute('transform', `translate(${x + (w - a * k) / 2 + i * 6} ${y + (h - b * k) / 2 - i * 5})`)
        zones.push(back)
      }
    }
    const label = [z.label, z.layout === 'stack' || !z.pieces ? z.count : null].filter(v => v != null && v !== '').join(' · ')
    if (label && !(z.slots && h > BOARD.h - 60 && y + h + 34 > BOARD.h + 40)) zones.push(words(label, x + w / 2, Math.min(y + h + 24, BOARD.h - 4), 26, '#ffffff', 500))
    if (highlight?.zones.includes(name)) over.push(ring(x, y, w, h))

    for (const spot of place(z)) spots.push(spot)
  }

  // Clear departed pieces first, so the ones that stay keep their place in the page and don't flicker.
  const seen = new Set(spots.map(([p]) => p.id))
  for (const [id, piece] of pieces) if (!seen.has(id)) { piece.g.remove(); pieces.delete(id) }
  let last = null
  for (const [p, px, py, pw, ph] of spots) {
    const look = JSON.stringify([p, Math.round(pw), Math.round(ph)])
    let piece = pieces.get(p.id)
    if (!piece) {
      piece = { g: el('g', { class: 'piece' }) }
      pieces.set(p.id, piece)
      if (!matchMedia('(prefers-reduced-motion: reduce)').matches) piece.g.animate([{ opacity: 0 }, { opacity: 1 }], 250)
    }
    if (piece.look !== look) { piece.g.replaceChildren(drawPiece(p, pw, ph)); piece.look = look }
    piece.g.style.transform = `translate(${px}px, ${py}px)`
    const tap = taps.get(p.id)
    piece.g.classList.toggle('tap', !!tap)
    piece.g.classList.toggle('picked', p.id === picked)
    tappable(piece.g, tap, p.label ?? p.text ?? tr('piece'))
    const next = last ? last.nextSibling : layers.items.firstChild
    if (next !== piece.g) layers.items.insertBefore(piece.g, next)
    last = piece.g
    if (lit.has(p.id)) over.push(ring(px, py, pw, ph))
  }
  for (const { box: [x, y, w, h], label, action } of targets) over.push(tappable(el('rect', { class: 'target', x: x + 4, y: y + 4, width: w - 8, height: h - 8, rx: 10 }), action, label))
  layers.under.replaceChildren(...under)
  layers.zones.replaceChildren(...zones)
  layers.over.replaceChildren(...over)
}
