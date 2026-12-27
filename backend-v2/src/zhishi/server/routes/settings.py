import json
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from zhishi.adapters.web_services import KEY_REF_SETTING
from zhishi.agent import ocr
from zhishi.domain import onboarding, settingsvc
from zhishi.domain.library.service import LAST_REMOVED
from zhishi.domain.models import AppSetting
from zhishi.server.deps import get_db

router = APIRouter(prefix="/api/settings", tags=["settings"])
_SERVICE_SETTINGS = {ocr.CONFIG_KEY, KEY_REF_SETTING, LAST_REMOVED, 'library.recovered_scan_pages.v1'}


@router.get('/onboarding', response_model=onboarding.OnboardingState)
def get_onboarding(db: Session = Depends(get_db)):
    return onboarding.read(db)


@router.post('/onboarding', response_model=onboarding.OnboardingState)
def finish_onboarding(body: onboarding.OnboardingFinish, db: Session = Depends(get_db)):
    return onboarding.finish(db, body.outcome)


@router.get("", response_model=dict[str, str])
def get_settings(db: Session = Depends(get_db)):
    merged = dict(settingsvc.DEFAULTS)
    for row in db.scalars(select(AppSetting).where(AppSetting.key.not_in(_SERVICE_SETTINGS))):
        merged[row.key] = row.value
    return merged


@router.put("", response_model=dict[str, str])
def put_settings(body: dict, db: Session = Depends(get_db)):
    items = body.get("settings") or {}
    if _SERVICE_SETTINGS.intersection(items):
        raise HTTPException(400, '请在对应服务的设置页修改连接和密钥。')
    for key, value in items.items():
        settingsvc.set_setting(db, str(key), str(value))
    return get_settings(db)


# ---- 扫描件 OCR 模型配置（openai_compat 视觉/OCR 端点，如硅基流动 DeepSeek-OCR） ----

class OcrConfigOut(BaseModel):
    base_url: str = ''
    model: str = ''
    has_api_key: bool = False


class OcrConfigIn(BaseModel):
    base_url: str = ''
    model: str = ''
    pdf_mode: str = 'auto'          # 预留；当前仅 auto（只 OCR 扫描页）
    api_key: str | None = None      # None=保留现有；空串=清除


@router.get('/ocr', response_model=OcrConfigOut)
def get_ocr(db: Session = Depends(get_db)):
    from zhishi.infra import secrets
    raw = ocr.read_ocr_settings(db)
    return OcrConfigOut(base_url=raw.get('base_url', ''), model=raw.get('model', ''),
                        has_api_key=bool(raw['key_ref'] and secrets.load_api_key(raw['key_ref'])))


@router.put('/ocr', response_model=OcrConfigOut)
def put_ocr(body: OcrConfigIn, db: Session = Depends(get_db)):
    from zhishi.infra import secrets
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    raw = ocr.read_ocr_settings(db)
    old_ref = raw['key_ref']
    url = body.base_url.strip()
    model = body.model.strip()
    key = body.api_key.strip() if body.api_key is not None else None
    changed = url.rstrip('/') != raw.get('base_url', '').strip().rstrip('/')
    keeping_key = bool(key is None and old_ref and secrets.load_api_key(old_ref))
    if changed and keeping_key:
        raise HTTPException(400, 'OCR 服务地址已更改，请填写新服务的 API 密钥，或先移除原密钥。')
    if (key or keeping_key) and (not url or not model):
        raise HTTPException(400, '请填写 OCR 服务地址和模型名称。')
    new_ref = old_ref if key is None and not changed else (f'ocr:{uuid4().hex}' if key else '')
    raw.update(base_url=url, model=model, pdf_mode='auto', key_ref=new_ref)
    try:
        if key:
            secrets.store_api_key(new_ref, key)
        settingsvc.set_setting(db, ocr.CONFIG_KEY, json.dumps(raw, ensure_ascii=False))
    except Exception:
        db.rollback()
        if key:
            secrets.delete_api_key(new_ref)
        raise HTTPException(500, 'OCR 设置保存失败，请检查系统凭据库后重试。') from None
    if key is not None and old_ref and old_ref != new_ref:
        secrets.delete_api_key(old_ref)
    return get_ocr(db)
