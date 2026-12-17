import os
import stat
from pathlib import Path

import pytest

import worker.__main__ as worker_main
from worker.__main__ import Heartbeat


@pytest.mark.skipif(
    not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "geteuid"),
    reason="Requires POSIX no-follow file operations",
)
def test_heartbeat_creates_a_private_file_and_touches_its_open_descriptor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(worker_main.time, "monotonic", lambda: 20.0)
    heartbeat_path: Path = tmp_path / "worker-heartbeat"
    target: Path = tmp_path / "target"
    target.write_text("unchanged")
    heartbeat = Heartbeat(heartbeat_path, loops=1)
    try:
        assert stat.S_IMODE(heartbeat_path.stat().st_mode) == 0o600

        heartbeat_path.unlink()
        heartbeat_path.symlink_to(target)
        target_mtime: int = target.stat().st_mtime_ns

        heartbeat.beat(0)

        assert target.stat().st_mtime_ns == target_mtime
    finally:
        heartbeat.close()


@pytest.mark.skipif(
    not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "geteuid"),
    reason="Requires POSIX no-follow file operations",
)
def test_heartbeat_rejects_a_preexisting_symlink(tmp_path: Path):
    target: Path = tmp_path / "target"
    target.write_text("unchanged")
    heartbeat_path: Path = tmp_path / "worker-heartbeat"
    heartbeat_path.symlink_to(target)
    target_mtime: int = target.stat().st_mtime_ns

    with pytest.raises(OSError):
        Heartbeat(heartbeat_path, loops=1)

    assert target.stat().st_mtime_ns == target_mtime


@pytest.mark.skipif(
    hasattr(os, "O_NOFOLLOW") and hasattr(os, "geteuid"),
    reason="POSIX no-follow file operations are available",
)
def test_heartbeat_fails_closed_without_posix_no_follow_support(tmp_path: Path):
    with pytest.raises(RuntimeError, match="POSIX no-follow support"):
        Heartbeat(tmp_path / "worker-heartbeat", loops=1)
