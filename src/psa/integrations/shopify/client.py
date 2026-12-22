"""Shopify Admin GraphQL over HTTP. Credentials come from the environment, never the database."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from psa.tools.errors import ToolFailure

DEFAULT_API_VERSION = "2026-10"
PLAN_QUERY = "query Plan { shop { currencyCode plan { partnerDevelopment } } }"


class ShopifyConfigError(RuntimeError):
    """Missing credentials, or a store this project must not touch."""


@dataclass(frozen=True)
class Credentials:
    access_token: str = field(repr=False)
    webhook_secret: str = field(repr=False)


def credentials_from_env(env: Mapping[str, str] | None = None) -> dict[str, Credentials]:
    """Credentials by shop domain.

    One store: SHOPIFY_SHOP, SHOPIFY_ACCESS_TOKEN, SHOPIFY_WEBHOOK_SECRET. Several:
    SHOPIFY_CREDENTIALS_FILE, a JSON object {shop: {access_token, webhook_secret}}.
    """
    env = os.environ if env is None else env
    found: dict[str, Credentials] = {}
    path = env.get("SHOPIFY_CREDENTIALS_FILE", "").strip()
    if path:
        for shop, values in json.loads(Path(path).read_text(encoding="utf-8")).items():
            found[shop.lower()] = Credentials(values["access_token"], values["webhook_secret"])
    shop = env.get("SHOPIFY_SHOP", "").strip().lower()
    token = env.get("SHOPIFY_ACCESS_TOKEN", "").strip()
    secret = env.get("SHOPIFY_WEBHOOK_SECRET", "").strip()
    if shop and token and secret:
        found[shop] = Credentials(token, secret)
    return found


@dataclass
class ShopifyClient:
    shop: str
    access_token: str = field(repr=False)
    http: httpx.Client = field(repr=False)
    api_version: str = DEFAULT_API_VERSION
    max_attempts: int = 3
    sleep: Callable[[float], None] = time.sleep
    _checked: bool = field(default=False, init=False)

    def ensure_development_store(self) -> None:
        """Refuse real shops, as the Stripe gateway refuses live keys."""
        if self._checked:
            return
        shop = self._send(PLAN_QUERY, {}, repeatable=True)["shop"]
        if shop["plan"]["partnerDevelopment"] is not True:
            raise ShopifyConfigError(f"{self.shop} is not a development store")
        if shop["currencyCode"] != "USD":
            raise ShopifyConfigError("only USD stores are supported; policy limits are in USD")
        self._checked = True

    def query(self, document: str, **variables: Any) -> dict[str, Any]:
        self.ensure_development_store()
        return self._send(document, variables, repeatable=True)

    def mutate(self, document: str, **variables: Any) -> dict[str, Any]:
        """Sent once. After a timeout the caller must look before repeating it."""
        self.ensure_development_store()
        return self._send(document, variables, repeatable=False)

    def _send(self, document: str, variables: dict[str, Any], *, repeatable: bool) -> Any:
        attempt = 1
        while True:
            try:
                return self._once(document, variables)
            except ToolFailure as exc:
                throttled = exc.code == "rate_limited"
                again = throttled or (repeatable and exc.retryable)
                if not again or attempt >= self.max_attempts:
                    raise
            self.sleep(0.5 * 2**attempt)
            attempt += 1

    def _once(self, document: str, variables: dict[str, Any]) -> Any:
        try:
            response = self.http.post(
                f"https://{self.shop}/admin/api/{self.api_version}/graphql.json",
                json={"query": document, "variables": variables},
                headers={"X-Shopify-Access-Token": self.access_token},
            )
        except httpx.HTTPError as exc:
            raise ToolFailure("timeout", "could not reach Shopify", retryable=True) from exc
        if response.status_code == 429:
            raise ToolFailure("rate_limited", "Shopify rate limit", retryable=True)
        if response.status_code >= 500:
            raise ToolFailure("server_error", "Shopify server error", retryable=True)
        if response.status_code != 200:
            raise ToolFailure("shopify_rejected", f"Shopify returned {response.status_code}")
        body = response.json()
        errors = body.get("errors")
        if errors:
            codes = {e.get("extensions", {}).get("code") for e in errors if isinstance(e, dict)}  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
            if "THROTTLED" in codes:
                raise ToolFailure("rate_limited", "Shopify rate limit", retryable=True)
            raise ToolFailure("shopify_rejected", f"Shopify rejected the request: {codes}")
        return body["data"]


@dataclass
class ShopifyClients:
    """One client per shop, built on first use."""

    credentials: Mapping[str, Credentials] = field(repr=False)
    http: httpx.Client = field(default_factory=lambda: httpx.Client(timeout=15), repr=False)
    api_version: str = DEFAULT_API_VERSION
    sleep: Callable[[float], None] = time.sleep
    _clients: dict[str, ShopifyClient] = field(default_factory=dict[str, ShopifyClient], init=False)

    @classmethod
    def from_env(cls) -> ShopifyClients:
        version = os.environ.get("SHOPIFY_API_VERSION", "").strip() or DEFAULT_API_VERSION
        return cls(credentials_from_env(), api_version=version)

    def get(self, shop: str) -> ShopifyClient:
        if shop not in self._clients:
            if shop not in self.credentials:
                raise ShopifyConfigError(f"no credentials are configured for {shop}")
            self._clients[shop] = ShopifyClient(
                shop,
                self.credentials[shop].access_token,
                self.http,
                self.api_version,
                sleep=self.sleep,
            )
        return self._clients[shop]
