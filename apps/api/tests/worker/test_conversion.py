import multiprocessing
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from step_documents import DocumentBuilder, box

from services.cad.errors import StepImportError
from services.cad.model import CadModel
from worker.cad import conversion
from worker.cad.conversion import Conversion, convert_step_file
from worker.cad.errors import ConversionTimeoutError, StopRequested

TIMEOUT: int = 60


def _crash(*_: object) -> None:
    os._exit(3)


def _hang(*_: object) -> None:
    time.sleep(TIMEOUT)


def _die_while_writing(_step: Path, _glb: Path, result_path: Path) -> None:
    with result_path.open("wb") as file:
        file.write(b"partial")
        file.flush()
        os._exit(3)


def _hang_after_writing_the_result(_step: Path, _glb: Path, result_path: Path) -> None:
    result_path.write_bytes(b"any")
    time.sleep(TIMEOUT)


def _exit_without_result(*_: object) -> None:
    pass


def _glb_fails(step_path: Path, glb_path: Path, result_path: Path) -> None:
    """The real conversion, with a GLB generator that raises (patched in the child)."""
    from services.cad.glb_generator import GlbGenerator

    def fail(*_: object) -> list[str]:
        raise RuntimeError("boom")

    GlbGenerator.generate = fail  # pyright: ignore[reportAttributeAccessIssue]
    conversion._convert_step_to_glb(step_path, glb_path, result_path)


def convert(
    step_path: Path, timeout: float = TIMEOUT, stopping: threading.Event | None = None
) -> Conversion:
    return convert_step_file(
        step_path,
        step_path.with_suffix(".glb"),
        timeout,
        stopping or threading.Event(),
        lambda: None,
    )


@pytest.fixture(autouse=True)
def no_child_left():
    yield
    assert multiprocessing.active_children() == []


def test_the_model_comes_back_without_its_document(tmp_path: Path):
    builder = DocumentBuilder()
    builder.part("Plate", box())
    step_path: Path = builder.write_step(tmp_path / "plate.step")

    model: CadModel = convert(step_path).model

    assert [occ.name for occ in model.occurrences] == ["Plate"]
    assert model.document is None


def test_a_glb_is_written(tmp_path: Path):
    builder = DocumentBuilder()
    builder.part("Plate", box())
    step_path: Path = builder.write_step(tmp_path / "plate.step")

    result: Conversion = convert(step_path)

    assert result.glb_error is None
    assert step_path.with_suffix(".glb").read_bytes()[:4] == b"glTF"


def test_a_glb_failure_still_returns_the_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    builder = DocumentBuilder()
    builder.part("Plate", box())
    step_path: Path = builder.write_step(tmp_path / "plate.step")
    monkeypatch.setattr(conversion, "_convert_step_to_glb", _glb_fails)

    result: Conversion = convert(step_path)

    assert [occ.name for occ in result.model.occurrences] == ["Plate"]
    assert result.glb_error == "RuntimeError: boom"
    assert not step_path.with_suffix(".glb").exists()


def test_an_invalid_file_raises_the_parser_error(tmp_path: Path):
    step_path: Path = tmp_path / "invalid.step"
    step_path.write_text("not a step file")
    with pytest.raises(StepImportError, match="Could not read STEP file"):
        convert(step_path)


@pytest.mark.parametrize("target", [_crash, _die_while_writing])
def test_a_child_dying_without_its_result_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: Callable[..., None]
):
    monkeypatch.setattr(conversion, "_convert_step_to_glb", target)
    with pytest.raises(StepImportError, match="exit code 3"):
        convert(tmp_path / "any.step")
    assert list(tmp_path.iterdir()) == []


def test_a_child_exiting_without_its_result_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(conversion, "_convert_step_to_glb", _exit_without_result)
    with pytest.raises(StepImportError, match="exit code 0"):
        convert(tmp_path / "any.step")


@pytest.mark.parametrize("target", [_hang, _hang_after_writing_the_result])
def test_a_hanging_child_is_killed_after_the_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: Callable[..., None]
):
    monkeypatch.setattr(conversion, "_convert_step_to_glb", target)
    with pytest.raises(ConversionTimeoutError):
        convert(tmp_path / "any.step", timeout=1)


def test_a_stop_kills_the_child(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(conversion, "_convert_step_to_glb", _hang)
    stopping = threading.Event()
    threading.Timer(1, stopping.set).start()
    started: float = time.monotonic()
    with pytest.raises(StopRequested):
        convert(tmp_path / "any.step", stopping=stopping)
    assert time.monotonic() - started < TIMEOUT / 2
