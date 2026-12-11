from types import SimpleNamespace

import pytest
from fastapi import FastAPI

import main
from services.postgres.vector_store import PgVectorStore


@pytest.mark.anyio
async def test_lifespan_connects_ograg_service_to_postgres_vector_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings: object = SimpleNamespace(profile="test")
    sessions: object = object()
    captured: dict[str, object] = {}

    class FakeEngine:
        async def dispose(self) -> None:
            pass

    class FakeLLM:
        async def close(self) -> None:
            pass

    def create_ograg_service(
        received_settings: object,
        received_sessions: object,
        vector_store: PgVectorStore,
    ) -> object:
        captured["settings"] = received_settings
        captured["sessions"] = received_sessions
        captured["vector_store"] = vector_store
        return object()

    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "create_engine", lambda received: FakeEngine())
    monkeypatch.setattr(main, "create_sessionmaker", lambda engine: sessions)
    monkeypatch.setattr(main, "create_ograg_service", create_ograg_service)
    monkeypatch.setattr(main, "create_llm_service", lambda received: FakeLLM())
    monkeypatch.setattr(
        main, "create_catalog_service", lambda received, ograg: object()
    )

    async with main.lifespan(FastAPI()):
        vector_store: object = captured["vector_store"]
        assert isinstance(vector_store, PgVectorStore)
        assert vector_store.sessions is sessions

    assert captured["settings"] is settings
    assert captured["sessions"] is sessions
