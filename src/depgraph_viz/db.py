"""Neo4j access for the viewer: one driver per process, read queries only.

Credentials come from `.env` through `depgraph.shared.neo4j_store.load_credentials` (the same reader as G5) and are
never logged or returned. The transport follows NEO4J_URI as for G5 (decision 76): `neo4j+s://` uses the official
Bolt driver; `https://` uses the HTTP Query API client of `depgraph.shared.neo4j_http`, which takes the database from
the URI (`https://<host>/db/<name>`, default `neo4j`). The official driver's own HTTP mode is not used: it is a
preview, needs aiohttp, and cannot resolve the home database, so the viewer failed on an https:// URI.
Bolt queries are sent with READ routing (HTTP has none). That is a routing hint, not a permission: the real
guarantees are the fixed read-only queries in queries.py and, for a shared deployment, a read-only Neo4j user
(viz/README.md).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from depgraph.shared.neo4j_http import HttpDriver, QueryApiError, is_http_uri
from depgraph.shared.neo4j_store import load_credentials

if TYPE_CHECKING:
    from neo4j import Driver

log = logging.getLogger("depgraph_viz")


class DatabaseUnavailable(RuntimeError):
    """Neo4j cannot be reached or rejected the credentials (HTTP 503)."""


class QueryFailed(RuntimeError):
    """Neo4j answered with an error (HTTP 502). The driver's message stays in the server log only."""


class CredentialsMissing(RuntimeError):
    pass


def open_driver(env_file: Path) -> Driver | HttpDriver:
    """Bolt driver for neo4j(+s):// URIs, the HTTP Query API client for http(s):// URIs."""
    from neo4j import GraphDatabase

    creds = load_credentials(env_file)
    if isinstance(creds, list):
        raise CredentialsMissing(f"{', '.join(creds)} not set in {env_file} (see .env.example)")
    uri, auth = creds
    if is_http_uri(uri):
        return HttpDriver(uri, auth)
    return GraphDatabase.driver(uri, auth=auth, max_connection_lifetime=300)


class Database:
    def __init__(self, driver: Driver | HttpDriver, database: str | None = None) -> None:
        self._driver = driver
        self._database = database
        if isinstance(driver, HttpDriver) and database:
            # the HTTP endpoint already names its database (from NEO4J_URI); a second name could disagree
            log.warning("DEPGRAPH_VIZ_DATABASE is ignored with an https:// NEO4J_URI; put /db/<name> in the URI")

    def read(self, query: str, **params: Any) -> list[dict[str, Any]]:
        """Run one read query; rows as dicts. Driver errors become DatabaseUnavailable / QueryFailed."""
        from neo4j.exceptions import AuthError, Neo4jError, ServiceUnavailable, SessionExpired

        try:
            rows = self._read(query, params)
        except (ServiceUnavailable, SessionExpired, AuthError) as e:
            log.warning("neo4j unavailable: %s", type(e).__name__)
            raise DatabaseUnavailable("Neo4j is not reachable") from None
        except Neo4jError as e:
            log.warning("neo4j query failed: %s %s", e.code, e.message)
            raise QueryFailed("Neo4j query failed") from None
        except QueryApiError as e:
            log.warning("neo4j query failed: %s", e)  # "<code>: <message>"
            raise QueryFailed("Neo4j query failed") from None
        return rows

    def _read(self, query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        if isinstance(self._driver, HttpDriver):  # one implicit transaction per request; no routing on HTTP
            return self._driver.query(query, params).records  # query: fixed text from queries.py
        from neo4j import RoutingControl

        rows: list[dict[str, Any]] = self._driver.execute_query(
            query,  # fixed text from queries.py
            parameters_=params,
            routing_=RoutingControl.READ,
            database_=self._database,
            result_transformer_=lambda r: r.data(),
        )
        return rows

    def ping(self) -> bool:
        try:
            self._driver.verify_connectivity()
        except Exception:  # health check: any failure means "not reachable"
            return False
        return True

    def close(self) -> None:
        self._driver.close()
