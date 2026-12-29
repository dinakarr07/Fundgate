"""FastAPI service: a REST API for the platform and an MCP endpoint for agents."""

import contextlib
import os
from urllib.parse import urlsplit

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel

from .auth import TokenValidator
from .gateway import TOOLS, Gateway, Principal
from .manifest import review


class CallBody(BaseModel):
    args: dict[str, str]


def build_mcp(gateway: Gateway, validator: TokenValidator, url: str) -> MCPServer:
    class Verifier:
        async def verify_token(self, token: str) -> AccessToken | None:
            try:
                c = validator.claims(token)
            except jwt.InvalidTokenError:
                return None
            return AccessToken(token=token, client_id=c["sub"], scopes=c["scope"].split(),
                               expires_at=c["exp"])

    mcp = MCPServer("fundgate", token_verifier=Verifier(),
                    auth=AuthSettings(issuer_url=validator.issuer, resource_server_url=url,
                                      required_scopes=[], validate_token_resource=False))

    def call(name: str, **args: str) -> dict:
        # The session comes from the signed token. Reconnecting doesn't clear what it has read.
        p = validator.principal(get_access_token().token)
        return gateway.call(p, name, args).for_agent()

    def tool(fn):
        return mcp.tool(description=TOOLS[fn.__name__].description)(fn)

    @tool
    def search_plan(query: str) -> dict:
        return call("search_plan", query=query)

    @tool
    def get_member(member_id: str) -> dict:
        return call("get_member", member_id=member_id)

    @tool
    def check_eligibility(member_id: str, quarter: str) -> dict:
        return call("check_eligibility", member_id=member_id, quarter=quarter)

    @tool
    def get_claim(claim_id: str) -> dict:
        return call("get_claim", claim_id=claim_id)

    @tool
    def update_email(member_id: str, email: str) -> dict:
        return call("update_email", member_id=member_id, email=email)

    @tool
    def send_letter(member_id: str, to: str, body: str) -> dict:
        return call("send_letter", member_id=member_id, to=to, body=body)

    return mcp


def create_app(gateway: Gateway, validator: TokenValidator,
               url: str = "http://127.0.0.1:8000/mcp") -> FastAPI:
    mcp = build_mcp(gateway, validator, url)
    mcp_app = mcp.streamable_http_app(
        stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(allowed_hosts=[urlsplit(url).netloc]))

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Fundgate", lifespan=lifespan)

    def caller(authorization: str = Header("")) -> Principal:
        scheme, _, token = authorization.partition(" ")
        try:
            if scheme.lower() != "bearer":
                raise jwt.InvalidTokenError("No bearer token")
            return validator.principal(token)
        except jwt.InvalidTokenError:
            raise HTTPException(401, "Invalid token") from None

    @app.get("/healthz")
    def health() -> dict:
        return {"ok": True, "audit_intact": gateway.audit.intact()}

    @app.post("/v1/tools/{name}")
    def call_tool(name: str, body: CallBody, p: Principal = Depends(caller)) -> dict:
        return gateway.call(p, name, body.args).for_agent()

    @app.get("/v1/approvals")
    def pending(p: Principal = Depends(caller)) -> list[dict]:
        if p.kind != "person" or "action:approve" not in p.scopes:
            raise HTTPException(403, "Only a person with approval rights can see these.")
        return [{"id": a.id, "tool": a.tool, "args": a.args} for a in gateway.approvals.values()
                if a.fund == p.fund and a.status == "pending"]

    @app.post("/v1/approvals/{approval_id}")
    def approve(approval_id: str, p: Principal = Depends(caller)) -> dict:
        try:
            return {"id": gateway.approve(p, approval_id).id, "status": "approved"}
        except PermissionError as e:
            raise HTTPException(403, str(e)) from None

    @app.post("/v1/agents/review")
    def review_agent(manifest: dict, p: Principal = Depends(caller)) -> dict:
        findings = review(manifest)
        return {"publishable": not any(f["level"] == "block" for f in findings),
                "findings": findings}

    app.mount("/", mcp_app)
    return app


def app() -> FastAPI:
    """uvicorn --factory fundgate.server:app"""
    validator = TokenValidator(os.environ["FUNDGATE_TOKEN_KEY"],
                               issuer=os.environ.get("FUNDGATE_ISSUER", "https://id.example"),
                               audience=os.environ.get("FUNDGATE_AUDIENCE", "fundgate"))
    return create_app(Gateway(), validator,
                      os.environ.get("FUNDGATE_URL", "http://127.0.0.1:8000/mcp"))
