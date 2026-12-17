import tempfile
from pathlib import Path

import pytest

from worker.__main__ import Heartbeat


def test_heartbeat_uses_unique_temporary_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr("worker.__main__.time.monotonic", lambda: 20.0)
    with (
        tempfile.NamedTemporaryFile(
            mode="w", prefix="heartbeat-", dir=tmp_path
        ) as first_file,
        tempfile.NamedTemporaryFile(
            mode="w", prefix="heartbeat-", dir=tmp_path
        ) as second_file,
    ):
        first: Heartbeat = Heartbeat(first_file.file, loops=1)
        second: Heartbeat = Heartbeat(second_file.file, loops=1)
        first_path: Path = Path(first_file.name)
        second_path: Path = Path(second_file.name)
        assert first_path != second_path
        assert first_path.parent == tmp_path
        assert second_path.parent == tmp_path

        first.beat(0)
        second.beat(0)

        assert first_file.tell() == len("alive")
        assert second_file.tell() == len("alive")
