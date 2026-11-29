"""版本化复核清单的后台作业领取与回写薄封装。"""
from src.services import editions


def claim():
    return editions.claim_job()


def complete(payload):
    editions.complete_job(payload)
