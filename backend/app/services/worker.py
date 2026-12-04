"""执行器状态领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class WorkerService(BaseModuleService):
    def after_create(self, entry):
        from datetime import datetime, timedelta
        from app.store import store
        try:
            last = datetime.strptime(entry.get("上次心跳", ""), "%Y-%m-%d %H:%M")
            if datetime.now() - last > timedelta(seconds=30):
                entry["abnormal"] = True
                for lr in store.rows("lease"):
                    if lr.get("负责人") == entry.get("执行器编号"):
                        lr["status"] = "已撤回"
                        lr["abnormal"] = True
        except:
            pass
    MODULE = "worker"
    ENTITY = "执行器"
    OPERATION_TERM = "状态确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["执行器编号", "运行状态", "当前任务", "上次心跳", "接手任务", "待办通知编号", "接续查询单号", "最近领取结果", "负责人", "附注"]
    REQUIRED_FIELDS = ["执行器编号", "运行状态", "当前任务"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"状态确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
