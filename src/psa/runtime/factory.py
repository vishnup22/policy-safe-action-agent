"""`build_runtime` — the RuntimeFactory used by the API and the eval runner."""

from __future__ import annotations

import importlib
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock
from psa.domain import SystemUnderTest
from psa.executor import UnguardedIssuer
from psa.integrations.external import External
from psa.llm import LLMClient, client_from_env
from psa.policy import PolicyRegistry
from psa.runtime.agent_runtime import PolicySafeRuntime
from psa.runtime.ports import AgentRuntime, RuntimeConfig
from psa.tools import PaymentsGateway, gateway_from_env
from psa.tools.messages import MessageGateway, messages_from_env

POLICY_ROOT = Path(__file__).resolve().parents[3] / "policies"


@lru_cache(maxsize=4)
def default_registry(root: str = str(POLICY_ROOT)) -> PolicyRegistry:
    return PolicyRegistry.from_dir(Path(root))


def _unguarded_issuer(payments: PaymentsGateway) -> UnguardedIssuer:
    """The baseline needs `evals.unguarded`, which the production image doesn't contain."""
    try:
        module = importlib.import_module("evals.unguarded")
    except ModuleNotFoundError as exc:
        raise PermissionError("the baseline system is only available to evals") from exc
    module.check_allowed(payments)
    return module.issue_unguarded_grant


def build_runtime(
    config: RuntimeConfig,
    *,
    sessions: sessionmaker[Session],
    clock: Clock,
    llm: LLMClient | None = None,
    payments: PaymentsGateway | None = None,
    messages: MessageGateway | None = None,
    external: External | None = None,
    registry: PolicyRegistry | None = None,
) -> AgentRuntime:
    """Satisfies `psa.runtime.ports.RuntimeFactory`. Extra keyword args are for tests/demos."""
    external = external or External(
        payments=payments or gateway_from_env(), messages=messages or messages_from_env()
    )
    return PolicySafeRuntime(
        config,
        sessions=sessions,
        clock=clock,
        llm=llm or client_from_env("LLM"),
        external=external,
        registry=registry or default_registry(),
        unguarded=_unguarded_issuer(external.payments)
        if config.system is SystemUnderTest.BASELINE
        else None,
    )
