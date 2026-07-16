from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.pagination import PageParams, PaginatedResponse, build_paginated_response, pagination_params
from app.models.user import User, UserRole
from app.schemas.recommendation import RecommendationRead
from app.services.recommendation_service import get_recommendations


router = APIRouter(tags=["recommendations"])


@router.get("/recommendations/{member_id}", response_model=PaginatedResponse[RecommendationRead])
def recommendations_route(
    member_id: int,
    params: PageParams = Depends(pagination_params),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role == UserRole.MEMBER and current_user.id != member_id:
        raise HTTPException(status_code=403, detail="Members can only request their own recommendations")
    items = get_recommendations(db, member_id)
    start = (params.page - 1) * params.page_size
    end = start + params.page_size
    return build_paginated_response(items=items[start:end], total=len(items), params=params)
