"""Tool-manifest pinning (C-18, C-38, SCT-06).

The tool names, descriptions and schemas are what the model reads and what
decides what it can do, so a silent change to them is a supply-chain attack
(a "rug pull"). We hash the canonical manifest and compare it with the value
committed in tool_manifest.lock:

  * the server refuses to start if they differ (fail closed);
  * CI runs the same check, so an unreviewed change cannot be merged.

To change a tool on purpose: edit tools.py, run
    python -m mcp_server.manifest --update
and get the PR (which now touches tool_manifest.lock) reviewed by CODEOWNERS.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from .tools import EXPECTED_TOOL_NAMES, TOOLS

LOCK_FILE = Path(__file__).with_name("tool_manifest.lock")


def manifest() -> list[dict]:
    return [
        {"name": t.name, "description": t.description, "inputSchema": t.input_schema}
        for t in sorted(TOOLS.values(), key=lambda t: t.name)
    ]


def manifest_hash() -> str:
    canonical = json.dumps(manifest(), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


class ManifestError(RuntimeError):
    pass


def verify() -> str:
    if set(TOOLS) != EXPECTED_TOOL_NAMES:
        raise ManifestError("tool set is not exactly the seven M1 tools")
    expected = LOCK_FILE.read_text().strip() if LOCK_FILE.exists() else ""
    actual = manifest_hash()
    if actual != expected:
        raise ManifestError(
            f"tool manifest changed (lock={expected[:12] or 'missing'}, live={actual[:12]}); "
            "review the change and run `python -m mcp_server.manifest --update`"
        )
    return actual


if __name__ == "__main__":
    if "--update" in sys.argv:
        LOCK_FILE.write_text(manifest_hash() + "\n")
        print("updated", LOCK_FILE, manifest_hash())
    else:
        try:
            print("ok", verify())
        except ManifestError as e:
            print("FAIL", e)
            sys.exit(1)
