"""Win/loss router — log closed deals and compare their reasons with review pain points."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from backend.auth_deps import current_user
from backend.deps import known_competitor
from modules.battlecard_generator import load_cached_battlecard
from modules.battlecard_usage import log_use
from modules.winloss import (
    CATEGORIES,
    DealError,
    add_buyer_reason,
    delete_deal,
    list_deals,
    record_deal,
    winloss_insights,
)

router = APIRouter(tags=["winloss"])


class DealIn(BaseModel):
    competitor: str
    outcome: Literal["won", "lost"]
    reason_category: str
    reason_text: str = Field("", max_length=2000)
    deal_name: str = Field("", max_length=200)
    amount: float | None = Field(None, ge=0)
    closed_on: str | None = Field(None, max_length=10)
    reason_source: Literal["rep", "buyer"] = "rep"
    used_battlecard: bool = False


class BuyerReasonIn(BaseModel):
    reason_category: str
    reason_text: str = Field("", max_length=2000)


@router.get("/winloss")
def get_winloss(competitor: str):
    name = known_competitor(competitor)
    return {**winloss_insights(name), "recent": list_deals(name, limit=50), "category_labels": CATEGORIES}


@router.post("/winloss/deals")
def add_deal(body: DealIn, request: Request):
    user = current_user(request) or {}
    name = known_competitor(body.competitor)
    try:
        deal = record_deal(
            name, body.outcome, body.reason_category,
            reason_text=body.reason_text, deal_name=body.deal_name, amount=body.amount,
            closed_on=body.closed_on, created_by=user.get("email"),
            reason_source=body.reason_source,
        )
    except DealError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if body.used_battlecard:
        card = load_cached_battlecard(name)
        log_use(name, card and card.get("generated_at"), user.get("email"), "deal", deal["id"])
    return deal


@router.post("/winloss/deals/{deal_id}/buyer-reason")
def set_buyer_reason(deal_id: int, body: BuyerReasonIn):
    """Add what the buyer said. The rep's reason is kept next to it."""
    try:
        return add_buyer_reason(deal_id, body.reason_category, body.reason_text)
    except DealError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="No such deal") from exc


@router.delete("/winloss/deals/{deal_id}")
def remove_deal(deal_id: int):
    try:
        delete_deal(deal_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="No such deal") from exc
    return {"ok": True}
