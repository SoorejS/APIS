"""Compatibility entry point for creating a new isolated demonstration database."""

from backend.scripts.seed_demo_data import main, seed_data


def seed_demo_failure_intelligence(database_path):
    return seed_data(database_path)


if __name__ == "__main__":
    main()
