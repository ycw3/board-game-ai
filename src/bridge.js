// Connects Claude Code to the running table. Claude Code starts this file itself (see .mcp.json).
import './node-version.js'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js'
import { tools } from './host-tools.js'

const dataDir = process.env.BOARD_DATA ?? fileURLToPath(new URL('../data', import.meta.url))
const NOT_RUNNING = 'The table isn’t running. Start it with “npm start” in the project folder, then try again.'

async function call(name, args) {
  let host
  try { host = JSON.parse(readFileSync(path.join(dataDir, 'host.json'), 'utf8')) } catch { throw Error(NOT_RUNNING) }
  let res
  try {
    res = await fetch(`http://127.0.0.1:${host.port}/${name}`, { method: 'POST', headers: { 'x-host-token': host.token }, body: JSON.stringify(args) })
  } catch { throw Error(NOT_RUNNING) }
  const body = await res.json()
  if (!res.ok) throw Error(body.error)
  return body
}

const server = new McpServer({ name: 'table', version: '0.1.0' })
for (const t of tools) {
  server.registerTool(t.name, { description: t.description, inputSchema: t.input }, async args => {
    try {
      return { content: [{ type: 'text', text: JSON.stringify(await call(t.name, args), null, 1) }] }
    } catch (e) {
      return { isError: true, content: [{ type: 'text', text: e.message }] }
    }
  })
}
await server.connect(new StdioServerTransport())
