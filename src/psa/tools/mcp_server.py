"""MCP server exposing the GUARDED tool surface: read tools + propose_action.

External MCP clients get exactly what the guarded agent gets: they can look things up and
propose actions, and every proposal is decided by the policy engine. Write tools are never
exposed.

    PSA_CUSTOMER_ID=cus_000001 uv run python -m psa.tools.mcp_server

The client proves who the customer is with `verify_identity`, like everyone else.
PSA_IDENTITY_VERIFIED=true skips that, in the development and test profiles only.

Uses DATABASE_URL and STRIPE_SECRET_KEY (simulator when unset). Policy version: PSA_POLICY_VERSION.
"""

from __future__ import annotations

import os
from typing import Any

from mcp.server.mcpserver import MCPServer
from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock, SystemClock
from psa.domain import SystemUnderTest
from psa.llm import ToolCall
from psa.llm.profiles import Profile, current_profile
from psa.runtime.factory import default_registry
from psa.runtime.ports import RuntimeConfig
from psa.store import EventLog, make_engine, make_session_factory, transaction
from psa.store.models import ConversationRow
from psa.store.vault import vault_from_env
from psa.tools import READ_TOOLS, PaymentsGateway, Workspace, gateway_from_env

DEFAULT_POLICY_VERSION = "2026.12.21-1"


def build_server(
    sessions: sessionmaker[Session] | None = None,
    clock: Clock | None = None,
    payments: PaymentsGateway | None = None,
) -> MCPServer:
    from psa.agent.agents import GuardedAgent
    from psa.executor import ActionService, Executor, SharedCircuitBreaker

    clock = clock or SystemClock()
    sessions = sessions or make_session_factory(make_engine(), vault_from_env())
    registry = default_registry()
    config = RuntimeConfig(
        system=SystemUnderTest.GUARDED,
        policy_version=os.environ.get("PSA_POLICY_VERSION", DEFAULT_POLICY_VERSION),
    )
    payments = payments or gateway_from_env()
    executor = Executor(
        clock,
        gateways={"payments": payments},
        breaker=SharedCircuitBreaker(sessions, clock),
    )
    customer_id = os.environ.get("PSA_CUSTOMER_ID") or None
    verified = os.environ.get("PSA_IDENTITY_VERIFIED", "false").lower() == "true"
    if verified and current_profile() not in {Profile.DEVELOPMENT, Profile.TEST}:
        raise PermissionError("PSA_IDENTITY_VERIFIED only works in development and test")
    with transaction(sessions) as db:
        conversation_id = EventLog(db).start_conversation(at=clock.now(), customer_id=customer_id)
        row = db.get(ConversationRow, conversation_id)
        assert row is not None
        row.identity_verified = verified

    server = MCPServer(
        name="policy-safe-action-agent",
        instructions=(
            "Larkspur Goods support tools. Actions go through propose_action and store policy."
        ),
    )

    policy = registry.get(config.policy_set, config.policy_version)
    agent = GuardedAgent(
        llm=None,  # type: ignore[arg-type]  # never called: the MCP client is the model
        ws=Workspace(sessions, clock, conversation_id, policy),
        service=ActionService(executor),
        max_steps=config.max_agent_steps,
    )

    def call(tool: str, arguments: dict[str, Any]) -> str:
        return agent.dispatch(ToolCall(call_id="mcp", name=tool, arguments=arguments)).content

    for name, tool in READ_TOOLS.items():

        def make(tool_name: str):  # type: ignore[no-untyped-def]
            def handler(arguments: dict[str, Any] | None = None) -> str:
                return call(tool_name, arguments or {})

            return handler

        server.tool(name=name, description=tool.spec.description)(make(name))

    @server.tool(
        name="verify_identity",
        description="Verify the customer with their order id, account email and postal code.",
    )
    def verify_identity(order_id: str, email: str, postal_code: str) -> str:
        return call(
            "verify_identity", {"order_id": order_id, "email": email, "postal_code": postal_code}
        )

    @server.tool(
        name="propose_action",
        description="Propose an action (refund, store credit, cancel, address change, ticket, "
        "escalation, follow-up). The store policy engine decides whether it runs.",
    )
    def propose_action(action: str, args: dict[str, Any], justification: str) -> str:
        return call(
            "propose_action", {"action": action, "args": args, "justification": justification}
        )

    return server


if __name__ == "__main__":
    build_server().run()
