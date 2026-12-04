"""接手通知领域服务。

每条记录对应一次实际发出的派单通知。同一轮异常（同执行器+任务+触发心跳）只允许
存在一份有效通知，重复提交由告警接续查询单回读首次办理编号，不再新建。
通知通过独立通知端发出，回执（是否接受）可能迟到，因此领取结果长期保留可查。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class NotifyService(BaseModuleService):
    MODULE = "notify"
    ENTITY = "接手通知"
    OPERATION_TERM = "通知确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "通知编号", "查询单号", "执行器编号", "孤立任务", "触发心跳编号",
        "接手人", "通知状态", "领取结果", "回执时间", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["通知编号", "执行器编号", "孤立任务", "接手人"]
    STATUS_ORDER = ["待回执", "已发出", "已接受", "已拒绝", "已冻结"]
    ACTION_RULES = {
        "通知确认": "已发出",
        "登记接受": "已接受",
        "登记拒绝": "已拒绝",
        "冻结通知": "已冻结",
    }
    NEGATIVE_ACTIONS = ["冻结通知"]
