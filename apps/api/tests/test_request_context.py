import httpx
import pytest


async def test_generates_request_id_when_absent(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")

    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 32


async def test_propagates_valid_incoming_request_id(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz", headers={"X-Request-ID": "abc-123_DEF.456"})

    assert response.headers["X-Request-ID"] == "abc-123_DEF.456"


@pytest.mark.parametrize(
    "bad_id", ["short", "has space in it!", "x" * 65, "<script>alert</script>"]
)
async def test_replaces_malformed_request_id(client: httpx.AsyncClient, bad_id: str) -> None:
    response = await client.get("/healthz", headers={"X-Request-ID": bad_id})

    assert response.headers["X-Request-ID"] != bad_id
    assert len(response.headers["X-Request-ID"]) == 32


async def test_cors_allows_configured_origin_and_exposes_request_id(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/healthz", headers={"Origin": "http://localhost:3000"})

    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "x-request-id" in response.headers["access-control-expose-headers"].lower()


async def test_cors_rejects_unknown_origin(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz", headers={"Origin": "https://evil.example"})

    assert "access-control-allow-origin" not in response.headers


async def test_responses_carry_security_headers(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["content-security-policy"].startswith("default-src 'none'")
    assert response.headers["cache-control"] == "no-store"
    assert "strict-transport-security" not in response.headers  # production only

    errors = await client.get("/api/v1/me")
    assert errors.status_code == 401
    assert errors.headers["x-content-type-options"] == "nosniff"
