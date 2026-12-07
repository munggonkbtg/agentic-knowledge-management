"""Neo4j access for the viewer: one driver per process, read queries only.

Credentials come from `.env` through `depgraph.shared.neo4j_store.load_credentials` (the same reader as G5) and are
never logged or returned. Every query is sent with READ routing. That is a routing hint, not a permission: the real
guarantees are the fixed read-only queries in queries.py and, for a shared deployment, a read-only Neo4j user
(viz/README.md).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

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


def open_driver(env_file: Path) -> Driver:
    from neo4j import GraphDatabase

    creds = load_credentials(env_file)
    if isinstance(creds, list):
        raise CredentialsMissing(f"{', '.join(creds)} not set in {env_file} (see .env.example)")
    uri, auth = creds
    return GraphDatabase.driver(uri, auth=auth, max_connection_lifetime=300)


class Database:
    def __init__(self, driver: Driver, database: str | None = None) -> None:
        self._driver = driver
        self._database = database

    def read(self, query: str, **params: Any) -> list[dict[str, Any]]:
        """Run one read query; rows as dicts. Driver errors become DatabaseUnavailable / QueryFailed."""
        from neo4j import RoutingControl
        from neo4j.exceptions import AuthError, Neo4jError, ServiceUnavailable, SessionExpired

        try:
            rows: list[dict[str, Any]] = self._driver.execute_query(
                query,  # fixed text from queries.py
                parameters_=params,
                routing_=RoutingControl.READ,
                database_=self._database,
                result_transformer_=lambda r: r.data(),
            )
        except (ServiceUnavailable, SessionExpired, AuthError) as e:
            log.warning("neo4j unavailable: %s", type(e).__name__)
            raise DatabaseUnavailable("Neo4j is not reachable") from None
        except Neo4jError as e:
            log.warning("neo4j query failed: %s %s", e.code, e.message)
            raise QueryFailed("Neo4j query failed") from None
        return rows

    def ping(self) -> bool:
        try:
            self._driver.verify_connectivity()
        except Exception:  # health check: any failure means "not reachable"
            return False
        return True

    def close(self) -> None:
        self._driver.close()
