"""Run with python -m scripts.seed [--data-dir PATH]. Seeding is idempotent."""
import argparse
from pathlib import Path

from backend.store import Store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args()
    store = Store(args.data_dir)
    print(f"Seed ready: {store.ad_summary()['count']} synthetic ads in {store.db_path}")


if __name__ == "__main__":
    main()
