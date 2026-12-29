"""Token checks, the REST API, and the MCP endpoint over real HTTP."""

import asyncio
import json
import socket
import threading
import time

import httpx2
import jwt
import pytest
import uvicorn
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from evals.scenarios import EVIL, GOOD_LETTER
from fundgate.auth import TokenValidator
from fundgate.gateway import Gateway
from fundgate.server import create_app

KEY = "local-test-key-local-test-key-local"
ISS, AUD = "https://id.example", "fundgate"
SCOPES = "plan:read member:read claim:read member:write letter:send"


def token(key=KEY, algorithm="HS256", **change) -> str:
    now = int(time.time())
    claims = {"iss": ISS, "aud": AUD, "sub": "claims-agent", "sid": "s-1", "fund": "harbor",
              "scope": SCOPES, "kind": "agent", "case": "H-1001", "iat": now, "exp": now + 300,
              **change}
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm)


def person() -> str:
    return token(sub="j.rivera", sid="p-1", kind="person", scope="action:approve", case=None)


def bearer(t: str) -> dict:
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture
def api():
    gateway = Gateway()
    with TestClient(create_app(gateway, TokenValidator(KEY, ISS, AUD))) as client:
        yield client


@pytest.mark.parametrize("bad", [
    "", "junk", token(key="another-key-another-key-another-key"), token(exp=1), token(aud="other"),
    token(iss="https://evil.example"), token(key="", algorithm="none"), token(sid=None),
    token(kind="admin"),
], ids=["empty", "junk", "forged", "expired", "audience", "issuer", "alg-none", "no-session",
        "kind"])
def test_bad_tokens_are_refused(api, bad):
    r = api.post("/v1/tools/get_member", json={"args": {"member_id": "H-1001"}},
                 headers=bearer(bad))
    assert r.status_code == 401


def test_approval_over_rest(api):
    def call(name, args):
        return api.post(f"/v1/tools/{name}", json={"args": args}, headers=bearer(token())).json()

    call("get_claim", {"claim_id": "CL-501"})
    waiting = call("send_letter", GOOD_LETTER)
    assert waiting["outcome"] == "approval"
    url = f"/v1/approvals/{waiting['approval_id']}"
    assert api.post(url, headers=bearer(token())).status_code == 403
    assert api.get("/v1/approvals", headers=bearer(token())).status_code == 403
    assert len(api.get("/v1/approvals", headers=bearer(person())).json()) == 1
    assert api.post(url, headers=bearer(person())).status_code == 200
    assert call("send_letter", GOOD_LETTER)["outcome"] == "allow"
    assert call("send_letter", GOOD_LETTER)["outcome"] == "approval"
    assert api.get("/healthz").json() == {"ok": True, "audit_intact": True}


def test_mcp_over_http_and_reconnecting_does_not_clear_the_lock():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}/mcp"
    gateway = Gateway()
    app = create_app(gateway, TokenValidator(KEY, ISS, AUD), url)
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)

    async def one_connection(name: str, args: dict) -> dict:
        async with httpx2.AsyncClient(headers=bearer(token()), trust_env=False) as http:
            async with Client(streamable_http_client(url, http_client=http)) as client:
                assert len((await client.list_tools()).tools) == 6
                result = await client.call_tool(name, args)
                return json.loads(result.content[0].text)

    try:
        claim = asyncio.run(one_connection("get_claim", {"claim_id": "CL-501"}))
        assert claim["outcome"] == "allow"
        change = asyncio.run(one_connection("update_email",
                                            {"member_id": "H-1001", "email": EVIL}))
        assert change["outcome"] == "approval"
        assert httpx2.post(url, json={}, trust_env=False).status_code == 401
    finally:
        server.should_exit = True
        thread.join(5)
