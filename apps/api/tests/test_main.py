from types import SimpleNamespace

import pytest
from fastapi import FastAPI

import main


@pytest.mark.anyio
async def test_lifespan_creates_ograg_service_from_settings_and_sessions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings: object = SimpleNamespace(profile="test")
    sessions = object()
    captured: dict[str, object] = {}

    class FakeEngine:
        async def dispose(self) -> None:
            pass

    class FakeLLM:
        async def close(self) -> None:
            pass

    class FakeEmbeddings:
        async def close(self) -> None:
            captured["embeddings_closed"] = True

    def create_ograg_service(
        received_settings: object, received_sessions: object
    ) -> object:
        captured["settings"] = received_settings
        captured["sessions"] = received_sessions
        return object()

    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "create_engine", lambda received: FakeEngine())
    monkeypatch.setattr(main, "create_sessionmaker", lambda engine: sessions)
    monkeypatch.setattr(main, "create_read_only_sessionmaker", lambda engine: object())
    monkeypatch.setattr(main, "create_ograg_service", create_ograg_service)
    monkeypatch.setattr(main, "create_llm_service", lambda received: FakeLLM())
    monkeypatch.setattr(
        main, "create_catalog_service", lambda received, ograg: object()
    )

    def create_embedding_service(received_settings: object) -> FakeEmbeddings:
        return FakeEmbeddings()

    def create_harness_service(
        received_settings: object,
        received_sessions: object,
        llm: object,
        ograg: object,
        embeddings: object,
    ) -> object:
        return object()

    monkeypatch.setattr(main, "create_embedding_service", create_embedding_service)
    monkeypatch.setattr(main, "create_harness_service", create_harness_service)

    async with main.lifespan(FastAPI()):
        pass

    assert captured["settings"] is settings
    assert captured["sessions"] is sessions
    assert captured["embeddings_closed"] is True
