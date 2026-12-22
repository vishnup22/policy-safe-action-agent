"""Inbound webhooks. Authenticated by signature, not by an operator session."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock
from psa.integrations.external import External
from psa.integrations.shopify.webhooks import BadSignatureError, receive

MAX_BODY = 2 * 1024 * 1024


def webhook_routes(sessions: sessionmaker[Session], clock: Clock, external: External) -> APIRouter:
    router = APIRouter()
    credentials = external.shopify.credentials

    @router.post("/webhooks/shopify", include_in_schema=False)
    async def shopify(request: Request) -> dict[str, bool]:
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY:
                raise HTTPException(413, "Body too large")
        try:
            new = await run_in_threadpool(
                receive, sessions, clock, credentials, request.headers, bytes(body)
            )
        except BadSignatureError as error:
            raise HTTPException(401, "Invalid signature") from error
        return {"accepted": new}

    return router
