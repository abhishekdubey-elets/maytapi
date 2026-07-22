"""Print the application's OpenAPI 3.1 schema as JSON (used by `make openapi`)."""

from __future__ import annotations

import orjson

from app.main import app


def main() -> None:
    schema = app.openapi()
    print(orjson.dumps(schema, option=orjson.OPT_INDENT_2).decode())


if __name__ == "__main__":
    main()
