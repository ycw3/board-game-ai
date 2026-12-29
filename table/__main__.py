"""Start the table: python -m table"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import errno
import logging
import shutil
import signal
import sys

try:
    from .engine import TableError
    from .server import TableServer
except ModuleNotFoundError as error:
    sys.exit(f"The {error.name} library is missing. Activate your virtual environment, then run: pip install -r requirements.txt")


async def run(options: argparse.Namespace) -> None:
    claude = None if options.no_chat else shutil.which("claude")
    server = TableServer(port=options.port, url=options.url, claude=claude)
    stopping = asyncio.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # Windows
            asyncio.get_running_loop().add_signal_handler(name, stopping.set)
    try:
        await server.start()
        print(f"\nBig screen:  http://localhost:{server.port}/table\nPhones:      {server.join_url}")
        if not options.url and server.other_urls:
            print(f"If phones can’t connect, try: {'  '.join(server.other_urls)}")
        if claude:
            print("Chat:        on. Questions use your Claude Code account. Turn it off with --no-chat.")
        elif not options.no_chat:
            print("Chat:        off, because Claude Code isn’t installed.")
        print("\nPhones must be on the same network as this computer. Press Ctrl+C to stop; the game is saved.\n", flush=True)
        await stopping.wait()
    except TableError as error:
        sys.exit(str(error))
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            raise
        sys.exit(f"Port {options.port} is already in use. The table may already be running, or try: python -m table --port {options.port + 1}")
    finally:
        await server.stop()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m table", description="Run the shared game table.")
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--url", help="the address to put in the QR code, if the one found is wrong")
    parser.add_argument("--no-chat", action="store_true", help="leave out the chat boxes, which use your Claude Code account")
    parser.add_argument("--debug", action="store_true", help="also show every message from phones and from Claude")
    options = parser.parse_args()
    logging.basicConfig(format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("table").setLevel(logging.DEBUG if options.debug else logging.INFO)
    asyncio.run(run(options))


if __name__ == "__main__":
    main()
