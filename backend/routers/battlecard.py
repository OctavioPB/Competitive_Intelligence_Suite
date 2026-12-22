"""Battlecard router — AI-generated sales battlecards."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.auth_deps import current_user
from backend.deps import known_competitor
from modules.battlecard_generator import generate_battlecard, load_cached_battlecard
from modules.battlecard_usage import log_use, usage_summary
from outputs.pdf_export import export_filename, generate_pdf_bytes

router = APIRouter(tags=["battlecard"])


class BattlecardRequest(BaseModel):
    competitor: str


@router.get("/battlecard")
def get_cached_battlecard(competitor: str = "Salesforce"):
    """Return the cached battlecard, or null if none exists."""
    return load_cached_battlecard(known_competitor(competitor))


@router.get("/battlecard/export")
def export_battlecard(request: Request, competitor: str = "Salesforce"):
    """Download the cached battlecard as PDF.

    Without weasyprint on the server the response is print-ready HTML
    (Content-Type text/html); the UI opens it and triggers the browser's
    print dialog so the user can still save a PDF.
    """
    card = load_cached_battlecard(known_competitor(competitor))
    if card is None:
        raise HTTPException(
            status_code=404,
            detail=f"No battlecard for {competitor} yet — generate one first.",
        )

    content, mime_type = generate_pdf_bytes(card)
    log_use(competitor, card.get("generated_at"), (current_user(request) or {}).get("email"), "export")
    filename = export_filename(competitor, mime_type)
    return Response(
        content=content,
        media_type=mime_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/battlecard")
def create_battlecard(body: BattlecardRequest):
    """Generate a fresh battlecard via the Claude API."""
    return generate_battlecard(known_competitor(body.competitor))


class UsageRequest(BaseModel):
    competitor: str
    card_version: str = Field("", max_length=40)


@router.get("/battlecard/usage")
def get_usage():
    """Whether opening a card is recorded, and totals per card version."""
    return usage_summary()


@router.post("/battlecard/usage")
def record_view(body: UsageRequest, request: Request):
    """The page showed this card to the user. Stored only if usage logging is on."""
    user = current_user(request) or {}
    return {"recorded": log_use(known_competitor(body.competitor), body.card_version or None, user.get("email"), "view")}
