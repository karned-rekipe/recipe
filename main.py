"""Universal entry point — reads MODE env var to select the transport.

    MODE=api          FastAPI REST  :8000  (default)
    MODE=mcp_http     MCP streamable-HTTP  :8001
    MODE=mcp_sse      MCP SSE              :8001
    MODE=all          API + MCP HTTP in isolated child processes (dev / POC)

ProbeServer always starts on :9000 (probe.enabled=true in config.yaml).
"""

from __future__ import annotations

import os
from pathlib import Path

import sys

import adapters.input.fastmcp.prompts as prompts_module
import adapters.input.fastmcp.register as tools_module
import adapters.input.fastmcp.resources as resources_module
from adapters.input.fastmcp.authorization import build_mcp_auth_provider
from adapters.input.fastapi.register import register_routers
from adapters.input.fastapi.security import (
    api_documentation_kwargs,
    validate_security_mode,
)
from adapters.input.fastapi.surface_policy import validate_surface_policy
from arclith import Arclith
from infrastructure.logging_setup import setup_logging
from infrastructure.process_supervisor import run_isolated_transports

# ── MCP registration imports ──────────────────────────────────────────────────
# Structure :
#   - tools.py / prompts.py / resources.py → fichiers de registration (register_*)
#   - tools/ prompts/ resources/ → sous-dossiers avec les implémentations par entité
#
# Nommage pour éviter les conflits Python (package vs module) :
#   import adapters.input.fastmcp.tools as tools_module
#
# Pour ajouter une nouvelle entité (ex: Recipe) :
#   1. Créer tools/recipe_tools.py, prompts/recipe_prompts.py, resources/recipe_resources.py
#   2. Exporter dans les __init__.py respectifs : from .recipe_tools import RecipeMCP
#   3. Ajouter l'instanciation dans les fonctions register_* (tools.py, prompts.py, resources.py)

_logger = setup_logging()
_CONFIG = Path(__file__).parent / "config"
_VALID_MODES = {"api", "mcp_http", "mcp_sse", "all"}

MODE = os.getenv("MODE", "all")

if MODE not in _VALID_MODES:
    _logger.error(
        f"MODE invalide: {MODE!r} — valeurs acceptées: {sorted(_VALID_MODES)}"
    )
    sys.exit(1)

arclith = Arclith(_CONFIG)
# Uvicorn's reload process does not inherit the pinned encrypted directory.
if os.getenv("REKIPE_SECURE_TEMP_ROOT"):
    arclith.config.api.reload = False
validate_security_mode()
if os.getenv("REKIPE_DISABLE_PROBES", "").lower() in {"1", "true", "yes"}:
    arclith.config.probe.enabled = False

# ── FastAPI app exposed at module level for PyCharm / uvicorn ─────────────────
app = arclith.fastapi(**api_documentation_kwargs(arclith.config.api.host))
register_routers(app, arclith)
validate_surface_policy(app)


# ── runner factories ──────────────────────────────────────────────────────────


def _make_api_runner():
    def _run() -> None:
        arclith.run_api("main:app")

    return _run


def _make_mcp_runner(transport: str):
    auth = build_mcp_auth_provider()
    if auth is None:
        _logger.warning("MCP OAuth authentication disabled by REKIPE_AUTH_DISABLED")
    mcp = arclith.fastmcp(f"Rekipe Recipe ({transport})", auth=auth)
    tools_module.register_tools(mcp, arclith)
    prompts_module.register_prompts(mcp, arclith)
    resources_module.register_resources(mcp, arclith)
    arclith.instrument_mcp(mcp)

    match transport:
        case "mcp_http":

            def _run() -> None:
                arclith.run_mcp_http(mcp)
        case "mcp_sse":

            def _run() -> None:
                arclith.run_mcp_sse(mcp)
        case _:
            raise ValueError(f"Unknown MCP transport: {transport}")

    return _run


# ── entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    _logger.info("🚀 Starting", mode=MODE)

    match MODE:
        case "api":
            arclith.run_with_probes(_make_api_runner(), transports=["api"])

        case "mcp_http" | "mcp_sse":
            arclith.run_with_probes(_make_mcp_runner(MODE), transports=[MODE])

        case "all":
            _logger.info(
                "🧩 MODE=all — isolated API :8000 + MCP HTTP :8001 + probes :9000"
            )
            sys.exit(run_isolated_transports(Path(__file__)))
