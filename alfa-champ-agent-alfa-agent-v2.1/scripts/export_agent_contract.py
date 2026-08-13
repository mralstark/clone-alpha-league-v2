from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.agent.contract import (  # noqa: E402
    ACTION_SCHEMA_VERSION,
    CONTRACT_DIR,
    PROTOCOL_VERSION,
    calculate_contract_hash,
    generated_schemas,
)


def main() -> None:
    registry = json.loads((CONTRACT_DIR / "action_registry.json").read_text(encoding="utf-8"))
    schemas = generated_schemas()
    for name, schema in schemas.items():
        (CONTRACT_DIR / f"{name}.schema.json").write_text(
            json.dumps(schema, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    contract_hash = calculate_contract_hash(registry, schemas)
    manifest = {
        "protocol_version": PROTOCOL_VERSION,
        "action_schema_version": ACTION_SCHEMA_VERSION,
        "contract_hash": contract_hash,
        "supported_industries": ["horeca", "beauty", "ecommerce"],
    }
    (CONTRACT_DIR / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(contract_hash)


if __name__ == "__main__":
    main()
