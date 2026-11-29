"""复核清单版本服务。

并发补录在数据库事务内串行化：每次导入去重后并入累计记录，确定受影响
工况，复用进行中的草稿或新建草稿。草稿的每个工况一个后台作业，全部
成功才发布并原子切换当前版本指针；算齐前接口继续返回上一版清单。
"""
import logging

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select

from src.business import editions as domain
from src.business.calibration import CALIBRATION_SPLIT
from src.business.profile import PROFILE
from src.config.settings import Session, redis
from src.models.base import new_id, utcnow
from src.models.edition import Edition, EditionPointer
from src.services.audit import record
from src.utils.csv_data import digest, parse_csv

WAKE_KEY = "edition:wake"
DRAFT = "draft"
PUBLISHED = "published"
FAILED = "failed"
SUPERSEDED = "superseded"
MAX_JOB_ATTEMPTS = 3
LEASE_TIMEOUT_SECONDS = 600
log = logging.getLogger(__name__)


def validate_rows(rows):
    """CSV 列级校验之外的跨字段业务校验。"""
    seen = set()
    for row in rows:
        if row["sample_id"] in seen:
            raise HTTPException(422, f"样本编号重复：{row['sample_id']}")
        seen.add(row["sample_id"])
        if not row.get("battery_cycle"):
            raise HTTPException(422, f"记录 {row['sample_id']} 必须填写电池周期号。")
        if row["split"] == CALIBRATION_SPLIT:
            if row.get("stock"):
                raise HTTPException(422, f"对照记录 {row['sample_id']} 不归属纸厚工况，stock 须留空。")
            if row.get("stopwatch_s") is None:
                raise HTTPException(422, f"对照记录 {row['sample_id']} 必须填写同段秒表读数。")
        else:
            if not row.get("stock"):
                raise HTTPException(422, f"记录 {row['sample_id']} 必须填写纸厚档。")
            if row.get("stopwatch_s") is not None:
                raise HTTPException(422, f"仅对照记录可填写秒表读数：{row['sample_id']}")


def ingest(contents, parameter, actor):
    try:
        rows = parse_csv(contents, PROFILE["columns"])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    validate_rows(rows)
    with Session.begin() as db:
        pointer = db.get(EditionPointer, "current")
        current = db.get(Edition, pointer.edition_id) if pointer else None
        # 草稿行锁串行化并发补录：后到的事务等待，保证补录逐条全部生效。
        active_draft = db.scalar(select(Edition).where(Edition.status == DRAFT).with_for_update())

        base_rows = list(active_draft.rows) if active_draft else (list(current.rows) if current else [])
        known = {row["sample_id"] for row in base_rows}
        incoming = [row for row in rows if row["sample_id"] not in known]
        duplicates = sorted(known.intersection({row["sample_id"] for row in rows}))
        if not incoming:
            return {
                "edition_id": (active_draft.id if active_draft else current.id if current else None),
                "added": 0, "duplicates": duplicates,
                "status": active_draft.status if active_draft else (current.status if current else None),
                "checksum": digest(base_rows),
            }

        merged = base_rows + incoming
        affected_cycles = sorted({row["battery_cycle"] for row in incoming})
        affected_pairs = sorted({(row["press"], row["battery_cycle"]) for row in incoming})
        # 周期只取本次新到记录，并按（压机, 周期）限定，避免同名周期波及其他压机。
        affected = domain.conditions_for_cycles(merged, affected_cycles, affected_pairs)
        affected_payload = [list(item) for item in affected]

        if active_draft is not None and current is None:
            # 首版仍在草稿：直接在首版上并入，避免产生没有发布内容的空版本。
            draft = active_draft
            draft.rows = merged
            draft.parameter = parameter
            draft.affected_conditions = draft.affected_conditions + affected_payload
            queued = _sets(draft.job_conditions)
            for condition in affected:
                queued.add(condition)
            draft.job_conditions = [list(item) for item in sorted(queued)]
            draft.updated_at = utcnow()
            action = "edition_drafted"
        else:
            # 已发布版本保持不可变；补录生成新草稿版本，未完成的旧草稿被取代。
            if active_draft is not None:
                active_draft.status = SUPERSEDED
                active_draft.error = "被更新的补录草稿取代。"
                active_draft.leased_conditions = []
                active_draft.leased_at = {}
                active_draft.updated_at = utcnow()
                record(db, actor, "edition_superseded", active_draft.id)
            base_conditions = domain.all_conditions(merged)
            draft = Edition(
                parameter=parameter, rows=merged,
                affected_conditions=affected_payload,
                job_conditions=[list(item) for item in base_conditions],
                done_conditions=[], failed_conditions=[], leased_conditions=[],
                leased_at={}, fragments={}, attempts={}, result=None, created_by=actor,
            )
            db.add(draft)
            db.flush()
            action = "edition_drafted" if current is None else "edition_backfilled"
        record(db, actor, action, draft.id)
        edition_id = draft.id
        payload = {
            "edition_id": edition_id, "added": len(incoming), "duplicates": duplicates,
            "status": DRAFT, "checksum": digest(merged),
            "affected_conditions": affected_payload,
        }
    _wake()
    return payload


