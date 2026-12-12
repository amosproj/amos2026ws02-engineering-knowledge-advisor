from pathlib import Path

import pytest
from helpers import S3_ENV
from pydantic import ValidationError

from config.settings import (
    DEFAULT_EMBEDDING_DIMENSIONS,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_MAX_UPLOAD_SIZE_BYTES,
    CadQueueSettings,
    SchemaSettings,
    SearchSettings,
    Settings,
    get_settings,
)

ONTOLOGY_PATH: str = "ontology.jsonld"


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("API_PROFILE", raising=False)
    monkeypatch.setenv("API_ONTOLOGY_PATH", ONTOLOGY_PATH)
    for name, value in S3_ENV.items():
        monkeypatch.setenv(name, value)
    return tmp_path


def test_settings_env(isolated: Path):
    env: Path = isolated / ".env"
    env.write_text("API_PROFILE=prod")
    assert Settings().profile == "prod"  # pyright: ignore[reportCallIssue]


def test_settings_reject_unknowns(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("API_PROFILE", "thisprofiledoesnotexist")
    with pytest.raises(ValidationError):
        Settings()  # pyright: ignore[reportCallIssue]


@pytest.mark.parametrize("name", S3_ENV)
def test_settings_require_s3(monkeypatch: pytest.MonkeyPatch, name: str):
    monkeypatch.delenv(name)
    with pytest.raises(ValidationError):
        Settings()  # pyright: ignore[reportCallIssue]


def test_settings_cache(monkeypatch: pytest.MonkeyPatch):
    get_settings.cache_clear()

    monkeypatch.setenv("API_PROFILE", "dev")
    first: Settings = get_settings()

    monkeypatch.setenv("API_PROFILE", "prod")
    assert get_settings() is first

    get_settings.cache_clear()
    assert get_settings().profile == "prod"

    get_settings.cache_clear()  # cleanup


def test_llm_provider_configuration_uses_nested_environment_variables(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("API_LLM_OPENAI__ENABLED", "true")
    monkeypatch.setenv("API_LLM_OPENAI__API_KEY", "test-secret")
    monkeypatch.setenv("API_LLM_OPENAI__DEFAULT_MODEL", "test-model")
    monkeypatch.setenv("API_LLM_DEFAULT_PROVIDER", "openai")

    settings = Settings()  # pyright: ignore[reportCallIssue]

    assert settings.llm_openai.enabled
    assert settings.llm_openai.api_key is not None
    assert settings.llm_openai.api_key.get_secret_value() == "test-secret"
    assert settings.llm_openai.default_model == "test-model"
    assert settings.llm_default_provider == "openai"


def test_hetzner_configuration_uses_nested_environment_variables(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("API_LLM_HETZNER__ENABLED", "true")
    monkeypatch.setenv("API_LLM_HETZNER__API_KEY", "hetzner-test-secret")
    monkeypatch.setenv("API_LLM_HETZNER__DEFAULT_MODEL", "test-model")
    monkeypatch.setenv(
        "API_LLM_HETZNER__MODELS", '["test-model", "other-model", "other-model"]'
    )

    settings = Settings()  # pyright: ignore[reportCallIssue]

    assert settings.llm_hetzner.enabled
    assert settings.llm_hetzner.api_key is not None
    assert settings.llm_hetzner.api_key.get_secret_value() == "hetzner-test-secret"
    assert settings.llm_hetzner.default_model == "test-model"
    assert settings.llm_hetzner.models == ["test-model", "other-model"]


def test_enabled_remote_llm_provider_requires_api_key(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("API_LLM_OPENAI__ENABLED", "true")
    monkeypatch.delenv("API_LLM_OPENAI__API_KEY", raising=False)

    with pytest.raises(ValidationError):
        Settings()  # pyright: ignore[reportCallIssue]


def test_empty_optional_llm_environment_values_are_ignored(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("API_LLM_DEFAULT_PROVIDER", "")
    monkeypatch.setenv("API_LLM_OPENAI__API_KEY", "")
    monkeypatch.setenv("API_LLM_OPENAI__BASE_URL", "")
    monkeypatch.setenv("API_LLM_OPENAI__DEFAULT_MODEL", "")

    settings = Settings()  # pyright: ignore[reportCallIssue]

    assert settings.llm_default_provider is None
    assert settings.llm_openai.api_key is None
    assert settings.llm_openai.base_url is None
    assert settings.llm_openai.default_model is None


def test_embedding_dim_defaults_to_embedding_model(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("API_EMBEDDING_DIMENSIONS", raising=False)
    assert SchemaSettings().embedding_dimensions == DEFAULT_EMBEDDING_DIMENSIONS


def test_embedding_model_defaults_to_fastembed_model(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("API_EMBEDDING_MODEL", raising=False)
    assert Settings().embedding_model == DEFAULT_EMBEDDING_MODEL  # pyright: ignore[reportCallIssue]


def test_embedding_model_comes_from_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("API_EMBEDDING_MODEL", "test/model")
    assert Settings().embedding_model == "test/model"  # pyright: ignore[reportCallIssue]


def test_embedding_dim_come_from_env(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("API_EMBEDDING_DIMENSIONS", "1024")
    assert SchemaSettings().embedding_dimensions == 1024


@pytest.mark.parametrize("dimensions", ["0", "-42", "asdf"])
def test_embedding_dim_must_be_positive(
    monkeypatch: pytest.MonkeyPatch, dimensions: str
):
    monkeypatch.setenv("API_EMBEDDING_DIMENSIONS", dimensions)
    with pytest.raises(ValidationError):
        SchemaSettings()


def test_search_settings_have_defaults():
    assert Settings().search == SearchSettings()  # pyright: ignore[reportCallIssue]


def test_cad_queue_settings_default_to_one_job():
    assert Settings().cad_queue == CadQueueSettings()  # pyright: ignore[reportCallIssue]


def test_max_upload_size_defaults_and_comes_from_env(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("API_MAX_UPLOAD_SIZE_BYTES", raising=False)
    assert Settings().max_upload_size_bytes == DEFAULT_MAX_UPLOAD_SIZE_BYTES  # pyright: ignore[reportCallIssue]

    monkeypatch.setenv("API_MAX_UPLOAD_SIZE_BYTES", "1048576")
    assert Settings().max_upload_size_bytes == 1048576  # pyright: ignore[reportCallIssue]


@pytest.mark.parametrize("value", ["0", "-1", "invalid"])
def test_max_upload_size_must_be_positive(
    monkeypatch: pytest.MonkeyPatch, value: str
):
    monkeypatch.setenv("API_MAX_UPLOAD_SIZE_BYTES", value)
    with pytest.raises(ValidationError):
        Settings()  # pyright: ignore[reportCallIssue]


def test_max_upload_size_cannot_exceed_supported_upload_limit(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv(
        "API_MAX_UPLOAD_SIZE_BYTES", str(DEFAULT_MAX_UPLOAD_SIZE_BYTES + 1)
    )
    with pytest.raises(ValidationError):
        Settings()  # pyright: ignore[reportCallIssue]


def test_cad_queue_settings_come_from_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("API_CAD_QUEUE__MAX_CONCURRENT_JOBS", "3")
    assert Settings().cad_queue.max_concurrent_jobs == 3  # pyright: ignore[reportCallIssue]


@pytest.mark.parametrize("value", ["0", "-1", "invalid"])
def test_cad_queue_settings_reject_invalid_limits(
    monkeypatch: pytest.MonkeyPatch, value: str
):
    monkeypatch.setenv("API_CAD_QUEUE__MAX_CONCURRENT_JOBS", value)
    with pytest.raises(ValidationError):
        Settings()  # pyright: ignore[reportCallIssue]


def test_search_settings_from_env(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("API_SEARCH__TOP_K", "5")
    monkeypatch.setenv("API_SEARCH__MAX_EDGES", "4")
    monkeypatch.setenv("API_SEARCH__CANDIDATE_POOL", "20")
    monkeypatch.setenv("API_SEARCH__MIN_SIMILARITY", "0.8")
    monkeypatch.setenv("API_SEARCH__LEXICAL_MIN_SIMILARITY", "0.5")
    settings = Settings()  # pyright: ignore[reportCallIssue]
    assert settings.search == SearchSettings(
        top_k=5,
        max_edges=4,
        candidate_pool=20,
        min_similarity=0.8,
        lexical_min_similarity=0.5,
    )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("API_SEARCH__TOP_K", "0"),
        ("API_SEARCH__MAX_EDGES", "-1"),
        ("API_SEARCH__CANDIDATE_POOL", "asdf"),
        ("API_SEARCH__MIN_SIMILARITY", "1.5"),
        ("API_SEARCH__LEXICAL_MIN_SIMILARITY", "-0.1"),
    ],
)
def test_search_settings_reject_out_of_range(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()  # pyright: ignore[reportCallIssue]
