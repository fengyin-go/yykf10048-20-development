"""告警接续流程专属路由。

通用资源路由负责三个新模块的列表/登记/动作；这里承载跨模块的接续流程：
定位孤立任务、发起接续查询、幂等发通知、同步恢复、补送回执、核对可派人任务。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.schemas import ActionResult
from app.services.handoff import HandoffService
from app.services.heartbeat import HeartbeatService

router = APIRouter(prefix="/api", tags=["告警接续"])

handoff_service = HandoffService()
heartbeat_service = HeartbeatService()


class HandoffQueryPayload(BaseModel):
    worker: str = Field(..., description="执行器编号")
    task: str = Field(..., description="孤立任务")
    start: str = Field(..., description="查询区间起 yyyy-MM-dd HH:mm")
    end: str = Field(..., description="查询区间止 yyyy-MM-dd HH:mm")
    owner: str | None = None


class NotifyPayload(BaseModel):
    receiver: str = Field(..., description="接手人")


class RecoveryPayload(BaseModel):
    task: str
    recovery_time: str


class ReceiptPayload(BaseModel):
    accepted: bool


@router.get("/handoff/locate")
def locate_orphan(worker: str, task: str, start: str, end: str) -> dict[str, Any]:
    """按执行器、任务和区间预览孤立任务定位结果，附触发时心跳依据。"""
    located = handoff_service.locate_orphan(worker, task, start, end)
    trigger = located["trigger"]
    return {
        "worker": worker,
        "task": task,
        "interval": [start, end],
        "is_orphan": trigger is not None and not located["recovered"],
        "recovered": located["recovered"],
        "trigger_heartbeat": trigger,
        "heartbeats": located["heartbeats"],
    }


@router.post("/handoff/query", response_model=ActionResult)
def create_handoff(payload: HandoffQueryPayload) -> ActionResult:
    entry, message = handoff_service.create_handoff(
        payload.worker, payload.task, payload.start, payload.end, payload.owner or ""
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/handoff/{handoff_id}/notify", response_model=ActionResult)
def issue_notification(handoff_id: int, payload: NotifyPayload) -> ActionResult:
    note, message = handoff_service.issue_notification(handoff_id, payload.receiver)
    return ActionResult(ok=note is not None, message=message, entry=note)


@router.post("/handoff/{handoff_id}/recovery", response_model=ActionResult)
def sync_recovery(handoff_id: int, payload: RecoveryPayload) -> ActionResult:
    handoff = handoff_service.get_entry(handoff_id)
    if handoff is None:
        return ActionResult(ok=False, message=f"告警接续查询单 {handoff_id} 不存在")
    entry, message = handoff_service.sync_recovery(
        handoff["执行器编号"], payload.task, payload.recovery_time
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/notify/{notify_id}/receipt", response_model=ActionResult)
def submit_receipt(notify_id: int, payload: ReceiptPayload) -> ActionResult:
    note, message = handoff_service.submit_receipt(notify_id, payload.accepted)
    return ActionResult(ok=note is not None, message=message, entry=note)


@router.get("/handoff/dispatchable")
def dispatchable(worker: str | None = None) -> dict[str, Any]:
    """对照原通知号，列出仍可派人接手的任务。"""
    items = handoff_service.dispatchable_tasks(worker)
    return {"items": items, "total": len(items)}
