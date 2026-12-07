import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from model.request import REQUEST_MAX_LENGTH

ANSWERS_URL: str = "/api/v1/answers"


@pytest.mark.parametrize("request_text", ["", "   ", "x" * (REQUEST_MAX_LENGTH + 1)])
def test_invalid_request_uses_problem_response(client: TestClient, request_text: str):
    response: Response = client.post(ANSWERS_URL, json={"request": request_text})
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
