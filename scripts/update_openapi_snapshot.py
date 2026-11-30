import json
from pathlib import Path

from tripplanner.config import Settings
from tripplanner.main import create_app

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "tests" / "snapshots" / "openapi.json"


def main() -> None:
    app = create_app(Settings(storage_backend="memory"))
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(
        json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Updated {SNAPSHOT}")


if __name__ == "__main__":
    main()
