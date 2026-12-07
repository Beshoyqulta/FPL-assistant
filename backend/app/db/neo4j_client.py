from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from neo4j import AsyncDriver, AsyncGraphDatabase

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

# Clauses / procedures forbidden in LLM-generated read-only Cypher
FORBIDDEN_CYPHER_PATTERN = re.compile(
    r"\b("
    r"CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|ALTER|GRANT|DENY|REVOKE|"
    r"LOAD\s+CSV|FOREACH|START|TERMINATE"
    r")\b|"
    r"\bCALL\s+(?!db\.index\.(?:vector|fulltext)\.queryNodes\b)",
    re.IGNORECASE,
)


class CypherSafetyError(ValueError):
    """Raised when a generated Cypher query attempts a non-read-only operation."""


def validate_read_only_cypher(cypher: str) -> str:
    """Validate that a Cypher query is strictly read-only and non-empty."""
    cleaned = cypher.strip()
    if not cleaned:
        raise CypherSafetyError("Cypher query is empty.")
    # Strip markdown fences if an LLM accidentally included them
    cleaned = re.sub(r"^```(?:cypher)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    if ";" in cleaned.rstrip(";"):
        raise CypherSafetyError("Multiple Cypher statements are not allowed.")
    cleaned = cleaned.rstrip(";").strip()
    # Strip line and block comments before checking keywords
    no_comments = re.sub(r"//.*?$", "", cleaned, flags=re.MULTILINE)
    no_comments = re.sub(r"/\*.*?\*/", "", no_comments, flags=re.DOTALL)
    match = FORBIDDEN_CYPHER_PATTERN.search(no_comments)
    if match:
        raise CypherSafetyError(
            f"Forbidden Cypher operation detected: '{match.group(0).strip()}'"
        )
    if not re.search(r"\bRETURN\b", no_comments, re.IGNORECASE):
        raise CypherSafetyError("Read-only Cypher query must contain a RETURN clause.")
    return cleaned


class Neo4jClient:
    """Async Neo4j client with schema setup, read-only Cypher execution, and hybrid search."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._driver: Optional[AsyncDriver] = None

    @property
    def driver(self) -> AsyncDriver:
        if self._driver is None:
            self._driver = AsyncGraphDatabase.driver(
                self.settings.neo4j_uri,
                auth=(self.settings.neo4j_user, self.settings.neo4j_password),
            )
        return self._driver

    async def verify_connectivity(self) -> bool:
        try:
            await self.driver.verify_connectivity()
            return True
        except Exception as exc:
            logger.warning("Neo4j connectivity check failed: %s", exc)
            return False

    async def close(self) -> None:
        if self._driver is not None:
            await self._driver.close()
            self._driver = None

    async def ensure_schema(self) -> None:
        """Create unique constraints, full-text index, and vector index idempotently."""
        statements = [
            "CREATE CONSTRAINT player_id_unique IF NOT EXISTS FOR (p:Player) REQUIRE p.id IS UNIQUE",
            "CREATE CONSTRAINT team_id_unique IF NOT EXISTS FOR (t:Team) REQUIRE t.id IS UNIQUE",
            "CREATE CONSTRAINT position_id_unique IF NOT EXISTS FOR (pos:Position) REQUIRE pos.id IS UNIQUE",
            "CREATE CONSTRAINT gameweek_id_unique IF NOT EXISTS FOR (gw:Gameweek) REQUIRE gw.id IS UNIQUE",
            "CREATE CONSTRAINT fixture_id_unique IF NOT EXISTS FOR (f:Fixture) REQUIRE f.id IS UNIQUE",
            "CREATE INDEX player_web_name_idx IF NOT EXISTS FOR (p:Player) ON (p.web_name)",
            "CREATE INDEX player_full_name_idx IF NOT EXISTS FOR (p:Player) ON (p.full_name)",
            "CREATE INDEX team_name_idx IF NOT EXISTS FOR (t:Team) ON (t.name)",
            (
                "CREATE FULLTEXT INDEX player_team_fulltext IF NOT EXISTS "
                "FOR (n:Player|Team) ON EACH [n.full_name, n.web_name, n.second_name, n.name, n.short_name, n.news]"
            ),
        ]
        async with self.driver.session(database=self.settings.neo4j_database) as session:
            for stmt in statements:
                await session.run(stmt)

            # Check if vector index already exists with a different dimension (e.g. 768 -> 384)
            idx_res = await session.run(
                "SHOW VECTOR INDEXES YIELD name, options WHERE name = 'player_profile_vector' RETURN options"
            )
            idx_records = [r.data() async for r in idx_res]
            if idx_records:
                cfg = (idx_records[0].get("options") or {}).get("indexConfig") or {}
                existing_dim = cfg.get("vector.dimensions")
                if existing_dim and int(existing_dim) != self.settings.embedding_dimensions:
                    logger.info(
                        "Recreating player_profile_vector index (%s -> %s dims) and clearing old embeddings.",
                        existing_dim,
                        self.settings.embedding_dimensions,
                    )
                    await session.run("DROP INDEX player_profile_vector IF EXISTS")
                    await session.run(
                        "MATCH (p:Player) REMOVE p.embedding, p.embedded_text_hash"
                    )

            await session.run(
                "CREATE VECTOR INDEX player_profile_vector IF NOT EXISTS "
                "FOR (p:Player) ON (p.embedding) "
                f"OPTIONS {{indexConfig: {{`vector.dimensions`: {self.settings.embedding_dimensions}, "
                "`vector.similarity_function`: 'cosine'}}"
            )
        logger.info("Neo4j constraints and indexes ensured.")

    async def execute_write(
        self, query: str, params: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        async with self.driver.session(database=self.settings.neo4j_database) as session:
            result = await session.run(query, params or {})
            return [record.data() async for record in result]

    async def execute_read_only(
        self,
        cypher: str,
        params: Optional[Dict[str, Any]] = None,
        validate_explain: bool = True,
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """Validate read-only safety + EXPLAIN syntax, then run inside a read transaction."""
        cleaned = validate_read_only_cypher(cypher)
        async with self.driver.session(database=self.settings.neo4j_database) as session:
            if validate_explain:
                explain_res = await session.run(f"EXPLAIN {cleaned}", params or {})
                await explain_res.consume()

            async def _read_tx(tx: Any) -> List[Dict[str, Any]]:
                res = await tx.run(cleaned, params or {})
                rows: List[Dict[str, Any]] = []
                async for record in res:
                    rows.append(_serialize_neo4j_value(record.data()))
                    if len(rows) >= self.settings.cypher_result_limit:
                        break
                return rows

            rows = await session.execute_read(_read_tx)
        return cleaned, rows

    async def fulltext_search_entities(
        self, query_text: str, limit: int = 8
    ) -> List[Dict[str, Any]]:
        """Fuzzy full-text entity resolution over Players and Teams."""
        sanitized = re.sub(r"[^\w\s-]", " ", query_text).strip()
        if not sanitized:
            return []
        tokens = [f"{t}~" for t in sanitized.split() if len(t) >= 2]
        lucene_query = " OR ".join(tokens) if tokens else sanitized
        cypher = """
        CALL db.index.fulltext.queryNodes('player_team_fulltext', $q) YIELD node, score
        RETURN labels(node) AS labels,
               node.id AS id,
               coalesce(node.full_name, node.name) AS name,
               coalesce(node.web_name, node.short_name) AS short_name,
               node.team_name AS team_name,
               node.position AS position,
               node.price_million AS price_million,
               score
        ORDER BY score DESC
        LIMIT $limit
        """
        _, rows = await self.execute_read_only(
            cypher, {"q": lucene_query, "limit": limit}, validate_explain=False
        )
        return rows

    async def vector_search_players(
        self, embedding: List[float], limit: int = 8
    ) -> List[Dict[str, Any]]:
        """Semantic vector search over Player profile summaries (including injury news & set pieces)."""
        cypher = """
        CALL db.index.vector.queryNodes('player_profile_vector', $limit, $embedding)
        YIELD node, score
        RETURN node.id AS id,
               node.full_name AS full_name,
               node.web_name AS web_name,
               node.team_name AS team_name,
               node.position AS position,
               node.price_million AS price_million,
               node.status AS status,
               node.news AS news,
               node.total_points AS total_points,
               node.form AS form,
               score
        ORDER BY score DESC
        """
        _, rows = await self.execute_read_only(
            cypher, {"embedding": embedding, "limit": limit}, validate_explain=False
        )
        return rows


def _serialize_neo4j_value(value: Any) -> Any:
    """Recursively convert Neo4j temporal/node types to JSON-safe Python primitives."""
    if isinstance(value, dict):
        return {k: _serialize_neo4j_value(v) for k, v in value.items() if k != "embedding"}
    if isinstance(value, list):
        return [_serialize_neo4j_value(v) for v in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


_client_singleton: Optional[Neo4jClient] = None


def get_neo4j_client() -> Neo4jClient:
    global _client_singleton
    if _client_singleton is None:
        _client_singleton = Neo4jClient()
    return _client_singleton
