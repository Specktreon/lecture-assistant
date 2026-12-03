import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel

from lecture_assistant.core.errors import PROBLEM_MEDIA_TYPE, NotFoundError


class _Payload(BaseModel):
    email: str
    count: int


@pytest.fixture
def app_with_test_routes(app: FastAPI) -> FastAPI:
    @app.get("/_test/not-found")
    async def raise_not_found() -> None:
        raise NotFoundError("Lecture not found")

    @app.get("/_test/crash")
    async def crash() -> None:
        raise RuntimeError("secret internal detail")

    @app.post("/_test/validate")
    async def validate(payload: _Payload) -> _Payload:
        return payload

    return app


@pytest.fixture
async def test_client(app_with_test_routes: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app_with_test_routes)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def test_unknown_route_returns_problem_json(client: httpx.AsyncClient) -> None:
    response = await client.get("/does-not-exist")

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    body = response.json()
    assert body["status"] == 404
    assert body["title"] == "Not Found"
    assert body["request_id"] == response.headers["X-Request-ID"]


async def test_app_error_maps_to_problem(test_client: httpx.AsyncClient) -> None:
    response = await test_client.get("/_test/not-found")

    assert response.status_code == 404
    body = response.json()
    assert body["type"] == "urn:lecture-assistant:problem:not-found"
    assert body["detail"] == "Lecture not found"


async def test_validation_error_never_echoes_input(test_client: httpx.AsyncClient) -> None:
    response = await test_client.post(
        "/_test/validate", json={"email": "student@example.org", "count": "many"}
    )

    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    body = response.json()
    assert body["type"] == "urn:lecture-assistant:problem:validation-error"
    assert body["errors"][0]["loc"] == ["body", "count"]
    assert "many" not in response.text
    assert "student@example.org" not in response.text


async def test_unhandled_exception_returns_generic_500(test_client: httpx.AsyncClient) -> None:
    response = await test_client.get("/_test/crash")

    assert response.status_code == 500
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    assert "secret internal detail" not in response.text
    body = response.json()
    assert body["type"] == "urn:lecture-assistant:problem:internal-error"
    assert body["request_id"] == response.headers["X-Request-ID"]


async def test_method_not_allowed_is_problem_json(client: httpx.AsyncClient) -> None:
    response = await client.delete("/healthz")

    assert response.status_code == 405
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
