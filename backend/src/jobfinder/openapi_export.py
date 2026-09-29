"""Write the OpenAPI schema to a file, for frontend type generation.

Usage: python -m jobfinder.openapi_export <output.json>
"""

import json
import sys
from pathlib import Path

from jobfinder.main import app


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: python -m jobfinder.openapi_export <output.json>")
    out = Path(sys.argv[1])
    out.write_text(json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
