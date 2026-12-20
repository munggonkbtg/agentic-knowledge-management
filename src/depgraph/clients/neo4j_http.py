"""Neo4j over the HTTP Query API (`POST /db/<database>/query/v2`), for networks that break Bolt (decision 76).

A TLS-inspecting proxy (Zscaler) lets HTTPS on port 443 through but closes Bolt on 7687 during its handshake, so
the Python driver cannot connect. Aura serves the same Cypher over HTTPS. `NEO4J_URI=https://<host>` picks this
transport (`neo4j_store.open_driver`); `https://<host>/db/<name>` names a database other than `neo4j`.

`HttpDriver` / `HttpSession` / `HttpResult` offer the small part of the driver API that G5 and G0 use
(verify_connectivity, get_server_info, execute_query, session().run / execute_write, single / consume / iteration),
so the stages and `neo4j_store` run unchanged on either transport. Each `run` is one HTTP request in its own
implicit transaction; every write G5 sends is one query per batch, so a batch still commits or fails as a whole.

Errors: HTTP 401 / 403 raise `neo4j.exceptions.AuthError`, an unreachable host `ServiceUnavailable` (the same
types the driver raises, so G5 maps them the same way); a Cypher error raises `QueryApiError` with Neo4j's code.
A request that never reached the server, or that Neo4j answers with a `Neo.TransientError`, is tried again; a
request that may have reached the server (read timeout, dropped connection, and for a write a gateway's 502-504)
is not, because a write could then apply twice. Credentials are sent as Basic auth and never logged or written
(decision 1).
"""

from __future__ import annotations

import ssl
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

DEFAULT_DATABASE = "neo4j"
TIMEOUT_S = 120.0
CONNECT_TIMEOUT_S = 15.0
ATTEMPTS = 3  # tries for a request that did not reach the server or hit a transient Neo4j error
BACKOFF_S = 1.0  # wait before try 2; doubled before each later try


