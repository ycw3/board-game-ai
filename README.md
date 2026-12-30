# board-game-ai

A shared board for playing games together in one room. The big screen shows the table, everyone's phone shows their private cards, and Claude hosts: it sets up games, explains rules and can change anything on the board. Talk to it in the chat box on the big screen, or ask it something privately on your phone.

## Set up

You need Python 3.11 or newer (check with `python3 --version`), and [Claude Code](https://code.claude.com/docs) if you want Claude to host. Run `claude` once and log in, so the chat boxes can use it.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Play

1. Start the table, with the virtual environment active:

   ```bash
   python -m table
   ```

2. Open `http://localhost:3000/table` on the big screen.
3. Scan the QR code with each phone and enter a name. Phones need no app or account.
4. Choose a game on any phone, then tap **Start**.

| Game | Players |
| --- | --- |
| Peg Solitaire | 1 |
| Scoundrel, a dungeon card game | 1 |
| Checkers | 2 |
| Connect Four | 2 |
| Uno | 2 to 10 |
| Qatan | 2 to 4 |

To stop early, tap **End game** on a player's phone. It asks first, because it ends the game for everyone. In a solo game, your phone also has an **Undo** button.

**Only have one phone?** Open `http://localhost:3000` in a browser tab on the computer to join as a second player.

The game is saved, so restarting the table picks up where you left off.

## Talk to Claude

Tap **Ask Claude** on the big screen or on any phone.

**On the big screen, Claude is the host.** It can do things as well as answer:

- "Let's play Connect Four"
- "Undo that, and give Sam two more cards"
- "Explain how wild cards work on the big screen"
- "Let's play Crazy Eights" (Claude writes the game, has bots test it, then loads it, which can take a few minutes)

Everyone in the room can read this chat. It only appears when the big screen is opened at `localhost` on the computer running the table, so nobody else on the network can give Claude orders.

**On a phone, the chat is private.** Ask "What should I do next?" or "Why can't I play this?" Only that phone sees the question and the answer. Claude is told what that phone shows and how the game works, and it has no way to look anything else up, so it can't reveal another player's cards. It can't change the game either. The chat is cleared when the player leaves or the table restarts.

Each question uses your Claude Code account, including questions from guests. To leave the chat boxes out:

```bash
python -m table --no-chat
```

**In a terminal:** Claude Code can still host from there, and can do things the chat can't, such as change the framework. Open a second terminal in this folder, run `claude`, and approve the `table` server when asked. Claude looks for the virtual environment in `.venv`, so if yours is somewhere else, change the path in `.mcp.json`.

## Languages

Each phone and the big screen can use its own language, so people playing together don't have to share one. Every screen starts in the language its browser is set to, and there's a list to change it: at the bottom of the page on phones, and at the top of the big screen. English and Korean are included, and all the games that come with the table have both.

- **A game with no translation is shown in English.** Tap **Ask Claude to translate it** on the big screen, or ask Claude in a terminal. Claude writes a language pack, which is a file beside the game such as `games/uno.ko.json`.
- **Add a language:** copy `languages/ko.json`, name it after the [language's code](https://en.wikipedia.org/wiki/List_of_ISO_639_language_codes), such as `es.json`, and translate the right-hand sides. It appears in the list the next time a page is loaded. Each game needs its own pack too.
- **Claude's own messages** are written by Claude, which is told which languages are in use. It answers questions in the language they're asked in.

The terminal is always in English.

## Your games

Every game is a single file in `games/` that needs nothing else but the framework:

- **Add a game:** copy its file into `games/`. It appears on phones without a restart.
- **Share or back up a game:** copy its file out, or commit just that file to any repository. Take its language packs too, such as `uno.ko.json`, if you want them.
- **Check a game:** `python -m table.check games/<id>.py`

A game file is Python code that runs on your computer, so only add ones you trust.

`CLAUDE.md` tells Claude to create and change files in `games/` only, unless you ask for more. That's an instruction, not a lock, so `git status` is the way to check what changed.

## If phones can't connect

- **Same network:** the phones and this computer must be on the same Wi-Fi.
- **Firewall:** allow Python to accept incoming connections if your computer asks.
- **Campus, office or guest Wi-Fi:** these often block devices from reaching each other. Connect everything to one phone's hotspot instead.
- **Wrong address:** if the QR code shows a VPN or virtual address, use one of the others printed at startup, like this:

  ```bash
  python -m table --url http://192.168.1.20:3000
  ```

To use another port, add `--port 4000`.

## Debugging

The terminal running the table shows every move, and a full traceback if anything breaks.

- **A game breaks:** the message names the line, such as `KeyError: 'turn' (uno.py, line 84, in apply)`. The move is cancelled, so the game carries on.
- **Test a game without phones:** `python -m table.check games/uno.py`
- **See every message** from phones and from Claude: `python -m table --debug`
- **The chat can't answer:** the reason is in the terminal, such as `Not logged in`. Run `claude` once to log in, or `claude update` if it mentions an unknown option. What players ask is never shown there.
- **A page misbehaves:** errors in the browser pages show up in the terminal too, as `Error in a browser page: ...`
- **Pause inside a game:** put `breakpoint()` in the game file and run the check above.
- **Start over:** stop the table and delete the `data` folder.

Restart the table after editing anything in `table/`. Open pages reload themselves if they're out of date when they reconnect, and changes in `public/` need only a page refresh. A game file is read again when it's loaded.

## How it works

| File | What it does |
| --- | --- |
| `table/engine.py` | Runs the rules and decides what each device may see. Hidden cards are never sent to the wrong phone |
| `table/room.py` | Holds the only copy of the game: seats, undo history and saving |
| `table/server.py` | Serves the pages and keeps a live connection to every device |
| `table/language.py` | Translates what each device is sent, using the packs in `languages/` and `games/` |
| `table/check.py` | Has bots play a game many times to catch crashes, dead ends, lost pieces and leaked cards, and lists what has no translation |
| `table/host_tools.py`, `table/changes.py` | Claude's controls, one function or class each |
| `table/chat.py` | Answers the chat boxes by running Claude Code, with a separate helper for each player and one for the host |
| `table/bridge.py` | Connects Claude Code to those controls. They only work from this computer |
| `games/` | One file per game, and its language packs. See [docs/writing-games.md](docs/writing-games.md) |
| `public/` | The big-screen and phone pages. These are JavaScript, because browsers run nothing else, but they only draw what the server sends |

Anyone on the same network can join the table or open the big-screen page, so use a network you trust.

Run the tests with `pytest`.
