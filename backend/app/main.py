"""FastAPI application: CORS, error shape, routers, tables on startup."""

from __future__ import annotations

import logging
import asyncio
import contextlib
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.db import create_all
from app.tiers import get_catalogue
from app.routers import admin, auth, gate, public
from app.services import conversions

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# Plain English fallbacks, used when the rule came from Pydantic itself.
FIELD_MESSAGES = {
    "name": "Please enter your name (2 to 60 letters).",
    "email": "Please enter a valid email address.",
    "phone": "Enter a 10-digit mobile number starting with 6, 7, 8 or 9.",
    "quantity": "Please choose how many tickets you want.",
    "utr": "The UTR number must be exactly 12 digits.",
    "reason": "Please choose a reason.",
    "qr_text": "Nothing was scanned. Please try again.",
    "username": "Please enter your username.",
    "password": "Please enter your password.",
}


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    create_all()
    settings.warn_about_placeholder_secrets()
    catalogue = get_catalogue()
    logger.info(
        "Ready: %s | %s seats | email mode=%s",
        settings.event_name,
        catalogue.total_seats,
        settings.email_mode,
    )
    for tier in catalogue.tiers:
        logger.info(
            "  %-10s Rs.%-5s (MRP Rs.%-5s) x %4s seats  max off %2s%%%s",
            tier.name, tier.price, tier.mrp or tier.price, tier.seats,
            tier.max_discount_percent,
            f"  optional Rs.{tier.food_coupon} food coupon" if tier.food_coupon else "",
        )
    for offer in catalogue.offers:
        logger.info(
            "  OFFER %-14s %s x %s for Rs.%s (MRP Rs.%s)",
            offer.name, offer.seats, offer.tier, offer.price, offer.mrp or "-",
        )
    worker: asyncio.Task | None = None
    if settings.conversion_sending_enabled and not settings.testing:
        async def retry_loop() -> None:
            while True:
                await asyncio.sleep(max(30, settings.conversion_retry_seconds))
                try:
                    await asyncio.to_thread(conversions.dispatch_pending)
                except Exception:  # noqa: BLE001 - keep the worker alive
                    logger.exception("Conversion retry worker failed")

        worker = asyncio.create_task(retry_loop())
    try:
        yield
    finally:
        if worker is not None:
            worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await worker


app = FastAPI(
    title="Concert Ticket System",
    version="0.5.0",
    description="Sell tickets for one concert: UPI payment, manual approval, one-time QR entry.",
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """Turn Pydantic's long error list into one simple sentence.

    Every error from this API then looks the same:
        {"detail": "Simple English message."}
    """
    first = exc.errors()[0] if exc.errors() else {}
    field = str(first.get("loc", ("", ""))[-1])
    message = str(first.get("msg", ""))
    if message.startswith("Value error, "):      # raised by our own validators
        detail = message.removeprefix("Value error, ")
    else:
        detail = FIELD_MESSAGES.get(field, "Please check what you typed and try again.")
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": detail},
    )


# Only the frontend may call this API from a browser.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(public.router)
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(gate.router)
