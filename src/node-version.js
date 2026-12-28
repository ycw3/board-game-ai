// Imported first, so an old Node.js gets a clear message instead of a crash halfway through a game.
const NEEDED = 20

if (Number(process.versions.node.split('.')[0]) < NEEDED) {
  console.error(`\nThe game table needs Node.js ${NEEDED} or newer, but this is ${process.version}.\nInstall a newer version from https://nodejs.org, open a new terminal, and try again.\n`)
  process.exit(1)
}
