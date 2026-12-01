#!/usr/bin/env python3
"""dev-kit's per-machine folder `~/.dev-kit`: the only reader and writer of its `config.json`.

The configuration holds `root`, the dev-kit clone that skills name their files from, and
`connectors` ({name: "mcp__<id>"}), the claude.ai connectors that project-init denies. The
folder also holds `rules`, the link to the shared rules that Codex reads.
"""

from __future__ import annotations

import json
from pathlib import Path


def folder(home: Path = Path.home()) -> Path:
    return home / ".dev-kit"


def config_file(home: Path = Path.home()) -> Path:
    return folder(home) / "config.json"


def rules_link(home: Path = Path.home()) -> Path:
    return folder(home) / "rules"


CONFIG = config_file()


def read(path: Path) -> object:
    """The configuration's JSON, which a Windows editor may have saved with a byte order mark."""
    return json.loads(path.read_text(encoding="utf-8-sig"))


def connectors(path: Path = CONFIG) -> dict[str, str]:
    """Connector name -> MCP server prefix (empty when the configuration is absent or unreadable)."""
    try:
        found = read(path).get("connectors", {})
    except (OSError, ValueError):
        return {}
    return {name: prefix for name, prefix in found.items() if str(prefix).startswith("mcp__")}


def record_root(root: Path, path: Path = CONFIG) -> list[str]:
    """Set `root`, keeping the other entries; an unreadable configuration raises ValueError."""
    data = read(path) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    wanted = str(root.resolve())
    if data.get("root") == wanted:
        return []
    data["root"] = wanted
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return [f"dev-kit root recorded in {path}"]
