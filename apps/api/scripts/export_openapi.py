"""Write the `api` process OpenAPI schema to a file, without starting a server.

Usage: uv run python scripts/export_openapi.py <output.json>
"""

import json
import sys
from pathlib import Path

from pydantic import SecretStr

from lecture_assistant.core.config import Settings
from lecture_assistant.entrypoints.api import create_app

# The schema does not depend on settings; placeholders avoid needing a real .env.
_SCHEMA_ONLY_SETTINGS = Settings(
    _env_file=None,
    database_url="postgresql+asyncpg://schema:schema@localhost:5432/schema",
    redis_url="redis://localhost:6379/0",
    supabase_url="http://localhost:54321",
    supabase_anon_key=SecretStr("schema-only"),
    supabase_service_role_key=SecretStr("schema-only"),
    hash_salt=SecretStr("schema-only-placeholder"),
)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write("usage: export_openapi.py <output.json>\n")
        return 2
    schema = create_app(_SCHEMA_ONLY_SETTINGS).openapi()
    Path(argv[1]).write_text(
        json.dumps(schema, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
