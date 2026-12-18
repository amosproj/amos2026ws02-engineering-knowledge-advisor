import asyncio
import os
import stat
import tempfile
import threading
from pathlib import Path

import anyio
import pytest

from worker.__main__ import (
    Heartbeat,
    _run_heartbeat_file,
    _temporary_heartbeat_directory,
    _write_heartbeat_file,
)


def test_heartbeat_writes_asynchronously_in_a_private_temp_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr("worker.__main__.time.monotonic", lambda: 20.0)

    async def verify_heartbeat() -> None:
        async with _temporary_heartbeat_directory() as heartbeat_dir:
            assert heartbeat_dir.parent == tmp_path
            if os.name == "posix":
                assert stat.S_IMODE(heartbeat_dir.stat().st_mode) == 0o700

            async with await anyio.open_file(
                heartbeat_dir / "heartbeat", mode="w+"
            ) as heartbeat_file:
                heartbeat = Heartbeat(loops=1)
                heartbeat.beat(0)
                await _write_heartbeat_file(heartbeat, heartbeat_file)
                await heartbeat_file.seek(0)
                assert await heartbeat_file.read() == "alive"

                stopping = threading.Event()
                writer = asyncio.create_task(
                    _run_heartbeat_file(heartbeat, heartbeat_file, stopping)
                )
                await asyncio.sleep(0)
                stopping.set()
                await asyncio.wait_for(writer, timeout=1)

        assert not heartbeat_dir.exists()

    asyncio.run(verify_heartbeat())
