"""Export the exact FastAPI OpenAPI schema without running a server.

Usage: python backend/scripts/export_openapi.py path/to/openapi.json
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.main import app


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: export_openapi.py OUTPUT.json")
    target = Path(sys.argv[1])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {target}")


if __name__ == "__main__":
    main()
