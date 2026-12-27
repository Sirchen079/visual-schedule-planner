"""AI 报告端点：日报/周报生成（失败 422）、报告列表/详情/删除、晨报（同日幂等 + 规则降级）。"""
from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from zhishi.domain import reports, review
from zhishi.domain.models import AIReport
from zhishi.infra.local_clock import local_now
from zhishi.server.deps import get_db
from zhishi.server.routes.ai import _enabled_config

DbSession = Annotated[Session, Depends(get_db)]

router = APIRouter(prefix="/ai", tags=["ai"])


class ReportBody(BaseModel):
    target_date: date | None = None   # 缺省 = 今天
    local: bool = False


class ReportSearch(BaseModel):
    q: str = ""
    report_type: str | None = None
    before_id: int | None = None
    day: date | None = None
    limit: int = 50


class ReportEntry(BaseModel):
    """报告目录。正文只在打开单份报告时读取。"""
    id: int
    report_type: str
    period_start: str                       # YYYY-MM-DD
    period_end: str                         # YYYY-MM-DD
    title: str
    model_name: str                         # "rule" = 规则降级文案
    created_at: str                         # ISO datetime


class ReportOut(ReportEntry):
    content: str


def _entry(r: AIReport) -> dict:
    return {"id": r.id, "report_type": r.report_type,
            "period_start": r.period_start.isoformat(),
            "period_end": r.period_end.isoformat(),
            "title": r.title, "model_name": r.model_name,
            "created_at": r.created_at.isoformat()}


def _out(r: AIReport) -> dict:
    return {**_entry(r), "content": r.content}


@router.get("/review", response_model=review.Review)
def local_review(report_type: review.ReviewKind, target_date: date,
                 db: DbSession):
    return review.overview(db, report_type, target_date)


@router.post("/reports/search", response_model=list[ReportEntry])
def search_reports(body: ReportSearch, response: Response, db: DbSession):
    response.headers["Cache-Control"] = "no-store"
    stmt = _query(body).options(defer(AIReport.content, raiseload=True))
    return [_entry(row) for row in db.scalars(stmt)]


@router.post("/reports/{report_type}", response_model=ReportOut)
def create_report(report_type: str, db: DbSession, body: ReportBody | None = None):
    cfg = None if body and body.local else _enabled_config(db)
    target = body.target_date if (body and body.target_date) else local_now().date()
    try:
        row = reports.generate(db, cfg, report_type, target)
    except ValueError as exc:          # report_type 非法 / 缺 API key
        raise HTTPException(422, str(exc)) from exc
    except ModelHTTPError as exc:
        reason = {
            400: "模型服务拒绝了请求，请检查接口格式、模型名和参数",
            401: "模型服务未通过身份验证，请检查 API 密钥",
            403: "当前账号无权使用这项服务，请检查模型权限",
            404: "找不到接口或模型，请检查服务地址和模型名",
            429: "模型服务限流或额度不足，请稍后重试或检查额度",
        }.get(exc.status_code, "模型服务暂时无法生成报告，请稍后重试或更换模型")
        raise HTTPException(422, f"{reason}（HTTP {exc.status_code}）。") from exc
    except ModelAPIError as exc:
        raise HTTPException(422, "模型服务请求失败，请检查网络和服务地址。") from exc
    except Exception as exc:           # 网络/网关/模型失败 → 统一 422
        raise HTTPException(422, f"报告生成失败：{exc}") from exc
    return _out(row)


@router.get("/reports", response_model=list[ReportOut])
def list_reports(db: DbSession, report_type: str | None = None, limit: int = 50,
                 before_id: int | None = None, day: date | None = None):
    filters = ReportSearch(report_type=report_type, limit=limit, before_id=before_id, day=day)
    return [_out(row) for row in db.scalars(_query(filters))]


def _query(filters: ReportSearch):
    stmt = select(AIReport).order_by(AIReport.id.desc()).limit(max(1, min(filters.limit, 200)))
    if filters.report_type:
        stmt = stmt.where(AIReport.report_type == filters.report_type)
    if filters.before_id is not None:
        stmt = stmt.where(AIReport.id < filters.before_id)
    if filters.day is not None:
        stmt = stmt.where(AIReport.period_start <= filters.day, AIReport.period_end >= filters.day)
    if term := filters.q.strip().lower():
        stmt = stmt.where(review.matches(term))
    return stmt


@router.get("/briefing/today", response_model=ReportOut)
def today_briefing(db: DbSession):
    """幂等取当日晨报；无配置或 AI 失败自动降级规则文案，恒 200。"""
    return _out(reports.get_or_create_briefing(db, reports.enabled_config(db), local_now().date()))


@router.get("/reports/{report_id}", response_model=ReportOut)
def report_detail(report_id: int, db: DbSession):
    row = db.get(AIReport, report_id)
    if row is None:
        raise HTTPException(404, "报告不存在")
    return _out(row)


@router.delete("/reports/{report_id}", status_code=204)
def delete_report(report_id: int, db: DbSession):
    row = db.get(AIReport, report_id)
    if row is None:
        raise HTTPException(404, "报告不存在")
    db.delete(row)
    db.commit()
