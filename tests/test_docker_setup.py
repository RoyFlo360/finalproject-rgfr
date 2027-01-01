"""The container boundary (plan §4.9), pinned as data.

Reads docker-compose.yml, Dockerfile and the entrypoint as text/YAML. No Docker
daemon, no network.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "docker-compose.yml"
DOCKERFILE = ROOT / "Dockerfile"
ENTRYPOINT = ROOT / "docker-entrypoint.sh"


@pytest.fixture(scope="module")
def services() -> dict:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]


def test_the_four_services_exist(services: dict) -> None:
    assert set(services) == {"postgres", "redis", "api", "web"}


def test_only_web_publishes_a_public_port(services: dict) -> None:
    web_ports = services["web"].get("ports", [])
    assert any("8501" in str(port) for port in web_ports), web_ports
    for name in ("postgres", "redis"):
        assert "ports" not in services[name], name


def test_api_is_published_on_loopback_only(services: dict) -> None:
    ports = services["api"].get("ports", [])
    assert ports, "api must be reachable by the browser over loopback"
    for port in ports:
        assert str(port).startswith("127.0.0.1:"), port


def test_one_image_one_build(services: dict) -> None:
    builders = [name for name, svc in services.items() if svc.get("build")]
    assert builders == ["api"]
    assert services["api"].get("image") == "customs-rag:local"
    assert services["web"].get("image") == services["api"].get("image")
    for name in ("postgres", "redis"):
        assert "build" not in services[name], name


def test_every_service_has_a_healthcheck(services: dict) -> None:
    for name, svc in services.items():
        assert svc.get("healthcheck", {}).get("test"), name


def test_dockerfile_has_no_healthcheck() -> None:
    lines = [
        line.strip()
        for line in DOCKERFILE.read_text(encoding="utf-8").splitlines()
        if not line.strip().startswith("#")
    ]
    assert not any(line.upper().startswith("HEALTHCHECK") for line in lines)


def test_entrypoint_runs_migrations_then_execs() -> None:
    text = ENTRYPOINT.read_text(encoding="utf-8")
    assert "alembic upgrade head" in text
    assert 'exec "$@"' in text
    assert "RUN_MIGRATIONS" in text


def test_web_does_not_run_migrations(services: dict) -> None:
    assert str(services["web"].get("environment", {}).get("RUN_MIGRATIONS")) == "false"


def test_api_uses_the_app_factory_and_service_urls(services: dict) -> None:
    env = services["api"]["environment"]
    assert env["DATABASE_URL"].startswith("postgresql+psycopg://")
    assert env["REDIS_URL"] == "redis://redis:6379"
    assert "--factory" in services["api"]["command"]


def test_api_waits_for_both_stores(services: dict) -> None:
    depends = services["api"]["depends_on"]
    assert depends["postgres"]["condition"] == "service_healthy"
    assert depends["redis"]["condition"] == "service_healthy"


def test_web_serves_the_ui_directory(services: dict) -> None:
    assert "ui" in services["web"]["command"]


def test_api_mounts_the_snapshot_read_only_and_auto_ingests(services: dict) -> None:
    api = services["api"]
    assert api["environment"]["SNAPSHOT_PATH"] == "/srv/snapshots"
    assert "AUTO_INGEST_ON_START" in api["environment"]
    assert str(api["environment"]["AUTO_INGEST_ON_START"]).endswith("true}") or str(
        api["environment"]["AUTO_INGEST_ON_START"]
    ) == "true"
    mounts = [str(v) for v in api.get("volumes", [])]
    assert any(":/srv/snapshots:ro" in mount for mount in mounts), mounts


def test_dockerfile_copies_project_metadata_for_the_build() -> None:
    """``uv sync`` builds the project, which reads readme + license-files."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "COPY README.md LICENSE NOTICE" in text


def test_dockerfile_copies_prompts_and_alembic_for_runtime() -> None:
    """Runtime and migration assets must be in the image, not just in git."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "COPY prompts/ ./prompts/" in text
    assert "COPY alembic/ ./alembic/" in text
    assert "COPY ui/ ./ui/" in text
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert "prompts/" not in ignored


def test_dockerignore_excludes_secrets_and_tests() -> None:
    ignored = {
        line.strip()
        for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for required in (".env", ".venv/", ".git/", ".codewhale/", "tests/", "docs/", "specs/", "rules/"):
        assert required in ignored, required


def test_reranker_group_is_installed_in_the_image_and_weights_are_cached(
    services: dict,
) -> None:
    """Spec 026: the image installs the optional rerank group and caches HF weights."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    sync_lines = [line for line in text.splitlines() if "uv sync --frozen" in line]
    assert sync_lines and all("--group rerank" in line for line in sync_lines), sync_lines
    api = services["api"]
    assert api["environment"]["HF_HOME"] == "/root/.cache/huggingface"
    mounts = [str(v) for v in api.get("volumes", [])]
    assert any(":/root/.cache/huggingface" in mount for mount in mounts), mounts


def test_rerank_group_pins_cpu_only_torch() -> None:
    """Spec 026: torch must resolve from the CPU index (no CUDA libs in the image)."""
    import tomllib

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    group = pyproject["dependency-groups"]["rerank"]
    assert any(dep.startswith("torch") for dep in group), group
    assert pyproject["tool"]["uv"]["sources"]["torch"] == {"index": "pytorch-cpu"}
    indexes = {entry["name"]: entry for entry in pyproject["tool"]["uv"]["index"]}
    assert indexes["pytorch-cpu"]["url"] == "https://download.pytorch.org/whl/cpu"
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    assert 'source = { registry = "https://download.pytorch.org/whl/cpu" }' in lock
    assert "cuda-toolkit" not in lock
