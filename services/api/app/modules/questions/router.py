"""Product questions API.

Reading is public (answered questions only). Asking needs an authenticated
customer; answering needs the seller of the store that owns the product.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import ApiError
from app.core.timeutil import utcnow
from app.modules.catalog.models import Product
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability
from app.modules.questions.models import ProductQuestion

public_router = APIRouter(prefix="/catalog/products/{product_id}/questions", tags=["questions"])
seller_router = APIRouter(prefix="/seller/questions", tags=["seller-questions"])
DB = Annotated[AsyncSession, Depends(get_db)]


class QuestionIn(BaseModel):
    body: str = Field(min_length=5, max_length=1000)

    @field_validator("body")
    @classmethod
    def _clean_body(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 5:
            raise ValueError("question is too short")
        return cleaned


class AnswerIn(BaseModel):
    body: str = Field(min_length=2, max_length=1000)

    @field_validator("body")
    @classmethod
    def _clean_body(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("answer is too short")
        return cleaned


class AnswerOut(BaseModel):
    body: str
    answered_at: datetime


class QuestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    body: str
    author: str
    answer: AnswerOut | None = None
    created_at: datetime


class SellerQuestionOut(QuestionOut):
    product_name_ar: str
    product_name_en: str


def _first_name(full_name: str) -> str:
    parts = [part for part in full_name.strip().split() if part]
    return parts[0] if parts else "Customer"


def _answer_of(question: ProductQuestion) -> AnswerOut | None:
    if question.answer_body is None:
        return None
    return AnswerOut(body=question.answer_body, answered_at=question.answered_at or utcnow())


def _to_out(question: ProductQuestion, author: str) -> QuestionOut:
    return QuestionOut(
        id=question.id,
        product_id=question.product_id,
        body=question.body,
        author=_first_name(author),
        answer=_answer_of(question),
        created_at=question.created_at,
    )


def _require_store_id(auth: AuthContext) -> uuid.UUID:
    if auth.store_id is None:
        raise ApiError(409, "store_required", "Create your store before managing questions")
    return auth.store_id


@public_router.get("", response_model=list[QuestionOut])
async def list_public_questions(product_id: uuid.UUID, session: DB) -> list[QuestionOut]:
    from app.modules.identity.models import User

    rows = await session.execute(
        select(ProductQuestion, User.full_name)
        .join(User, User.id == ProductQuestion.customer_id)
        .join(Product, Product.id == ProductQuestion.product_id)
        .where(
            ProductQuestion.product_id == product_id,
            ProductQuestion.answer_body.is_not(None),
            Product.status == "published",
        )
        .order_by(ProductQuestion.created_at.desc())
        .limit(100)
    )
    return [_to_out(question, full_name) for question, full_name in rows.all()]


@public_router.post("", status_code=201, response_model=QuestionOut)
async def ask_question(
    product_id: uuid.UUID,
    payload: QuestionIn,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.QUESTION_ASK))],
    session: DB,
) -> QuestionOut:
    product = await session.get(Product, product_id)
    if product is None or product.status != "published":
        raise ApiError(404, "not_found", "Product not found")

    pending = await session.execute(
        select(ProductQuestion.id).where(
            ProductQuestion.product_id == product_id,
            ProductQuestion.customer_id == auth.user.id,
            ProductQuestion.answer_body.is_(None),
        )
    )
    if pending.scalar_one_or_none() is not None:
        raise ApiError(409, "question_pending", "You already have a question waiting for an answer")

    question = ProductQuestion(
        product_id=product_id,
        store_id=product.store_id,
        customer_id=auth.user.id,
        body=payload.body,
    )
    session.add(question)
    await session.flush()
    return _to_out(question, auth.user.full_name)


@seller_router.get("", response_model=list[SellerQuestionOut])
async def list_store_questions(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.QUESTION_ANSWER))],
    session: DB,
    limit: int = 100,
) -> list[SellerQuestionOut]:
    from app.modules.identity.models import User

    store_id = _require_store_id(auth)
    rows = await session.execute(
        select(ProductQuestion, Product, User.full_name)
        .join(Product, Product.id == ProductQuestion.product_id)
        .join(User, User.id == ProductQuestion.customer_id)
        .where(ProductQuestion.store_id == store_id)
        .order_by(ProductQuestion.created_at.desc())
        .limit(min(max(limit, 1), 200))
    )
    return [
        SellerQuestionOut(
            id=question.id,
            product_id=question.product_id,
            product_name_ar=product.name_ar,
            product_name_en=product.name_en,
            body=question.body,
            author=_first_name(full_name),
            answer=_answer_of(question),
            created_at=question.created_at,
        )
        for question, product, full_name in rows.all()
    ]


@seller_router.post("/{question_id}/answer", response_model=SellerQuestionOut)
async def answer_question(
    question_id: uuid.UUID,
    payload: AnswerIn,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.QUESTION_ANSWER))],
    session: DB,
) -> SellerQuestionOut:
    from app.modules.identity.models import User

    store_id = _require_store_id(auth)
    question = await session.get(ProductQuestion, question_id)
    if question is None or question.store_id != store_id:
        # Another store's question is indistinguishable from a missing one.
        raise ApiError(404, "not_found", "Question not found")
    if question.answer_body is not None:
        raise ApiError(409, "already_answered", "This question already has an answer")

    question.answer_body = payload.body
    question.answered_by = auth.user.id
    question.answered_at = utcnow()
    await session.flush()

    product = await session.get(Product, question.product_id)
    asker = await session.get(User, question.customer_id)
    return SellerQuestionOut(
        id=question.id,
        product_id=question.product_id,
        product_name_ar=product.name_ar if product else "",
        product_name_en=product.name_en if product else "",
        body=question.body,
        author=_first_name(asker.full_name if asker else ""),
        answer=_answer_of(question),
        created_at=question.created_at,
    )
