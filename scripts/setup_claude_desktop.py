"""Add this project's MCP server to Claude Desktop on Windows, without touching other settings.

    python scripts/setup_claude_desktop.py             preview, changes nothing
    python scripts/setup_claude_desktop.py --apply     back up the config, then add the server
    python scripts/setup_claude_desktop.py --remove    back up the config, then remove the server

Claude Desktop reads the file only when it starts, so quit it fully and open it again.
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER_NAME = "nexiq"
CONFIG_NAME = "claude_desktop_config.json"


class SetupError(Exception):
    """Nothing was changed. The message says why."""


def server_entry() -> dict:
    # Absolute paths: Claude Desktop starts the server from its own folder.
    python = ROOT / ".venv" / "Scripts" / "python.exe"
    if not python.is_file():
        raise SetupError(f"No virtual environment at {python}. Create it first (see docs/setup.md).")
    return {"command": str(python), "args": [str(ROOT / "server.py")]}


def find_config(local_appdata: Path, appdata: Path) -> Path:
    """Find the folder this Claude Desktop install uses.

    Newer Microsoft Store builds use Claude-Data and leave a '.user-data-left.*' marker in the
    folder they moved away from. The official docs only mention %APPDATA%\\Claude.
    """
    folders = [
        *sorted((local_appdata / "Claude-Data").glob("claude_*")),
        *sorted((local_appdata / "Packages").glob("Claude_*/LocalCache/Roaming/Claude")),
        appdata / "Claude",
    ]
    in_use = [f for f in folders if f.is_dir() and not any(f.glob(".user-data-left.*"))]
    if not in_use:
        raise SetupError("Claude Desktop's settings folder was not found. Start Claude Desktop once.")
    # Prefer a folder that already has the file; otherwise the newest layout.
    return next((f / CONFIG_NAME for f in in_use if (f / CONFIG_NAME).is_file()), in_use[0] / CONFIG_NAME)


def parse(raw: bytes) -> dict:
    if not raw.strip():
        return {}
    try:
        settings = json.loads(raw.decode("utf-8-sig"))
    except ValueError as exc:  # covers bad UTF-8 and bad JSON
        raise SetupError(f"The config file is not valid JSON, so it was left alone: {exc}") from exc
    if not isinstance(settings, dict) or not isinstance(settings.get("mcpServers", {}), dict):
        raise SetupError("The config file has an unexpected structure, so it was left alone.")
    return settings


def add_server(settings: dict, entry: dict) -> dict:
    existing = settings.get("mcpServers", {}).get(SERVER_NAME)
    if existing not in (None, entry):
        raise SetupError(
            f"A different server named '{SERVER_NAME}' is already configured. Run --remove first."
        )
    return {**settings, "mcpServers": {**settings.get("mcpServers", {}), SERVER_NAME: entry}}


def remove_server(settings: dict) -> dict:
    servers = {k: v for k, v in settings.get("mcpServers", {}).items() if k != SERVER_NAME}
    rest = {k: v for k, v in settings.items() if k != "mcpServers"}
    return {**rest, "mcpServers": servers} if servers else rest


def write(path: Path, before: bytes | None, settings: dict) -> Path | None:
    """Replace the file in one step. Returns the backup path, if there was a file to back up."""
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    backup = None
    if before is not None:
        backup = path.with_name(f"{path.name}.backup-{stamp}")
        backup.write_bytes(before)
    temporary = path.with_name(f"{path.name}.nexiq-{stamp}.tmp")
    temporary.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        # Claude Desktop saves its own settings here too; do not overwrite a newer version.
        if (path.read_bytes() if path.exists() else None) != before:
            raise SetupError("The config file changed in the meantime. Run the command again.")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return backup


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--apply", action="store_true", help="add the server")
    action.add_argument("--remove", action="store_true", help="remove the server")
    parser.add_argument("--config", type=Path, help=f"path of {CONFIG_NAME}, if it is not found automatically")
    args = parser.parse_args(arguments)

    try:
        path = args.config or find_config(Path(os.environ["LOCALAPPDATA"]), Path(os.environ["APPDATA"]))
        before = path.read_bytes() if path.is_file() else None
        settings = parse(before or b"")
        updated = remove_server(settings) if args.remove else add_server(settings, server_entry())
        others = [name for name in settings.get("mcpServers", {}) if name != SERVER_NAME]
        print(f"Config file:          {path}{'' if before is not None else ' (will be created)'}")
        print(f"Other MCP servers:    {', '.join(others) or 'none'} (kept)")
        print(f"Other settings:       {len([k for k in settings if k != 'mcpServers'])} top-level entries (kept)")
        if updated == settings:
            print("Nothing to change.")
            return 0
        if not args.remove:
            print(f'Entry for mcpServers: "{SERVER_NAME}": {json.dumps(server_entry(), indent=2)}')
        if not (args.apply or args.remove):
            print("\nPreview only. Add --apply to write it.")
            return 0
        backup = write(path, before, updated)
        print(f"Backup:               {backup or 'not needed, there was no file'}")
        print("Done. Quit Claude Desktop fully (tray icon > Quit), then open it again.")
        return 0
    except (SetupError, OSError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
