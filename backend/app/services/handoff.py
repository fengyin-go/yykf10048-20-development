"""告警接续查询单领域服务。

执行器状态本身没有「按孤立任务定位待办告警」的入口，本模块补上这条接续链路：

1. 值班员按「执行器 + 任务 + 时间区间」发起查询，服务依据心跳记录筛出仍未恢复的
   孤立任务，并把触发时命中的那条异常心跳编号写回单据，保证筛选结果可追溯；
2. 同一轮异常（同执行器+任务+异常心跳）重复提交只生成一份有效接手通知，通知重试
   读到的始终是首次办理编号；
3. 告警规则按本单据受理通知，处理结果回写执行器待办；
4. 已经恢复（出现恢复心跳）的任务，在新一轮查询里被拦截，不能再触发通知；
5. 恢复后仍可对未恢复的其他执行器/任务派人；通知回执（是否接受）补送后，按原通知
   编号即可核对谁还可以接手该任务。
"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.heartbeat import HeartbeatService


class HandoffService(BaseModuleService):
    MODULE = "handoff"
    ENTITY = "告警接续查询单"
    OPERATION_TERM = "接续受理"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "查询单号", "执行器编号", "孤立任务", "查询区间起", "查询区间止",
        "触发心跳编号", "通知编号", "办理状态", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["执行器编号", "孤立任务", "查询区间起", "查询区间止"]
    STATUS_ORDER = ["草稿", "待受理", "已受理", "已恢复关闭", "已撤回"]
    ACTION_RULES = {
        "接续受理": "已受理",
        "提交查询": "待受理",
        "恢复关闭": "已恢复关闭",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ---- 查询与筛选 -------------------------------------------------

    def locate_orphan(self, worker_code: str, task: str, start: str, end: str) -> dict:
        """依据心跳记录在给定区间内定位孤立任务，并返回触发依据。"""
        heartbeats = [
            row for row in HeartbeatService.task_heartbeats(worker_code, task)
            if start <= str(row.get("心跳时间", "")) <= end
        ]
        abnormal = [row for row in heartbeats if row.get("心跳结果") == "异常"]
        recovered = any(row.get("心跳结果") == "已恢复" for row in heartbeats)
        return {
            "heartbeats": heartbeats,
            "abnormal": abnormal,
            "recovered": recovered,
            # 触发依据取区间内最后一条异常心跳，保证每次筛选都能追到具体心跳记录。
            "trigger": abnormal[-1] if abnormal else None,
        }

    def create_handoff(
        self, worker_code: str, task: str, start: str, end: str, owner: str = ""
    ) -> tuple[dict | None, str]:
        """发起一轮告警接续查询；已恢复或无异常依据时拒绝生成单据。"""
        from app.store import store
        located = self.locate_orphan(worker_code, task, start, end)
        if located["recovered"]:
            return None, "任务已收到恢复心跳，不能再从新一轮查询触发通知"
        trigger = located["trigger"]
        if trigger is None:
            return None, "区间内没有异常心跳记录，无法定位孤立任务"

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {
                "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
                "查询单号": f"HO-{len(rows) + 1:04d}",
                "执行器编号": worker_code,
                "孤立任务": task,
                "查询区间起": start,
                "查询区间止": end,
                "触发心跳编号": trigger.get("心跳编号", f"HB-{trigger.get('id')}"),
                "触发心跳时间": trigger.get("心跳时间", ""),
                "通知编号": "",
                "办理状态": "待受理",
                "负责人": owner,
                "附注": "",
                "status": "待受理",
                "pending": True,
                "abnormal": True,
            }
            rows.append(entry)
        return entry, "孤立任务已定位，等待告警规则受理"

    # ---- 通知（幂等） -----------------------------------------------

    def issue_notification(self, handoff_id: int, receiver: str) -> tuple[dict | None, str]:
        """为单据受理并发出接手通知；同一轮异常重复提交只保留一份有效通知。"""
        from app.store import store
        with store.edit(self.MODULE, "notify", "worker"):
            handoff = store.find(self.MODULE, handoff_id)
            if handoff is None:
                return None, f"{self.ENTITY} {handoff_id} 不存在或已归档"
            if handoff.get("办理状态") == "已恢复关闭":
                return None, "任务已恢复关闭，不能再派人接手"

            # 已存在有效通知：重试直接回读首次办理编号，不再新建。
            existing = self._find_active_notification(
                handoff["执行器编号"], handoff["孤立任务"], handoff["触发心跳编号"]
            )
            if existing is not None:
                handoff["通知编号"] = existing["通知编号"]
                return existing, f"同一轮异常已发出通知 {existing['通知编号']}，重复提交只记一份"
            # 单据自身已带通知编号（如重试同一张单）：同样回读首次办理编号。
            if handoff.get("通知编号"):
                bound = next(
                    (n for n in store.rows("notify") if n.get("通知编号") == handoff["通知编号"]),
                    None,
                )
                if bound is not None:
                    return bound, f"同一轮异常已发出通知 {bound['通知编号']}，重复提交只记一份"

            notify_rows = store.rows("notify")
            note = {
                "id": max((int(r.get("id", 0)) for r in notify_rows), default=0) + 1,
                "通知编号": f"NT-{len(notify_rows) + 1:04d}",
                "查询单号": handoff["查询单号"],
                "执行器编号": handoff["执行器编号"],
                "孤立任务": handoff["孤立任务"],
                "触发心跳编号": handoff["触发心跳编号"],
                "接手人": receiver,
                "通知状态": "已发出",
                "领取结果": "待回执",
                "回执时间": "",
                "是否有效": True,
                "负责人": handoff.get("负责人", ""),
                "附注": "",
                "status": "待回执",
                "pending": True,
                "abnormal": False,
            }
            notify_rows.append(note)
            handoff["通知编号"] = note["通知编号"]
            handoff["办理状态"] = "已受理"
            handoff["status"] = "已受理"
            handoff["pending"] = True
            self._write_back_worker(handoff, note["通知编号"])
            return note, f"接手通知 {note['通知编号']} 已发出并回写执行器待办"

    @staticmethod
    def _find_active_notification(worker_code: str, task: str, trigger_code: str):
        from app.store import store
        return next(
            (
                row for row in store.rows("notify")
                if row.get("执行器编号") == worker_code
                and row.get("孤立任务") == task
                and row.get("触发心跳编号") == trigger_code
                and row.get("是否有效")
            ),
            None,
        )

    @staticmethod
    def _write_back_worker(handoff: dict, notify_code: str) -> None:
        from app.store import store
        for worker in store.rows("worker"):
            if worker.get("执行器编号") == handoff["执行器编号"]:
                worker["pending"] = True
                worker["abnormal"] = True
                worker["接手任务"] = handoff["孤立任务"]
                worker["待办通知编号"] = notify_code
                worker["接续查询单号"] = handoff["查询单号"]

    # ---- 恢复关闭 ----------------------------------------------------

    def sync_recovery(self, worker_code: str, task: str, recovery_time: str) -> tuple[dict | None, str]:
        """同步恢复心跳：关闭该执行器/任务的接续单据，并冻结未回执的通知，禁止再叫第二人。"""
        from app.store import store
        closed = None
        with store.edit(self.MODULE, "notify", "worker"):
            for handoff in store.rows(self.MODULE):
                if (
                    handoff.get("执行器编号") == worker_code
                    and handoff.get("孤立任务") == task
                    and handoff.get("办理状态") != "已恢复关闭"
                ):
                    handoff["办理状态"] = "已恢复关闭"
                    handoff["status"] = "已恢复关闭"
                    handoff["pending"] = False
                    handoff["abnormal"] = False
                    handoff["附注"] = f"已于 {recovery_time} 恢复，停止再次派人"
                    closed = handoff
            # 已发出但还没回执的通知随恢复冻结，经办人无法再发第二份。
            for note in store.rows("notify"):
                if (
                    note.get("执行器编号") == worker_code
                    and note.get("孤立任务") == task
                    and note.get("是否有效")
                    and note.get("领取结果") == "待回执"
                ):
                    note["通知状态"] = "已冻结"
                    note["是否有效"] = False
                    note["附注"] = "任务恢复，通知冻结，禁止二次派人"
            for worker in store.rows("worker"):
                if worker.get("执行器编号") == worker_code:
                    worker["pending"] = False
                    worker["abnormal"] = False
                    worker["恢复时间"] = recovery_time
                    if worker.get("运行状态") in (None, "", "异常", "失联", "在线"):
                        worker["运行状态"] = "已恢复"
        if closed is None:
            return None, "没有需要关闭的接续单据"
        return closed, f"{closed['查询单号']} 已随恢复关闭，未回执通知已冻结"

    # ---- 回执补送 ----------------------------------------------------

    def submit_receipt(self, notify_id: int, accepted: bool) -> tuple[dict | None, str]:
        """接手人补送「是否接受」结果，并按原通知编号回写单据与执行器待办。"""
        from app.store import store
        with store.edit("notify", self.MODULE, "worker"):
            note = store.find("notify", notify_id)
            if note is None:
                return None, f"接手通知 {notify_id} 不存在"
            note["领取结果"] = "已接受" if accepted else "已拒绝"
            note["通知状态"] = "已接受" if accepted else "已拒绝"
            note["回执时间"] = self._now()
            note["pending"] = False
            note_code = note["通知编号"]
            handoff_ref = next(
                (h for h in store.rows(self.MODULE) if h.get("通知编号") == note_code),
                None,
            )
            if handoff_ref is not None:
                # 已随恢复关闭的单据只补记回执说明，不能被迟到回执重新打开。
                if handoff_ref.get("办理状态") != "已恢复关闭":
                    handoff_ref["办理状态"] = "已受理"
                handoff_ref["附注"] = (
                    f"通知 {note_code} 回执：{note['领取结果']}"
                )
                for worker in store.rows("worker"):
                    if worker.get("执行器编号") == note["执行器编号"]:
                        worker["最近领取结果"] = note["领取结果"]
                        worker["待办通知编号"] = note_code
        return note, f"通知 {note_code} 回执已登记（{note['领取结果']}）"

    @staticmethod
    def _now() -> str:
        from datetime import datetime
        return datetime.now().strftime("%Y-%m-%d %H:%M")

    # ---- 可派人核对 --------------------------------------------------

    def dispatchable_tasks(self, worker_code: str | None = None) -> list[dict]:
        """对照原通知号，列出仍可派人接手的任务（未恢复且无有效接受通知）。"""
        from app.store import store
        result = []
        for handoff in store.rows(self.MODULE):
            if worker_code and handoff.get("执行器编号") != worker_code:
                continue
            if handoff.get("办理状态") == "已恢复关闭":
                continue
            accepted = any(
                n.get("执行器编号") == handoff["执行器编号"]
                and n.get("孤立任务") == handoff["孤立任务"]
                and n.get("是否有效")
                and n.get("领取结果") == "已接受"
                for n in store.rows("notify")
            )
            result.append({
                "查询单号": handoff["查询单号"],
                "执行器编号": handoff["执行器编号"],
                "孤立任务": handoff["孤立任务"],
                "通知编号": handoff.get("通知编号", ""),
                "仍可派人": not accepted,
            })
        return result
