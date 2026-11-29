import logging
import time
from pathlib import Path

from redis.exceptions import RedisError

from src.business.editions import compute_condition
from src.config.settings import redis
from src.services import edition_jobs
from src.services.editions import WAKE_KEY as EDITION_WAKE
from src.services.executor import claim, execute
from src.services.runs import WAKE_KEY

HEARTBEAT = Path("/tmp/worker-heartbeat")


def run_edition_job():
    job = edition_jobs.claim()
    if job is None:
        return False
    edition_id, lease, condition, parameter, rows = job
    fragment, error = None, None
    try:
        fragment = compute_condition(rows, tuple(condition), parameter)
    except ValueError as exc:
        error = str(exc)
    except Exception:
        logging.exception("Edition job %s failed", edition_id)
        error = "工况计算失败，请核对该周期对照与基准记录。"
    edition_jobs.complete((edition_id, lease, condition, fragment, error))
    return True


def work():
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            job = claim()
            if job:
                execute(job)
                continue
            if run_edition_job():
                continue
            HEARTBEAT.touch()
            try:
                redis.brpop([WAKE_KEY, EDITION_WAKE], timeout=1)
            except RedisError:
                time.sleep(1)
        except Exception:
            logging.exception("Worker loop error")
            time.sleep(2)


if __name__ == "__main__":
    work()
