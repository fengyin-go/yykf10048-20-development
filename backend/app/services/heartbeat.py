"""心跳记录领域服务。

执行器每次上报都留一条心跳记录，作为告警接续查询单判定孤立任务的唯一依据：
- 异常心跳：执行器失联，对应任务进入孤立候选；
- 正常心跳：迟到但未声明恢复，不会撤销已经受理的接手通知；
- 恢复心跳：执行器带着任务恢复，后续新一轮查询不得再对该任务触发通知。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class HeartbeatService(BaseModuleService):
    MODULE = "heartbeat"
    ENTITY = "心跳记录"
    OPERATION_TERM = "心跳确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "执行器编号", "当前任务", "心跳时间", "心跳结果",
        "心跳分钟", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["执行器编号", "当前任务", "心跳时间", "心跳结果"]
    # 心跳记录用业务结果作为状态，便于工作台直接筛选。
    STATUS_ORDER = ["异常", "正常", "已恢复"]
    ACTION_RULES = {"心跳确认": "正常", "标记恢复": "已恢复", "标记异常": "异常"}
    NEGATIVE_ACTIONS = ["标记异常"]

    def after_create(self, entry):
        result = entry.get("心跳结果", "异常")
        # 心跳记录的状态直接采用业务结果，便于工作台按结果筛选。
        if result in self.STATUS_ORDER:
            entry["status"] = result
        entry["abnormal"] = result == "异常"
        entry["pending"] = result != "已恢复"
        entry.setdefault("心跳编号", f"HB-{entry['id']:04d}")
        # 恢复心跳需要同步执行器状态，避免恢复后的任务再次被新一轮查询捞出。
        if result == "已恢复":
            self.mark_worker_recovered(entry["执行器编号"], entry["心跳时间"])

    @staticmethod
    def mark_worker_recovered(worker_code: str, heartbeat_time: str) -> None:
        from app.store import store

        def _apply():
            for worker in store.rows("worker"):
                if worker.get("执行器编号") == worker_code:
                    worker["abnormal"] = False
                    worker["pending"] = False
                    worker["恢复时间"] = heartbeat_time
                    if worker.get("运行状态") in (None, "", "异常", "失联", "在线"):
                        worker["运行状态"] = "已恢复"

        # 事务内（如心跳登记的 after_create）直接并入当前事务，避免嵌套连接抢锁。
        if store.attach("worker"):
            _apply()
        else:
            with store.edit("worker"):
                _apply()

    @staticmethod
    def task_heartbeats(worker_code: str, task: str):
        from app.store import store
        return [
            row for row in store.rows("heartbeat")
            if row.get("执行器编号") == worker_code and row.get("当前任务") == task
        ]

    @staticmethod
    def is_recovered(worker_code: str, task: str) -> bool:
        """该执行器/任务是否已收到恢复心跳（恢复后不得再触发新一轮通知）。"""
        return any(
            row.get("心跳结果") == "已恢复"
            for row in HeartbeatService.task_heartbeats(worker_code, task)
        )