def claim_job():
    """领取一个待算工况作业。返回作业元组，无作业时返回 None。"""
    with Session.begin() as db:
        draft = db.scalar(
            select(Edition).where(Edition.status == DRAFT).order_by(Edition.created_at, Edition.id)
            .with_for_update(skip_locked=True)
        )
        if draft is None:
            return None
        done, failed = _sets(draft.done_conditions), _sets(draft.failed_conditions)
        leased = _sets(draft.leased_conditions)
        leased_at = dict(draft.leased_at)
        now = utcnow()
        # 回收超时租约：worker 崩溃后工况需要重新认领。
        for condition in list(leased):
            stamped = leased_at.get(_fragment_key(condition))
            if stamped is None or (now - _parse_stamp(stamped)).total_seconds() > LEASE_TIMEOUT_SECONDS:
                leased.discard(condition)
                leased_at.pop(_fragment_key(condition), None)
        pending = [
            item for item in map(tuple, draft.job_conditions)
            if item not in done and item not in failed and item not in leased
        ]
        if not pending:
            draft.leased_conditions = [list(item) for item in sorted(leased)]
            draft.leased_at = leased_at
            draft.updated_at = utcnow()
            return None
        condition = pending[0]
        lease = new_id()
        leased.add(condition)
        leased_at[_fragment_key(condition)] = now.isoformat()
        draft.leased_conditions = [list(item) for item in sorted(leased)]
        draft.leased_at = leased_at
        draft.lease = lease
        return draft.id, lease, list(condition), draft.parameter, list(draft.rows)


def complete_job(job):
    edition_id, lease, condition, fragment, error = job
    condition_key = tuple(condition)
    with Session.begin() as db:
        edition = db.get(Edition, edition_id)
        if edition is None or edition.lease != lease or edition.status != DRAFT:
            return
        attempts = dict(edition.attempts)
        attempts_key = _fragment_key(condition_key)
        attempts[attempts_key] = attempts.get(attempts_key, 0) + 1
        edition.attempts = attempts
        leased = _sets(edition.leased_conditions)
        leased.discard(condition_key)
        edition.leased_conditions = [list(item) for item in sorted(leased)]
        leased_at = dict(edition.leased_at)
        leased_at.pop(attempts_key, None)
        edition.leased_at = leased_at

        if error:
            if attempts[attempts_key] < MAX_JOB_ATTEMPTS:
                edition.updated_at = utcnow()
                record(db, "worker", "edition_job_retry", edition_id)
                return
            failed = _sets(edition.failed_conditions)
            failed.add(condition_key)
            edition.failed_conditions = [list(item) for item in sorted(failed)]
        else:
            fragments = dict(edition.fragments)
            fragments[attempts_key] = fragment
            edition.fragments = fragments
            done = _sets(edition.done_conditions)
            done.add(condition_key)
            edition.done_conditions = [list(item) for item in sorted(done)]
        _finalize_if_ready(db, edition)


