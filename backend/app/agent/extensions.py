"""Round 2 Agentic Extension Hooks: Read-Only Tool Contracts, RBAC Policy, and HITL Approval.

Provides clean, typed extension interfaces so an autonomous Agentic AI layer
(e.g. executing transfers or captaincy changes) can be plugged in during Round 2
without refactoring the core GraphRAG pipeline.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Awaitable, Callable, Dict, List, Optional


class Role(str, Enum):
    GUEST = "guest"          # Public scouting Q&A only
    MANAGER = "manager"      # Authenticated FPL manager (squad-aware + HITL write proposals)
    ADMIN = "admin"          # Operations / ETL sync + eval release gates


class ToolAccessMode(str, Enum):
    READ_ONLY = "read_only"
    WRITE_REQUIRES_HITL = "write_requires_hitl"


@dataclass(frozen=True)
class ToolContract:
    name: str
    description: str
    access_mode: ToolAccessMode
    allowed_roles: tuple[Role, ...]
    input_schema: Dict[str, str]
    output_schema: Dict[str, str]


@dataclass
class HITLApprovalRequest:
    action_id: str
    tool_name: str
    actor_role: Role
    manager_id: int
    proposed_payload: Dict[str, Any]
    rationale: str
    approved: Optional[bool] = None
    reviewer_note: Optional[str] = None


# Canonical Round 1 (Read-Only) + Round 2 (HITL Write) Tool Contracts
TOOL_REGISTRY: Dict[str, ToolContract] = {
    "neo4j_read_cypher": ToolContract(
        name="neo4j_read_cypher",
        description="Execute validated read-only Cypher queries against the FPL Knowledge Graph.",
        access_mode=ToolAccessMode.READ_ONLY,
        allowed_roles=(Role.GUEST, Role.MANAGER, Role.ADMIN),
        input_schema={"cypher": "str (read-only MATCH...RETURN)", "limit": "int <= 50"},
        output_schema={"rows": "list[dict]", "row_count": "int"},
    ),
    "neo4j_hybrid_entity_search": ToolContract(
        name="neo4j_hybrid_entity_search",
        description="Full-text + 384d cosine vector search over Player and Team nodes.",
        access_mode=ToolAccessMode.READ_ONLY,
        allowed_roles=(Role.GUEST, Role.MANAGER, Role.ADMIN),
        input_schema={"query": "str", "limit": "int <= 10"},
        output_schema={"entities": "list[dict]", "vector_hits": "list[dict]"},
    ),
    "fpl_read_manager_squad": ToolContract(
        name="fpl_read_manager_squad",
        description="Read public FPL manager picks, bank, Free Transfers, and active chip.",
        access_mode=ToolAccessMode.READ_ONLY,
        allowed_roles=(Role.MANAGER, Role.ADMIN),
        input_schema={"manager_id": "int", "event": "int | None"},
        output_schema={"squad": "dict", "free_transfers": "int"},
    ),
    "fpl_propose_transfer": ToolContract(
        name="fpl_propose_transfer",
        description="Round 2 Hook: Propose a transfer (sell/buy) requiring explicit human approval.",
        access_mode=ToolAccessMode.WRITE_REQUIRES_HITL,
        allowed_roles=(Role.MANAGER,),
        input_schema={"manager_id": "int", "sell_player_id": "int", "buy_player_id": "int"},
        output_schema={"approval_id": "str", "status": "pending_approval"},
    ),
    "fpl_propose_captain": ToolContract(
        name="fpl_propose_captain",
        description="Round 2 Hook: Propose a captain/vice-captain change requiring human approval.",
        access_mode=ToolAccessMode.WRITE_REQUIRES_HITL,
        allowed_roles=(Role.MANAGER,),
        input_schema={"manager_id": "int", "captain_id": "int", "vice_captain_id": "int"},
        output_schema={"approval_id": "str", "status": "pending_approval"},
    ),
}


class PermissionDeniedError(PermissionError):
    """Raised when an actor role attempts to invoke a tool outside its RBAC policy."""


def authorize_tool_call(tool_name: str, role: Role) -> ToolContract:
    """Enforce RBAC policy before any tool executes."""
    contract = TOOL_REGISTRY.get(tool_name)
    if contract is None:
        raise PermissionDeniedError(f"Unknown tool '{tool_name}'.")
    if role not in contract.allowed_roles:
        raise PermissionDeniedError(
            f"Role '{role.value}' is not authorized to invoke '{tool_name}'."
        )
    return contract


@dataclass
class HITLApprovalGate:
    """In-memory / checkpointer-backed approval queue for Round 2 write actions."""

    pending: Dict[str, HITLApprovalRequest] = field(default_factory=dict)

    def submit(self, req: HITLApprovalRequest) -> HITLApprovalRequest:
        authorize_tool_call(req.tool_name, req.actor_role)
        self.pending[req.action_id] = req
        return req

    def resolve(
        self, action_id: str, approved: bool, note: Optional[str] = None
    ) -> HITLApprovalRequest:
        req = self.pending[action_id]
        req.approved = approved
        req.reviewer_note = note
        return req

    async def execute_if_approved(
        self,
        action_id: str,
        executor: Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]],
    ) -> Dict[str, Any]:
        req = self.pending.get(action_id)
        if req is None or req.approved is not True:
            raise PermissionDeniedError(
                f"Action '{action_id}' has not been explicitly approved by a human."
            )
        return await executor(req.proposed_payload)


def list_tool_contracts() -> List[Dict[str, Any]]:
    """Return serializable tool contracts for documentation / introspection."""
    return [
        {
            "name": c.name,
            "access_mode": c.access_mode.value,
            "allowed_roles": [r.value for r in c.allowed_roles],
            "description": c.description,
        }
        for c in TOOL_REGISTRY.values()
    ]
