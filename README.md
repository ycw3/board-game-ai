# board-game-ai

A shared board for playing games together in one room. The big screen shows the table, everyone's phone shows their private cards, and Claude Code hosts: it sets up games, explains rules and can change anything on the board.

## Set up

You need [Node.js](https://nodejs.org) 20 or newer (check with `node -v`), and [Claude Code](https://code.claude.com/docs) if you want Claude to host.

```bash
npm install
```

## Play

1. Start the table:

   ```bash
   npm start
   ```

2. Open `http://localhost:3000/table` on the big screen.
3. Scan the QR code with each phone and enter a name. Phones need no app or account.
4. Tap **Start** on any phone. Uno is loaded the first time.

To have Claude host, open a second terminal in this folder, run `claude`, and approve the `table` server when asked. Then talk to it:

- "Let's play Connect Four"
- "Undo that, and give Sam two more cards"
- "Explain how wild cards work on the big screen"
- "Let's play Crazy Eights" (Claude writes the game, has bots test it, then loads it)

The table keeps running if you close Claude. The game is saved, so restarting the table picks up where you left off.

## If phones can't connect

- **Same network:** the phones and this computer must be on the same Wi-Fi.
- **Firewall:** allow Node to accept incoming connections if your computer asks.
- **Campus, office or guest Wi-Fi:** these often block devices from reaching each other. Connect everything to one phone's hotspot instead.
- **Wrong address:** if the QR code shows a VPN or virtual address, use one of the others printed at startup, like this:

  ```bash
  BOARD_URL=http://192.168.1.20:3000 npm start
  ```

To use another port, set `PORT`, for example `PORT=4000 npm start`.

## How it works

- `src/server.js` serves the pages and keeps a live connection to every device.
- `src/room.js` holds the only copy of the game: seats, undo history and saving.
- `src/kernel.js` runs the rules and decides what each device may see. Hidden cards are never sent to the wrong phone.
- `src/check.js` has bots play a game many times to catch crashes, dead ends, lost pieces and leaked cards.
- `src/host-tools.js` and `src/bridge.js` are Claude's controls. They only work from this computer.
- `games/` has one file per game. See [docs/writing-games.md](docs/writing-games.md).

Anyone on the same network can join the table or open the big-screen page, so use a network you trust.

```bash
npm test
```
