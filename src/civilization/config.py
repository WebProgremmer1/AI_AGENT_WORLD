"""Settings read from environment variables (and an optional .env file).

Credentials are never read here: the Anthropic SDK finds them itself
(ANTHROPIC_API_KEY or an `ant auth login` profile).
"""

import os
from pathlib import Path

from pydantic import BaseModel


class Settings(BaseModel):
    model: str = "claude-opus-5-5"
    effort: str = "low"
    max_llm_calls: int = 500
    use_fallbacks: bool = True
    calls_per_citizen_day: int = 20


def load_dotenv(path: Path = Path(".env")) -> None:
    """Minimal .env loader: KEY=VALUE lines; never overrides real env vars."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if value.strip():
            os.environ.setdefault(key.strip(), value.strip())


def load_settings(env: dict[str, str] | None = None) -> Settings:
    env = dict(os.environ) if env is None else env
    defaults = Settings()
    return Settings(
        model=env.get("CIV_MODEL", defaults.model),
        effort=env.get("CIV_EFFORT", defaults.effort),
        max_llm_calls=int(env.get("CIV_MAX_LLM_CALLS", defaults.max_llm_calls)),
        use_fallbacks=env.get("CIV_FALLBACKS", "1") not in ("0", "false", "no"),
        calls_per_citizen_day=int(
            env.get("CIV_CALLS_PER_CITIZEN_DAY", defaults.calls_per_citizen_day)
        ),
    )
