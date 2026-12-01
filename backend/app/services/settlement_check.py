"""结案核对记录：凭生效复核回执登记，记录原验收签署人与迟到补证情况。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class SettlementCheckService(BaseModuleService):
    MODULE = "settlement_check"
    ENTITY = "结案核对"
    OPERATION_TERM = "核对结案"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "结案单号", "整改单编号", "关联事件编号", "生效复核编号", "原验收日期",
        "原验收签署人", "原验收影像", "迟到补证数", "结案结论", "结案确认人",
    ]
    REQUIRED_FIELDS = ["结案单号", "整改单编号", "生效复核编号"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"核对结案": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