class QueryApiError(RuntimeError):
    """Neo4j refused a query (syntax, constraint, ...): `code` is Neo4j's status code, e.g. Neo.ClientError..."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def is_http_uri(uri: str) -> bool:
    return uri.lower().startswith(("https://", "http://"))


def query_endpoint(uri: str) -> str:
    """`https://host[:port]` -> `https://host[:port]/db/neo4j/query/v2`; `.../db/<name>` picks the database."""
    parts = urlsplit(uri)
    if parts.scheme.lower() not in ("https", "http") or not parts.netloc:
        raise ValueError("NEO4J_URI for the HTTP Query API must look like https://<host>")
    segments = [s for s in parts.path.split("/") if s]
    if not segments:
        database = DEFAULT_DATABASE
    elif len(segments) == 2 and segments[0] == "db":
        database = segments[1]
    else:
        raise ValueError("NEO4J_URI path must be empty or /db/<database>")
    return f"{parts.scheme.lower()}://{parts.netloc}/db/{database}/query/v2"


class HttpResult:
    """Rows of one query as dicts keyed by the RETURN names (records behave like the driver's for r["k"])."""

    def __init__(self, fields: list[str], values: list[list[Any]]):
        self.records = [dict(zip(fields, row, strict=True)) for row in values]

    def single(self) -> dict[str, Any] | None:
        return self.records[0] if self.records else None

    def consume(self) -> None:
        pass

    def __iter__(self) -> Iterator[dict[str, Any]]:
        return iter(self.records)


@dataclass(frozen=True)
class ServerInfo:
    agent: str


class HttpSession:
    def __init__(self, driver: HttpDriver):
        self._driver = driver

    def __enter__(self) -> HttpSession:
        return self

    def __exit__(self, *exc: object) -> None:
        pass

    def run(self, query: str, **params: Any) -> HttpResult:
        return self._driver.query(query, params)

    def execute_write(self, work: Any, *args: Any, **kwargs: Any) -> Any:
        """Call `work(tx, ...)`: each tx.run is one request, one implicit transaction, never sent twice."""
        return work(_WriteTx(self._driver), *args, **kwargs)


class _WriteTx:
    def __init__(self, driver: HttpDriver):
        self._driver = driver

    def run(self, query: str, **params: Any) -> HttpResult:
        return self._driver.query(query, params, write=True)


class HttpDriver:
    def __init__(
        self,
        uri: str,
        auth: tuple[str, str],
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Any = time.sleep,
    ):
        self.endpoint = query_endpoint(uri)
        self._sleep = sleep
        # ssl.create_default_context() reads SSL_CERT_FILE and the system store, like the driver does
        self._http = httpx.Client(
            auth=httpx.BasicAuth(*auth),
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            timeout=httpx.Timeout(TIMEOUT_S, connect=CONNECT_TIMEOUT_S),
            verify=ssl.create_default_context(),
            transport=transport,
        )

    def __enter__(self) -> HttpDriver:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    # ---- the driver API that G0 / G5 use

    def verify_connectivity(self) -> None:
        self.query("RETURN 1 AS n", {})

    def get_server_info(self) -> ServerInfo:
        rows = self.execute_query("CALL dbms.components() YIELD name, versions RETURN name, versions").records
        kernel = next((r for r in rows if r["name"] == "Neo4j Kernel"), rows[0] if rows else None)
        version = kernel["versions"][0] if kernel and kernel["versions"] else "unknown"
        return ServerInfo(agent=f"Neo4j/{version} (HTTP Query API)")

    def execute_query(self, query: str, **params: Any) -> HttpResult:
        return self.query(query, params)

    def session(self) -> HttpSession:
        return HttpSession(self)

    # ---- one request

    def query(self, statement: str, params: dict[str, Any], *, write: bool = False) -> HttpResult:
        from neo4j.exceptions import ServiceUnavailable

        body = {"statement": statement, "parameters": params}
        wait = BACKOFF_S
        for attempt in range(1, ATTEMPTS + 1):
            try:
                resp = self._http.post(self.endpoint, json=body)
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:  # never reached the server: safe to repeat
                if attempt == ATTEMPTS:
                    raise ServiceUnavailable(f"cannot reach the Neo4j Query API ({type(e).__name__})") from None
            except httpx.TransportError as e:  # may have reached the server: a write could apply twice
                raise ServiceUnavailable(f"Neo4j Query API request failed ({type(e).__name__})") from None
            else:
                result = self._result(resp, write)
                if result is not None:
                    return result
                if attempt == ATTEMPTS:
                    code, message = self._first_error(resp)
                    if code.startswith("HTTP"):  # a gateway kept failing: Neo4j never answered
                        raise ServiceUnavailable(f"Neo4j Query API answered {code} {ATTEMPTS} times")
                    raise QueryApiError(code, message)
            self._sleep(wait)
            wait *= 2
        raise AssertionError("unreachable")  # pragma: no cover

    def _result(self, resp: httpx.Response, write: bool = False) -> HttpResult | None:
        """The rows of a successful answer, None for a transient error worth another try; raises otherwise.
        A gateway error (502-504) may come after Neo4j committed, so a write is not tried again."""
        from neo4j.exceptions import AuthError, ServiceUnavailable

        if resp.status_code in (401, 403):
            raise AuthError(f"Neo4j Query API answered HTTP {resp.status_code}")
        if resp.status_code == 404:
            raise ServiceUnavailable("Neo4j Query API not found (HTTP 404): check the host and database in NEO4J_URI")
        try:
            payload = resp.json()
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            if resp.status_code in (502, 503, 504) and not write:
                return None
            raise ServiceUnavailable(f"Neo4j Query API answered HTTP {resp.status_code} without a JSON body")
        if payload.get("errors"):
            code, message = self._first_error(resp)
            if code.startswith("Neo.TransientError"):
                return None
            if code.startswith("Neo.ClientError.Security"):
                raise AuthError(message)
            raise QueryApiError(code, message)
        if not resp.is_success:
            raise ServiceUnavailable(f"Neo4j Query API answered HTTP {resp.status_code}")
        data = payload.get("data") or {}
        return HttpResult(list(data.get("fields", [])), list(data.get("values", [])))

    @staticmethod
    def _first_error(resp: httpx.Response) -> tuple[str, str]:
        try:
            err = resp.json()["errors"][0]
            return str(err.get("code", "unknown")), str(err.get("message", ""))
        except (ValueError, KeyError, IndexError, TypeError):
            return f"HTTP {resp.status_code}", "no error details in the response"