def _finalize_if_ready(db, edition):
    done, failed = _sets(edition.done_conditions), _sets(edition.failed_conditions)
    leased = _sets(edition.leased_conditions)
    outstanding = _sets(edition.job_conditions) - done - failed - leased
    if outstanding:
        return
    if failed:
        edition.status = FAILED
        edition.error = "受影响工况未能算齐，保留上一版清单：" + "、".join(
            f"{press} {stock}" for press, stock in sorted(failed)
        )
        record(db, "worker", "edition_failed", edition.id)
        return

    previous = _previous_result(db)
    result = domain.assemble(
        edition.rows, edition.parameter, list(edition.fragments.values()), previous=previous
    )
    edition.result = result
    edition.status = PUBLISHED
    edition.published_at = utcnow()
    edition.failed_conditions = []
    pointer = db.get(EditionPointer, "current")
    if pointer is None:
        db.add(EditionPointer(id="current", edition_id=edition.id))
    else:
        pointer.edition_id = edition.id
        pointer.updated_at = utcnow()
    record(db, "worker", "edition_published", edition.id)


def _previous_result(db):
    pointer = db.get(EditionPointer, "current")
    if pointer is None:
        return None
    previous = db.get(Edition, pointer.edition_id)
    return previous.result if previous and previous.status == PUBLISHED else None


def current_overview():
    with Session() as db:
        pointer = db.get(EditionPointer, "current")
        if pointer is None:
            raise HTTPException(404, "尚无已发布的复核清单版本，请先导入记录。")
        edition = db.get(Edition, pointer.edition_id)
        # 未发布的草稿（含算齐失败的版本）都需要对现场可见，成功发布前指针不动。
        draft = db.scalar(
            select(Edition).where(Edition.status.in_((DRAFT, FAILED)))
            .order_by(Edition.created_at.desc(), Edition.id.desc())
        )
        return {
            "edition_id": edition.id, "status": edition.status,
            "published_at": edition.published_at.isoformat() if edition.published_at else None,
            "parameter": edition.parameter, "result": edition.result,
            "calibrations": domain.calibration_summary(edition.rows),
            "draft": _draft_view(draft) if draft and draft.id != edition.id else None,
        }


def current_worklist():
    overview = current_overview()
    from src.business.bench import make_worklist

    overview["worklist"] = make_worklist(overview["result"])
    return overview


def list_editions():
    with Session() as db:
        items = db.scalars(select(Edition).order_by(Edition.created_at.desc(), Edition.id.desc())).all()
        return [_edition_view(item) for item in items]


def _sets(payload):
    return {tuple(item) for item in payload}


def _parse_stamp(value):
    from datetime import datetime
    return datetime.fromisoformat(value)


def _fragment_key(condition):
    press, stock = condition
    return f"{press}|{stock}"


def _draft_view(draft):
    done, failed = _sets(draft.done_conditions), _sets(draft.failed_conditions)
    leased = _sets(draft.leased_conditions)
    total = _sets(draft.job_conditions)
    return {
        "edition_id": draft.id, "status": draft.status,
        "total_conditions": len(total), "done_conditions": len(done),
        "failed_conditions": len(failed), "leased_conditions": len(leased),
        "remaining_conditions": len(total - done - failed - leased),
        "affected_conditions": draft.affected_conditions,
        "error": draft.error,
    }


def _edition_view(edition):
    return {
        "edition_id": edition.id, "status": edition.status, "parameter": edition.parameter,
        "row_count": len(edition.rows), "affected_conditions": edition.affected_conditions,
        "job_conditions": edition.job_conditions, "done_conditions": edition.done_conditions,
        "failed_conditions": edition.failed_conditions, "error": edition.error,
        "created_by": edition.created_by,
        "created_at": edition.created_at.isoformat() if edition.created_at else None,
        "published_at": edition.published_at.isoformat() if edition.published_at else None,
    }


def _wake():
    try:
        with redis.pipeline() as commands:
            commands.lpush(WAKE_KEY, "1")
            commands.ltrim(WAKE_KEY, 0, 99)
            commands.execute()
    except RedisError:
        log.warning("Redis wake signal failed for edition work. Worker will poll.")
