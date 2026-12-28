"""Install/locate the shared browser runtime. Website extraction belongs upstream."""
from __future__ import annotations

import json
import os
from pathlib import Path

from agent_reach.runtime.result import NEED_SETUP, UPSTREAM_BROKEN, ReachError


def setup() -> dict:
    from agent_reach.runtime import state, tools
    from agent_reach.runtime.run import run_cmd

    state.remember_path(state.root() / "cloak-binaries", "dedicated browser binaries")
    tools.ensure("cloakbrowser")
    exe = tools.resolve("cloakbrowser")
    if not exe:
        raise ReachError(NEED_SETUP, "CloakBrowser executable is missing")
    python = Path(exe).parent / ("python.exe" if os.name == "nt" else "python")
    env = {**tools.install_env(), "CLOAKBROWSER_AUTO_UPDATE": "false",
           "CLOAKBROWSER_CACHE_DIR": str(state.root() / "cloak-binaries"),
           "PYTHONPATH": str(Path(__file__).parents[2])}
    try:
        run_cmd([exe, "install"], timeout=180, env=env)
        result = json.loads(run_cmd([str(python), "-m", "agent_reach.backends.cloak"], timeout=20, env=env))
    except ReachError as exc:
        raise ReachError(exc.code, f"CloakBrowser installation/download failed: {exc.message}",
                         hint=exc.hint or "Reach will use installed Chrome when available. Use browser setup --retry-cloak to retry CloakBrowser.") from exc
    except (ValueError, OSError) as exc:
        raise ReachError(UPSTREAM_BROKEN, f"CloakBrowser installation/download failed: {exc}",
                         hint="Reach will use installed Chrome when available. Use browser setup --retry-cloak to retry CloakBrowser.") from exc
    return {**result, "python": str(python), "backend": "cloakbrowser"}


def binary_details() -> dict:
    """Return the binary cloakbrowser resolves for the current license."""
    from cloakbrowser import binary_info

    info = binary_info()
    if not info.get("installed") or not info.get("binary_path"):
        raise SystemExit("CloakBrowser binary is missing")
    return {"executable": info["binary_path"], "version": info["version"]}


if __name__ == "__main__":
    print(json.dumps(binary_details()))
