"""版本化复核清单服务的集成测试（SQLite 内存库 + 假 Redis）。"""
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from migrations.bootstrap import migrate
from src.config import settings
from src.models.edition import Edition, EditionPointer
from src.services import editions as svc
from src.utils.csv_data import render_csv
from src.business.profile import PROFILE
from src.business.demo import demo_rows


class FakeRedis:
    def pipeline(self):
        class _Pipe:
            def lpush(self, *args):
                return self

            def ltrim(self, *args):
                return self

            def execute(self):
                return []

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False
        return _Pipe()


@pytest.fixture()
def db_session(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    migrate(engine)
    Session = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(settings, "engine", engine)
    monkeypatch.setattr(settings, "Session", Session)
    monkeypatch.setattr(svc, "Session", Session)
    monkeypatch.setattr(svc, "redis", FakeRedis())
    yield Session


def _csv(rows):
    keys = [field["key"] for field in PROFILE["columns"]]
    return render_csv(rows, keys)


def _drain_jobs(Session):
    processed = []
    while True:
        job = svc.claim_job()
        if job is None:
            break
        edition_id, lease, condition, parameter, rows = job
        from src.business.editions import compute_condition
        fragment, error = None, None
        try:
            fragment = compute_condition(rows, tuple(condition), parameter)
        except ValueError as exc:
            error = str(exc)
        svc.complete_job((edition_id, lease, condition, fragment, error))
        processed.append(tuple(condition))
    return processed


def test_full_edition_lifecycle_and_backfill(db_session):
    rows = demo_rows()
    payload = svc.ingest(_csv(rows), 0.05, "analyst@demo.local")
    assert payload["added"] == len(rows)
    assert payload["status"] == "draft"

    # 算齐前没有当前版本。
    with pytest.raises(Exception):
        svc.current_overview()

    processed = _drain_jobs(db_session)
    assert set(processed) == {("MQ-A", "120g"), ("MQ-B", "260g")}

    overview = svc.current_overview()
    assert overview["status"] == "published"
    first_id = overview["edition_id"]
    decisions = {row["sample_id"]: row["decision"] for row in overview["result"]["rows"]}
    assert decisions["MQ-A-P01"] == "复核回程过短"
    assert decisions["MQ-A-P03"].startswith("待校")
    assert overview["draft"] is None

    # 重复导入不产生新记录。
    again = svc.ingest(_csv(rows[:5]), 0.05, "analyst@demo.local")
    assert again["added"] == 0

    # 晚到 MQ-A C2 对照：只重算 MQ-A 工况，且算齐前仍读上一版。
    late = [
        {"sample_id": "MQ-A-C2-R02", "press": "MQ-A", "battery_cycle": "C2", "stock": None,
         "split": "对照", "interval_s": 4.05, "stopwatch_s": 4.18},
        {"sample_id": "MQ-A-C2-R03", "press": "MQ-A", "battery_cycle": "C2", "stock": None,
         "split": "对照", "interval_s": 2.95, "stopwatch_s": 3.05},
    ]
    backfill = svc.ingest(_csv(late), 0.05, "analyst@demo.local")
    assert backfill["affected_conditions"] == [["MQ-A", "120g"]]
    assert backfill["edition_id"] != first_id

    # 只领取不完成：当前版本指针仍指向上一版，并能看到草稿进度。
    job = svc.claim_job()
    assert tuple(job[2]) == ("MQ-A", "120g")
    stale = svc.current_overview()
    assert stale["edition_id"] == first_id
    assert stale["draft"]["remaining_conditions"] == 1

    from src.business.editions import compute_condition
    edition_id, lease, condition, parameter, all_rows = job
    fragment = compute_condition(all_rows, tuple(condition), parameter)
    svc.complete_job((edition_id, lease, condition, fragment, None))
    # 新草稿剩余的 MQ-B 工况沿用上一版片段，但仍需走完作业记账。
    while True:
        more = svc.claim_job()
        if more is None:
            break
        eid, lse, cond, prm, allr = more
        svc.complete_job((eid, lse, cond, compute_condition(allr, tuple(cond), prm), None))

    new = svc.current_overview()
    assert new["edition_id"] != first_id
    new_decisions = {row["sample_id"]: row["decision"] for row in new["result"]["rows"]}
    assert not new_decisions["MQ-A-P03"].startswith("待校")
    # MQ-B 未受影响，沿用上一版片段。
    old_b = next(row for row in stale["result"]["rows"] if row["press"] == "MQ-B")
    new_b = next(row for row in new["result"]["rows"] if row["press"] == "MQ-B")
    assert old_b == new_b

    editions = svc.list_editions()
    assert len(editions) == 2
    assert all(item["status"] == "published" for item in editions)


def test_concurrent_backfills_all_take_effect(db_session):
    """连续补录逐版取代未完成草稿，记录不丢失，最终草稿包含全部补录。"""
    rows = demo_rows()
    svc.ingest(_csv(rows), 0.05, "analyst@demo.local")
    _drain_jobs(db_session)

    late_a = [{"sample_id": "MQ-A-C2-R02", "press": "MQ-A", "battery_cycle": "C2", "stock": None,
               "split": "对照", "interval_s": 4.05, "stopwatch_s": 4.18}]
    late_b = [{"sample_id": "MQ-A-C2-R03", "press": "MQ-A", "battery_cycle": "C2", "stock": None,
               "split": "对照", "interval_s": 2.95, "stopwatch_s": 3.05}]
    first = svc.ingest(_csv(late_a), 0.05, "analyst@demo.local")
    second = svc.ingest(_csv(late_b), 0.05, "analyst@demo.local")
    # 第二次补录取代未发布的前序草稿，生成更新的草稿版本。
    assert first["edition_id"] != second["edition_id"]
    _drain_jobs(db_session)

    with db_session() as db:
        edition = db.get(Edition, second["edition_id"])
        ids = {row["sample_id"] for row in edition.rows}
        assert {"MQ-A-C2-R02", "MQ-A-C2-R03"} <= ids
        pointer = db.get(EditionPointer, "current")
        assert pointer.edition_id == edition.id
        assert edition.status == "published"
        # 被取代的草稿不再参与作业认领。
        superseded = db.get(Edition, first["edition_id"])
        assert superseded.status == "superseded"


def test_validation_rejects_bad_rows(db_session):
    from fastapi import HTTPException
    rows = demo_rows()
    rows[0]["stopwatch_s"] = None  # 对照行缺秒表读数
    with pytest.raises(HTTPException) as exc:
        svc.ingest(_csv(rows), 0.05, "analyst@demo.local")
    assert exc.value.status_code == 422


def test_lease_exclusivity_and_stale_reclaim(db_session):
    svc.ingest(_csv(demo_rows()), 0.05, "analyst@demo.local")
    first = svc.claim_job()
    # 同一工况在租约有效期内不会被重复认领，worker 会领到另一个工况。
    second = svc.claim_job()
    assert second is not None
    assert tuple(first[2]) != tuple(second[2])
    assert svc.claim_job() is None

    # 模拟第一个租约超时：它可被重新认领，另一个在途租约不受影响。
    with db_session() as db:
        edition = db.get(Edition, first[0])
        key = svc._fragment_key(tuple(first[2]))
        from datetime import timedelta
        from src.models.base import utcnow
        edition.leased_at = {
            **edition.leased_at,
            key: (utcnow() - timedelta(seconds=svc.LEASE_TIMEOUT_SECONDS + 10)).isoformat(),
        }
        db.commit()
    reclaimed = svc.claim_job()
    assert tuple(reclaimed[2]) == tuple(first[2])


def test_failed_condition_keeps_previous_edition_published(db_session, monkeypatch):
    import src.business.editions as domain_mod
    svc.ingest(_csv(demo_rows()), 0.05, "analyst@demo.local")
    _drain_jobs(db_session)
    first_id = svc.current_overview()["edition_id"]

    # 晚到对照触发新版本草稿；强制 MQ-A 工况计算连续失败，验证旧版继续服务。
    late = [{"sample_id": "MQ-A-C2-R02", "press": "MQ-A", "battery_cycle": "C2", "stock": None,
             "split": "对照", "interval_s": 4.05, "stopwatch_s": 4.18}]
    svc.ingest(_csv(late), 0.05, "analyst@demo.local")

    real_compute = domain_mod.compute_condition

    def flaky(rows, condition, parameter):
        if tuple(condition) == ("MQ-A", "120g"):
            raise ValueError("模拟该周期对照无法稳定拟合。")
        return real_compute(rows, condition, parameter)

    monkeypatch.setattr(domain_mod, "compute_condition", flaky)
    for _ in range(svc.MAX_JOB_ATTEMPTS + 2):
        job = svc.claim_job()
        if job is None:
            break
        eid, lse, cond, prm, allr = job
        try:
            fragment = domain_mod.compute_condition(allr, tuple(cond), prm)
            svc.complete_job((eid, lse, cond, fragment, None))
        except ValueError as exc:
            svc.complete_job((eid, lse, cond, None, str(exc)))
    monkeypatch.setattr(domain_mod, "compute_condition", real_compute)

    # 草稿失败，但当前版本指针仍指向上一版已发布清单。
    overview = svc.current_overview()
    assert overview["edition_id"] == first_id
    assert overview["draft"]["failed_conditions"] >= 1
    editions = {item["edition_id"]: item["status"] for item in svc.list_editions()}
    assert editions[first_id] == "published"
    assert "failed" in editions.values()
