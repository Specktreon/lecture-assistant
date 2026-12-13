import httpx
from fastapi import FastAPI

from lecture_assistant.entrypoints.api import create_app
from lecture_assistant.entrypoints.ingest import create_app as create_ingest_app
from tests.conftest import make_settings


async def test_healthz_reports_ok(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "api"
    assert body["version"]


async def test_ingest_healthz_names_its_service() -> None:
    app = create_ingest_app(make_settings())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        response = await c.get("/healthz")

    assert response.json()["service"] == "ingest"


def test_healthz_is_in_openapi_schema(app: FastAPI) -> None:
    schema = app.openapi()

    assert "/healthz" in schema["paths"]
    assert schema["paths"]["/healthz"]["get"]["operationId"] == "getHealth"
    assert "HealthResponse" in schema["components"]["schemas"]


def test_docs_disabled_in_production() -> None:
    app = create_app(make_settings(app_env="production"))

    assert app.openapi_url is None
    assert app.docs_url is None


async def test_production_responses_ask_for_https() -> None:
    app = create_app(make_settings(app_env="production"))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/healthz")
    assert response.headers["strict-transport-security"].startswith("max-age=31536000")


async def test_readyz_queries_the_database(client: httpx.AsyncClient, db: object) -> None:
    del db  # the fixture provides a migrated test database
    response = await client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "service": "api"}


async def test_readyz_reports_an_unreachable_database() -> None:
    app = create_app(make_settings(database_url="postgresql+asyncpg://nobody:x@127.0.0.1:1/none"))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["type"].endswith("upstream-unavailable")
