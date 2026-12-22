"""Reviews router — the individual reviews behind pain points and sentiment months."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from backend.deps import known_competitor
from modules.ask import search
from modules.review_evidence import get_reviews

router = APIRouter(tags=["reviews"])


@router.get("/reviews")
def list_reviews(
    competitor: str = Query("Salesforce", description="Competitor name"),
    topic: str | None = Query(None, max_length=200, description="Exact topic_label"),
    month: str | None = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM"),
    sort: Literal["negative", "positive", "recent"] = "negative",
    limit: int = Query(10, ge=1, le=50),
    complaints: bool = Query(False, description="Only negative reviews, as Pain Points counts them"),
):
    try:
        result = get_reviews(known_competitor(competitor), topic, month, sort, limit, complaints)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"competitor": competitor, "topic": topic, "month": month, **result}


@router.get("/reviews/search")
def search_reviews(
    q: str = Query(min_length=2, max_length=300, description="What to look for"),
    competitor: str | None = Query(None),
    limit: int = Query(8, ge=1, le=20),
):
    """Reviews that best match a query. Writes nothing: it uses the index as the pipeline left it."""
    name = known_competitor(competitor) if competitor else None
    found, method = search(q, name, limit, build_index=False)
    return {"method": method, "reviews": found}
