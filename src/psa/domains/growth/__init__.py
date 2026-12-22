"""Business-initiated work: retention, revenue, profitability and operations."""

from psa.core.registry import DomainPack, register_domain
from psa.domains.growth.actions import ACTIONS
from psa.domains.growth.facts import FACTS, GrowthSource
from psa.domains.growth.workflows import WORKFLOWS

REASON_CODES = frozenset(
    {
        "NOT_AUTONOMOUS",
        "CUSTOMER_NOT_FOUND",
        "NO_MARKETING_CONSENT",
        "CUSTOMER_IS_WAITING",
        "CONTACT_TOO_OFTEN",
        "NOT_ABOUT_THEIR_ORDER",
        "DISCOUNT_TOO_LARGE",
        "HIGH_VALUE_OFFER",
        "PRICE_CHANGE_TOO_LARGE",
        "MARGIN_TOO_LOW",
        "PRICE_CHANGE_REVIEW",
        "MISSING_FACT",
        "NO_APPLICABLE_RULE",
    }
)

PACK = register_domain(
    DomainPack(
        name="growth",
        actions=ACTIONS,
        facts=FACTS,
        reason_codes=REASON_CODES,
        fact_source=GrowthSource,
        workflows=WORKFLOWS,
    )
)
