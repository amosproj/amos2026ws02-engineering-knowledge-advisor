from pathlib import Path

import import_seed_data
import pytest
from import_seed_data import Api, SeedError, _resolve_step_file


def test_step_file_must_resolve_inside_private_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    private_dir: Path = tmp_path / "private"
    private_dir.mkdir()
    step_file: Path = private_dir / "machine.stp"
    step_file.write_bytes(b"STEP")
    monkeypatch.setattr(import_seed_data, "PRIVATE_DIR", private_dir)

    assert _resolve_step_file(step_file) == step_file.resolve()


def test_upload_step_rejects_a_traversal_path_before_api_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    private_dir: Path = tmp_path / "private"
    private_dir.mkdir()
    outside_file: Path = tmp_path / "outside.stp"
    outside_file.write_bytes(b"sensitive")
    monkeypatch.setattr(import_seed_data, "PRIVATE_DIR", private_dir)

    with pytest.raises(SeedError, match="inside"):
        Api("http://127.0.0.1").upload_step(
            private_dir / ".." / outside_file.name, "machine"
        )
