"""Token validation. A Principal is only ever built here."""

import jwt

from .gateway import Principal

REQUIRED = ["exp", "iat", "iss", "aud", "sub", "sid", "fund", "scope", "kind"]


class TokenValidator:
    """The algorithm is pinned, so a token can't choose how it is checked.

    Local runs use HS256. For Entra ID, pass the tenant's signing key and algorithm="RS256".
    """

    def __init__(self, key, issuer: str, audience: str, algorithm: str = "HS256") -> None:
        self.key, self.issuer, self.audience = key, issuer, audience
        self.algorithm = algorithm

    def claims(self, token: str) -> dict:
        return jwt.decode(token, self.key, algorithms=[self.algorithm], issuer=self.issuer,
                          audience=self.audience, options={"require": REQUIRED})

    def principal(self, token: str) -> Principal:
        c = self.claims(token)
        if c["kind"] not in ("agent", "person"):
            raise jwt.InvalidTokenError("Unknown kind")
        return Principal(subject=c["sub"], fund=c["fund"], scopes=frozenset(c["scope"].split()),
                         session=c["sid"], case_member=c.get("case"), kind=c["kind"])
