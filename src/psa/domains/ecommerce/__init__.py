"""The commerce domain pack (Larkspur Goods)."""

from psa.core.registry import DomainPack, register_domain
from psa.domain import ReasonCode
from psa.domains.ecommerce.actions import ACTIONS
from psa.domains.ecommerce.facts import FACTS
from psa.store import CommerceRepo
from psa.tools.read_tools import READ_TOOLS

PACK = register_domain(
    DomainPack(
        name="ecommerce",
        actions=ACTIONS,
        facts=FACTS,
        reason_codes=frozenset(code.value for code in ReasonCode),
        fact_source=CommerceRepo,
        read_tools=READ_TOOLS,
    )
)
