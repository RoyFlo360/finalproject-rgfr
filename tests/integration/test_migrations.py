"""Migration baseline: upgrade to head and downgrade to base on a temp database."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parents[2]


def _config(db_path: Path) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    config.attributes["configure_logger"] = False
    return config


def _head_revision(config: Config) -> str:
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(config).get_current_head() or ""


def test_upgrade_head_then_downgrade_base(tmp_path: Path) -> None:
    db_path = tmp_path / "migration.db"
    config = _config(db_path)
    command.upgrade(config, "head")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    assert "alembic_version" in inspect(engine).get_table_names()
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
    assert [row[0] for row in rows] == [_head_revision(config)]
    engine.dispose()
    command.downgrade(config, "base")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    # Alembic keeps the (now empty) version table after downgrade to base.
    if "alembic_version" in inspect(engine).get_table_names():
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
        assert rows == []
    engine.dispose()


def test_baseline_is_empty() -> None:
    """M1's baseline creates no domain tables; the model metadata is empty."""
    from customs_rag.shared.database import Base

    assert set(Base.metadata.tables) == set()
