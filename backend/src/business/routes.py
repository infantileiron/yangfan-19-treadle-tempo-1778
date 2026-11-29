from fastapi import APIRouter, HTTPException

from src.config.settings import Session
from src.services.runs import require

from .bench import make_worklist

router = APIRouter()


@router.get("/domain/bench-checks/{run_id}")
def bench_checks(run_id: str):
    """Return each press's rare-tail review queue and estimated interval limits."""
    with Session() as db:
        run = require(db, run_id)
        if run.status != "succeeded" or not run.result:
            raise HTTPException(409, "密度拟合完成后才能生成压机台架复核单。")
        return {"run_id": run_id, "presses": make_worklist(run.result), "fits": run.result["fits"]}
