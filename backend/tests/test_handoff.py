# 告警接续查询单：孤立任务定位、通知幂等、恢复冻结、回执核对
import os

# store 在导入时读取数据库路径，必须在导入业务包之前指向独立临时库。
os.environ.setdefault("WORKBENCH_DB", "/tmp/wb_handoff_test.sqlite3")
if os.path.exists("/tmp/wb_handoff_test.sqlite3"):
    os.remove("/tmp/wb_handoff_test.sqlite3")

from app.services import SERVICES  # noqa: E402
from app.services.handoff import HandoffService  # noqa: E402

worker_svc = SERVICES["worker"]
heartbeat_svc = SERVICES["heartbeat"]
handoff_svc: HandoffService = SERVICES["handoff"]
notify_svc = SERVICES["notify"]


def _make_worker(code: str, task: str):
    entry, missing = worker_svc.create_entry({
        "执行器编号": code,
        "运行状态": "在线",
        "当前任务": task,
        "上次心跳": "",
        "负责人": "值班员甲",
        "附注": "",
    })
    assert missing == []
    return entry


def _heartbeat(code: str, task: str, time_str: str, result: str, minute: str):
    entry, missing = heartbeat_svc.create_entry({
        "执行器编号": code,
        "当前任务": task,
        "心跳时间": time_str,
        "心跳结果": result,
        "心跳分钟": minute,
        "负责人": "值班员甲",
        "附注": "",
    })
    assert missing == []
    return entry


