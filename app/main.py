"""FastAPI application entry point and REST API endpoints."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import BASE_DIR
from app.schemas import (
    DecisionRequest,
    HealthResponse,
    TicketCreateRequest,
    TicketDetailResponse,
    TicketListResponse,
)
from app.service import (
    SupportAgentService,
    TicketNotFoundError,
    TicketNotPendingError,
)


def create_app(service: SupportAgentService | None = None) -> FastAPI:
    """Build the FastAPI application with an optional injected service for testing."""

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        if service is not None:
            fastapi_app.state.service = service
            yield
        else:
            owned_service = SupportAgentService()
            fastapi_app.state.service = owned_service
            try:
                yield
            finally:
                owned_service.close()

    fastapi_app = FastAPI(
        title="E-Commerce Support & Refund HITL Agent API",
        description=(
            "LangGraph-powered customer support triage and risk-based "
            "Human-in-the-Loop (HITL) refund approval service."
        ),
        version="0.2.0",
        lifespan=lifespan,
    )

    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if service is not None:
        fastapi_app.state.service = service

    static_dir = BASE_DIR / "app" / "static"
    fastapi_app.mount(
        "/static", StaticFiles(directory=str(static_dir)), name="static"
    )

    def _get_service(request: Request) -> SupportAgentService:
        return request.app.state.service

    @fastapi_app.get("/", include_in_schema=False)
    def root_redirect() -> RedirectResponse:
        """Redirect root URL to the Operational HITL Console."""
        return RedirectResponse(url="/demo")

    @fastapi_app.get("/demo", include_in_schema=False)
    def demo_console() -> FileResponse:
        """Serve the anti-slop Operational HITL Console."""
        return FileResponse(static_dir / "index.html")

    @fastapi_app.get("/health", response_model=HealthResponse, tags=["System"])
    def health_check(request: Request) -> HealthResponse:
        """Check service readiness and active LLM configuration."""
        return _get_service(request).health()

    @fastapi_app.post(
        "/api/v1/tickets",
        response_model=TicketDetailResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["Tickets"],
    )
    def create_ticket(
        payload: TicketCreateRequest, request: Request
    ) -> TicketDetailResponse:
        """Submit a customer message and execute the LangGraph triage/refund workflow."""
        return _get_service(request).create_ticket(payload)

    @fastapi_app.get(
        "/api/v1/tickets",
        response_model=TicketListResponse,
        tags=["Tickets"],
    )
    def list_tickets(
        request: Request,
        status_filter: str | None = Query(
            default=None,
            alias="status",
            description="Optional status filter, e.g. PENDING_APPROVAL or AUTO_REFUNDED.",
        ),
    ) -> TicketListResponse:
        """List all indexed tickets, optionally filtered by status."""
        return _get_service(request).list_tickets(status=status_filter)

    @fastapi_app.get(
        "/api/v1/tickets/pending",
        response_model=TicketListResponse,
        tags=["Tickets"],
    )
    def list_pending_tickets(request: Request) -> TicketListResponse:
        """List all tickets currently paused awaiting supervisor HITL decision."""
        return _get_service(request).list_pending_tickets()

    @fastapi_app.get(
        "/api/v1/tickets/{thread_id}",
        response_model=TicketDetailResponse,
        tags=["Tickets"],
    )
    def get_ticket_detail(thread_id: str, request: Request) -> TicketDetailResponse:
        """Inspect full LangGraph state, risk reasons, and interrupt payload for a thread."""
        try:
            return _get_service(request).get_ticket(thread_id)
        except TicketNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc

    @fastapi_app.post(
        "/api/v1/tickets/{thread_id}/decision",
        response_model=TicketDetailResponse,
        tags=["Tickets"],
    )
    def submit_ticket_decision(
        thread_id: str, payload: DecisionRequest, request: Request
    ) -> TicketDetailResponse:
        """Send supervisor HITL decision (`approve`, `reject`, or `adjust_amount`/`edit`) to resume the graph."""
        svc = _get_service(request)
        try:
            return svc.submit_decision(thread_id, payload)
        except TicketNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except TicketNotPendingError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc

    @fastapi_app.get("/api/v1/orders", tags=["Operations"])
    def list_orders(request: Request) -> list[dict[str, Any]]:
        """List deterministic mock orders from `data/mock_orders.json`."""
        return _get_service(request).list_orders()

    @fastapi_app.get("/api/v1/refunds", tags=["Operations"])
    def list_refunds(request: Request) -> list[dict[str, Any]]:
        """List all executed mock refunds recorded in the SQLite `refund_ledger`."""
        return _get_service(request).list_refunds()

    return fastapi_app


app = create_app()
