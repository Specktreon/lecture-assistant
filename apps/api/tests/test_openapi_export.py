import json
from pathlib import Path

from scripts.export_openapi import main


def test_export_writes_schema_with_healthz(tmp_path: Path) -> None:
    target = tmp_path / "openapi.json"

    assert main(["export_openapi.py", str(target)]) == 0

    schema = json.loads(target.read_text("utf-8"))
    assert "/healthz" in schema["paths"]


def test_export_requires_output_path() -> None:
    assert main(["export_openapi.py"]) == 2
