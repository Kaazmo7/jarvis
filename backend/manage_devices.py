"""Mint, list, and revoke voice-satellite device tokens (Milestone F) from the
command line — the on-the-PC provisioning path. The same actions are available
in the app (Settings -> Satellites) and over the authenticated /devices API;
this script talks to the DB directly, no running backend needed.

Run from backend/:
    python manage_devices.py add "living room"     # prints the token once
    python manage_devices.py list
    python manage_devices.py revoke <id>

Paste the printed token into the satellite's config as JARVIS_DEVICE_TOKEN.
"""

import argparse
import asyncio

import memory
from auth import create_device_token
from config import get_settings


async def _add(name: str) -> None:
    jti, token = create_device_token(get_settings())
    await memory.create_device_token(jti, name)
    print(f"Device '{name}' created (id: {jti}).")
    print("\nToken (shown once — paste into the satellite's JARVIS_DEVICE_TOKEN):\n")
    print(token)


async def _list() -> None:
    rows = await memory.list_device_tokens()
    if not rows:
        print("No devices.")
        return
    for r in rows:
        print(f"{r['id']}  {r['name']}  (created {r['created_at']})")


async def _revoke(device_id: str) -> None:
    if await memory.delete_device_token(device_id):
        print(f"Revoked {device_id}.")
    else:
        print(f"No such device: {device_id}")


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Manage voice-satellite device tokens.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add", help="mint a token")
    add.add_argument("name")
    sub.add_parser("list", help="list devices")
    revoke = sub.add_parser("revoke", help="revoke a token by id")
    revoke.add_argument("id")
    args = parser.parse_args()

    await memory.init_db()  # ensure the device_tokens table exists on a fresh DB
    if args.cmd == "add":
        await _add(args.name)
    elif args.cmd == "list":
        await _list()
    elif args.cmd == "revoke":
        await _revoke(args.id)


if __name__ == "__main__":
    asyncio.run(_main())