class TestHandoffScenario:
    def test_full_handoff_lifecycle(self):
        w1 = _make_worker("W1", "T2")
        w2 = _make_worker("W2", "T3")

        # 1. W1/W2 录不同的心跳分钟，作为后续按任务+区间筛选的依据。
        hb_w1 = _heartbeat("W1", "T2", "2026-12-04 10:00", "异常", "10:00")
        hb_w2 = _heartbeat("W2", "T3", "2026-12-04 10:07", "异常", "10:07")
        assert hb_w1["心跳编号"] == "HB-0001"
        assert hb_w2["心跳编号"] == "HB-0002"

        # 2. 按任务和区间筛出正确依据：区间只覆盖 W1 的 10:00。
        located_w1 = handoff_svc.locate_orphan("W1", "T2", "2026-12-04 09:50", "2026-12-04 10:03")
        assert located_w1["trigger"]["心跳编号"] == "HB-0001"
        assert located_w1["recovered"] is False
        # 同一区间筛 W2（10:07）查不到异常依据。
        assert handoff_svc.locate_orphan("W2", "T3", "2026-12-04 09:50", "2026-12-04 10:03")["trigger"] is None
        # 后移区间后 W2 才能被定位。
        assert handoff_svc.locate_orphan("W2", "T3", "2026-12-04 10:05", "2026-12-04 10:10")["trigger"]["心跳编号"] == "HB-0002"

        # 3. 发起接续查询单，筛选结果必须能追到触发时的心跳记录。
        handoff_w1, msg = handoff_svc.create_handoff("W1", "T2", "2026-12-04 09:50", "2026-12-04 10:30")
        assert handoff_w1 is not None, msg
        assert handoff_w1["触发心跳编号"] == "HB-0001"
        assert handoff_w1["孤立任务"] == "T2"

        # 区间内没有异常心跳时不允许建单。
        bad, _ = handoff_svc.create_handoff("W1", "T2", "2026-12-04 11:00", "2026-12-04 11:30")
        assert bad is None

        # 4. 受理并发出接手通知；重复提交同一轮异常只记一份，重试读到首次办理编号。
        note1, msg1 = handoff_svc.issue_notification(handoff_w1["id"], "接手人赵六")
        assert note1["通知编号"] == "NT-0001"
        assert "NT-0001" in msg1
        retry_note, retry_msg = handoff_svc.issue_notification(handoff_w1["id"], "接手人赵六")
        assert retry_note["通知编号"] == "NT-0001"
        assert "只记一份" in retry_msg
        valid_w1_notes = [
            n for n in notify_svc.list_entries(size=200)[0]
            if n["执行器编号"] == "W1" and n["孤立任务"] == "T2" and n["是否有效"]
        ]
        assert len(valid_w1_notes) == 1

        # 通知处理结果回写执行器待办。
        w1_after = worker_svc.get_entry(w1["id"])
        assert w1_after["待办通知编号"] == "NT-0001"
        assert w1_after["接续查询单号"] == handoff_w1["查询单号"]
        assert w1_after["pending"] is True

        # 5. 通知回执迟到期间 W1 补报正常心跳：不撤销已受理通知，也不算恢复。
        _heartbeat("W1", "T2", "2026-12-04 10:15", "正常", "10:15")
        assert handoff_svc.locate_orphan("W1", "T2", "2026-12-04 09:50", "2026-12-04 10:30")["recovered"] is False

        # 6. 接手人收到派单后断线（尚无回执），W1 补报恢复心跳，再同步恢复关闭接续单。
        hb_recover = _heartbeat("W1", "T2", "2026-12-04 10:20", "已恢复", "10:20")
        assert hb_recover["status"] == "已恢复"
        closed, close_msg = handoff_svc.sync_recovery("W1", "T2", "2026-12-04 10:20")
        assert closed is not None, close_msg
        assert closed["办理状态"] == "已恢复关闭"
        # 未回执通知被冻结。
        frozen = notify_svc.get_entry(note1["id"])
        assert frozen["通知状态"] == "已冻结"
        assert frozen["是否有效"] is False

        # 7. 恢复后经办人不能再叫第二个人接 T2：旧单不能再发通知，新一轮查询也被拦截。
        again, again_msg = handoff_svc.issue_notification(handoff_w1["id"], "接手人钱七")
        assert again is None and "恢复" in again_msg
        # 新区间同时覆盖异常心跳与恢复心跳：存在异常依据，但因已恢复仍被拦截。
        new_round, new_round_msg = handoff_svc.create_handoff("W1", "T2", "2026-12-04 09:50", "2026-12-04 11:00")
        assert new_round is None and "恢复" in new_round_msg
        w1_recovered = worker_svc.get_entry(w1["id"])
        assert w1_recovered["pending"] is False and w1_recovered["abnormal"] is False

        # 8. W2 未恢复，仍可正常派人。
        handoff_w2, _ = handoff_svc.create_handoff("W2", "T3", "2026-12-04 10:05", "2026-12-04 10:30")
        note2, _ = handoff_svc.issue_notification(handoff_w2["id"], "接手人孙八")
        assert note2["通知编号"] == "NT-0002"
        assert worker_svc.get_entry(w2["id"])["待办通知编号"] == "NT-0002"

        # 9. 接手人补送回执：迟到的 W1 回执仍按原通知号登记；W2 拒绝后任务仍可派人。
        receipt1, rmsg1 = handoff_svc.submit_receipt(note1["id"], accepted=True)
        assert receipt1["领取结果"] == "已接受"
        assert "NT-0001" in rmsg1
        assert worker_svc.get_entry(w1["id"])["最近领取结果"] == "已接受"

        receipt2, _ = handoff_svc.submit_receipt(note2["id"], accepted=False)
        assert receipt2["领取结果"] == "已拒绝"

        # 10. 对照原通知号核对谁还可办：W1 已恢复关闭不再出现；W2 被拒绝仍可派人。
        dispatchable = handoff_svc.dispatchable_tasks()
        codes = {(item["执行器编号"], item["孤立任务"]): item for item in dispatchable}
        assert ("W1", "T2") not in codes
        assert codes[("W2", "T3")]["仍可派人"] is True
        assert codes[("W2", "T3")]["通知编号"] == "NT-0002"

    def test_accepted_receipt_closes_dispatch(self):
        _make_worker("W3", "T4")
        _heartbeat("W3", "T4", "2026-12-04 12:00", "异常", "12:00")
        handoff, _ = handoff_svc.create_handoff("W3", "T4", "2026-12-04 11:50", "2026-12-04 12:10")
        note, _ = handoff_svc.issue_notification(handoff["id"], "接手人周九")
        handoff_svc.submit_receipt(note["id"], accepted=True)
        items = { (i["执行器编号"], i["孤立任务"]): i for i in handoff_svc.dispatchable_tasks() }
        assert items[("W3", "T4")]["仍可派人"] is False
