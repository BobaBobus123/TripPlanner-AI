import json
from pathlib import Path

from tripplanner.config import Settings
from tripplanner.main import create_app

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOTS = (
    ROOT / "docs" / "openapi.json",
    ROOT / "tests" / "snapshots" / "openapi.json",
)


def main() -> None:
    app = create_app(Settings(storage_backend="memory"))
    snapshot = json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    for path in SNAPSHOTS:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(snapshot, encoding="utf-8")
        print(f"Updated {path}")


if __name__ == "__main__":
    main()
