const COLUMNS = [0, 1, 2, 3, 4, 5, 6]
const ROWS = 6
const COLORS = [['yellow', '#ffcf33'], ['red', '#e0364a']]

export default {
  meta: {
    name: 'Connect Four', min: 2, max: 2,
    rules: [
      'Take turns dropping a disc into one of the seven columns.',
      'First to line up four of their own discs in a row, column or diagonal wins.',
      'If the board fills up first, it’s a draw.',
    ],
  },
  setup(s) {
    s.vars.turn = s.players[0]
    s.players.forEach((p, i) => {
      s.zones[`pile:${p}`] = {
        see: 'all', owner: p, label: `${p} (${COLORS[i][0]})`, layout: 'stack',
        at: { x: i ? 1330 : 90, y: 250, w: 180, h: 180 },
        items: Array.from({ length: 21 }, (_, k) => ({ id: `d${i}-${k}`, by: p, shape: 'disc', fill: COLORS[i][1], label: `${COLORS[i][0]} disc` })),
      }
    })
    for (const c of COLUMNS) s.zones[`col:${c}`] = { see: 'all', label: String(c + 1), layout: 'up', slots: ROWS, fill: '#0b5cad', at: { x: 436 + c * 104, y: 8, w: 104, h: 606 }, items: [] }
  },
  moves(s, p) {
    if (s.vars.turn !== p) return []
    return COLUMNS.filter(c => s.zones[`col:${c}`].items.length < ROWS).map(c => ({ id: `col${c}`, column: c, label: `Column ${c + 1}` }))
  },
  apply(s, p, move, h) {
    h.move(`pile:${p}`, `col:${move.column}`)
    h.say(`${p} drops a disc in column ${move.column + 1}`)
    s.vars.turn = s.players.find(q => q !== p)
  },
  over(s) {
    const at = (c, r) => s.zones[`col:${c}`]?.items[r]?.by
    for (const c of COLUMNS) for (let r = 0; r < ROWS; r++) {
      const p = at(c, r)
      if (p && [[1, 0], [0, 1], [1, 1], [1, -1]].some(([x, y]) => [1, 2, 3].every(k => at(c + x * k, r + y * k) === p))) return { winners: [p] }
    }
    return COLUMNS.every(c => s.zones[`col:${c}`].items.length === ROWS) ? { winners: [] } : null
  },
}
