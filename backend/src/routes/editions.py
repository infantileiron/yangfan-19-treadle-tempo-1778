"""版本化复核清单接口。

补录（含晚到对照）由分析员提交，后台逐工况重算；复核员与查看者读取当前
发布版本。草稿未算齐时，当前版本接口继续返回上一版清单并附带草稿进度。
"""
from fastapi import APIRouter, Depends

from src.business.profile import PROFILE
from src.routes.dependencies import analyst, current_account
from src.schemas.requests import EditionIngest
from src.services import editions

router = APIRouter(dependencies=[Depends(current_account)])

DEFAULT_PARAMETER = PROFILE["parameter"]["default"]


@router.post("/editions/ingest", status_code=202)
def ingest_edition(body: EditionIngest, account=Depends(analyst)):
    parameter = body.parameter if body.parameter is not None else DEFAULT_PARAMETER
    control = PROFILE["parameter"]
    if not control["min"] <= parameter <= control["max"]:
        from fastapi import HTTPException
        raise HTTPException(422, f"「{control['label']}」超出允许范围。")
    return editions.ingest(body.csv, parameter, account.email)


@router.get("/editions/current")
def current_edition():
    return editions.current_overview()


@router.get("/editions/current/worklist")
def current_worklist():
    return editions.current_worklist()


@router.get("/editions")
def list_editions():
    return editions.list_editions()
