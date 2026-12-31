"""`cinewave-core`: keys, seed data and the demo reset."""

import argparse
import asyncio
import json
import sys

from .config import Settings, get_settings
from .db import connect, prepare
from .security import generate_key_pem


async def _run(settings: Settings, reset: bool) -> None:
    from .seed import clear, seed

    client = connect(settings)
    try:
        db = client[settings.mongodb_dbname]
        await prepare(db)
        if reset:
            await clear(db)
        for line in await seed(db, settings):
            print(line)
    finally:
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="cinewave-core", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("generate-key", help="print a new JWT_PRIVATE_KEY")
    commands.add_parser("openapi", help="print the OpenAPI document")
    commands.add_parser("seed", help="add the demo accounts, movies, halls and two weeks of shows")
    reset = commands.add_parser("reset-demo", help="delete everything, then seed")
    reset.add_argument("--yes", action="store_true", help="confirm that all data is deleted")
    args = parser.parse_args()

    if args.command == "generate-key":
        print(generate_key_pem().strip().replace("\n", "\\n"))
    elif args.command == "openapi":
        from .main import create_app

        print(json.dumps(create_app(Settings()).openapi(), indent=2, sort_keys=True))
    else:
        settings = get_settings()
        if args.command == "reset-demo" and not args.yes:
            sys.exit(f"This deletes everything in '{settings.mongodb_dbname}'. Add --yes to do it.")
        asyncio.run(_run(settings, reset=args.command == "reset-demo"))


if __name__ == "__main__":
    main()
