"""Worker health: liveness vs readiness, without leaking secrets (M2).

- **Liveness** -- the process is up.  Always ``ok`` when this code
  runs; it must never depend on config or network, or an orchestrator
  would restart-loop a worker that is merely unconfigured.
- **Readiness** -- the worker can actually take a call: LiveKit
  config present *and* the voice SDK importable.  Dependency checks
  use :func:`importlib.util.find_spec` -- they locate modules without
  importing them, so probing health has no side effects and works in
  the API container where the SDK is deliberately absent.

Only *presence booleans* and missing variable **names** are reported.
Values are never copied into the result, so the endpoint is safe to
expose to a load balancer / uptime probe.
"""
from __future__ import annotations

import importlib.util
import os
from typing import Any, Dict, Mapping, Optional, Sequence

REQUIRED_ENV = ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
# Provider keys the plugins read; absence degrades STT/TTS/LLM, and the
# worker entrypoint surfaces that at call time.  Reported, not gating.
OPTIONAL_ENV = ("DEEPGRAM_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY",
                "VOICE_API_BASE", "VOICE_BROKER_NAME", "VOICE_WORKER_NAME")
REQUIRED_MODULES = ("livekit.agents", "livekit.plugins.deepgram",
                    "livekit.plugins.google", "livekit.plugins.silero")


def _module_present(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False  # parent package absent, etc.


def worker_health(env: Optional[Mapping[str, str]] = None,
                  active_sessions: int = 0,
                  modules: Sequence[str] = REQUIRED_MODULES
                  ) -> Dict[str, Any]:
    """Health snapshot; safe to JSON-serialise and expose unauthenticated."""
    source = os.environ if env is None else env
    config = {name: bool((source.get(name) or "").strip())
              for name in REQUIRED_ENV}
    optional = {name: bool((source.get(name) or "").strip())
                for name in OPTIONAL_ENV}
    dependencies = {name: _module_present(name) for name in modules}
    missing_env = [name for name, present in config.items() if not present]
    missing_modules = [name for name, present in dependencies.items()
                       if not present]
    ready = not missing_env and not missing_modules
    return {
        "liveness": {"status": "ok"},
        "readiness": {
            "status": "ready" if ready else "not_ready",
            "config_present": config,
            "optional_config_present": optional,
            "dependencies_present": dependencies,
            "missing_env": missing_env,
            "missing_modules": missing_modules,
        },
        "active_sessions": max(0, int(active_sessions)),
    }
