"""The compose files parse, and production keeps the infrastructure decisions (docs/legal/DEPENDENCY_DECISIONS.md):
no MinIO (AGPL, development only), no floating `latest` tags, and the key-value store is Valkey at an exact version."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load(rel: str) -> dict:
    return yaml.safe_load((ROOT / rel).read_text())


def test_both_compose_files_parse():
    # docker-compose.yml was unparseable from 61226c3 (a pasted second copy of the services) until 2026-11-08.
    for rel in ("docker-compose.yml", "deploy/docker-compose.prod.yml"):
        assert "services" in _load(rel), rel


def test_production_keeps_out_minio_and_pins_every_image_to_an_exact_version():
    images = {name: svc.get("image", "") for name, svc in _load("deploy/docker-compose.prod.yml")["services"].items()}
    assert not any("minio" in img for img in images.values()), images
    floating = {n: img for n, img in images.items() if not img.startswith("${") and not re.search(r":\d+\.\d+\.\d+", img)}
    assert not floating, f"pin these to an exact version (licence and behaviour depend on it): {floating}"


def test_the_key_value_store_is_a_pinned_valkey_with_its_own_volume():
    for rel in ("docker-compose.yml", "deploy/docker-compose.prod.yml"):
        image = _load(rel)["services"]["redis"]["image"]
        assert re.fullmatch(r"valkey/valkey:\d+\.\d+\.\d+-alpine[\d.]*", image), (rel, image)
    prod = _load("deploy/docker-compose.prod.yml")
    assert prod["services"]["redis"]["volumes"] == ["valkeydata:/data"]
    assert "redisdata" in prod["volumes"]  # Redis's old data stays for rollback until the move is settled
