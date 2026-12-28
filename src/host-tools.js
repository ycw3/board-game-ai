// The controls Claude has over the table. The server runs them; bridge.js offers them to Claude Code.
import { z } from 'zod'

const at = z.object({ x: z.number(), y: z.number(), w: z.number().positive(), h: z.number().positive() })
const item = z.looseObject({
  id: z.string().optional(), text: z.string().optional().describe('large text on the piece'), sub: z.string().optional().describe('small text under it'),
  label: z.string().optional().describe('spoken name, such as "red 7"'), fill: z.string().optional(), ink: z.string().optional(),
  shape: z.enum(['card', 'disc', 'tile']).optional(), svg: z.string().max(200000).optional().describe('a full <svg> document drawn on the piece'),
})
const zone = z.looseObject({
  see: z.enum(['all', 'owner', 'none']).optional(), owner: z.string().optional(), label: z.string().optional(),
  layout: z.enum(['stack', 'row', 'grid', 'up', 'free']).optional(), at: at.optional().describe('where it goes on the big screen, which is 1600 wide and 650 high. Leave out for hands'),
  cols: z.number().int().positive().optional(), slots: z.number().int().positive().optional(), fill: z.string().optional(),
  drop: z.boolean().optional().describe('blank table only: players may put pieces here'), take: z.boolean().optional().describe('blank table only: players may take the top piece'),
})
const change = z.discriminatedUnion('op', [
  z.object({ op: z.literal('move'), from: z.string(), to: z.string(), ids: z.array(z.string()).optional(), count: z.number().int().positive().optional(), pick: z.enum(['top', 'bottom', 'random']).optional() }),
  z.object({ op: z.literal('shuffle'), zone: z.string() }),
  z.object({ op: z.literal('add_items'), zone: z.string(), items: z.array(item).min(1).max(300) }),
  z.object({ op: z.literal('set_item'), id: z.string(), set: item }),
  z.object({ op: z.literal('remove_items'), ids: z.array(z.string()).min(1) }),
  z.object({ op: z.literal('set_zone'), zone: z.string(), set: zone }),
  z.object({ op: z.literal('remove_zone'), zone: z.string() }),
  z.object({ op: z.literal('set_vars'), set: z.record(z.string(), z.unknown()) }),
  z.object({ op: z.literal('set_secret'), set: z.record(z.string(), z.unknown()) }),
])

export const tools = [
  {
    name: 'get_state',
    description: 'See the table: join link, players, whose turn it is, zones and scores. Hidden zones show only a count. Your output may be visible on the big screen, so use reveal only when a fix or a question truly needs it.',
    input: { reveal: z.array(z.string()).optional().describe('names of hidden zones to look inside, or ["all"]') },
    run: (room, { reveal }) => room.describe(reveal),
  },
  {
    name: 'list_games',
    description: 'List the games that are ready to load, from the games folder.',
    input: {},
    run: room => ({ games: room.games(), loaded: room.gameId }),
  },
  {
    name: 'check_game',
    description: 'Have bots play games/<id>.js many times to find crashes, dead ends, lost pieces and leaked secrets. It can’t tell whether the rules are the right ones.',
    input: { id: z.string() },
    run: (room, { id }) => room.check(id),
  },
  {
    name: 'load_game',
    description: 'Check games/<id>.js and put it on the table, ready to start. This ends any game being played. With keep_state it swaps in edited rules for the current game and keeps everyone’s cards.',
    input: { id: z.string(), keep_state: z.boolean().optional() },
    run: (room, { id, keep_state }) => room.load(id, { keepState: keep_state }),
  },
  {
    name: 'start_game',
    description: 'Start the loaded game, or restart it. By default everyone who is connected plays. Pass players, in seating order, to choose.',
    input: { players: z.array(z.string()).optional() },
    run: (room, { players }) => {
      room.start(players ?? (room.phase === 'playing' ? room.state.players : undefined))
      return { started: room.game.meta.name, players: room.state.players }
    },
  },
  {
    name: 'play_for',
    description: 'Make a legal move for a player, for example when their phone has died. Leave out move to list their options, which reveals cards in their hand.',
    input: { player: z.string(), move: z.string().optional() },
    run: (room, { player, move }) => {
      if (!move) return { moves: room.snapshot(player).view?.moves ?? [] }
      room.move(player, move)
      return { done: true, recent: room.state.log.slice(-2) }
    },
  },
  {
    name: 'edit_board',
    description: 'Change the live game directly, ignoring the rules: move or deal pieces, add or restyle pieces and zones, shuffle, or set variables such as turn or score. All changes in one call happen together and count as one undo step. To deal from a hidden pile, use move with count.',
    input: { changes: z.array(change).min(1).max(100) },
    run: (room, { changes }) => ({ done: room.edit(changes) }),
  },
  {
    name: 'undo',
    description: 'Take back the last move or change, or several.',
    input: { steps: z.number().int().positive().optional() },
    run: (room, { steps }) => ({ undone: room.undo(steps) }),
  },
  {
    name: 'say',
    description: 'Show a message on the big screen and every phone, or on one player’s phone only. It stays until replaced. Send empty text to clear it.',
    input: { text: z.string().max(600), to: z.string().optional().describe('a player’s name') },
    run: (room, { text, to }) => { room.say(text, to); return { shown: !!text } },
  },
  {
    name: 'highlight',
    description: 'Draw attention to zones or pieces while explaining something. It clears after the next move. Call it with nothing to clear it.',
    input: { zones: z.array(z.string()).optional(), items: z.array(z.string()).optional() },
    run: (room, args) => { room.point(args); return { done: true } },
  },
  {
    name: 'draw',
    description: 'Draw any picture on the board: a map, track, timer or scoreboard. The board is 1600 wide and 650 high. Reuse an id to replace a drawing.',
    input: { id: z.string().regex(/^[a-z0-9][a-z0-9-]{0,40}$/), svg: z.string().max(200000).describe('a complete <svg xmlns="http://www.w3.org/2000/svg" viewBox="..."> document. Scripts, links and outside images don’t work'), ...at.shape, over: z.boolean().optional().describe('draw on top of the pieces instead of under them') },
    run: (room, { id, ...picture }) => { room.draw(id, picture); return { drawn: id } },
  },
  {
    name: 'erase',
    description: 'Remove a drawing from the board.',
    input: { id: z.string() },
    run: (room, { id }) => { room.draw(id, null); return { erased: id } },
  },
  {
    name: 'remove_player',
    description: 'Free someone’s seat. During a game their hand is kept, and whoever joins under the same name takes it over, which also helps someone who lost their place.',
    input: { player: z.string() },
    run: (room, { player }) => ({ result: room.remove(player) }),
  },
].map(t => ({ ...t, schema: z.object(t.input).strict() }))
