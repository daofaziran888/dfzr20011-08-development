"""验收影像证据：区分原验收证据与迟到补证，历史签署人和影像可回查。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class VerificationEvidenceService(BaseModuleService):
    MODULE = "verification_evidence"
    ENTITY = "验收证据"
    OPERATION_TERM = "归档证据"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "证据类型", "验收单号", "整改单编号", "复核单编号", "拍摄/签署时间",
        "关联验收时间", "签署人", "影像编号", "影像说明", "证据状态", "是否已核对",
    ]
    REQUIRED_FIELDS = ["证据类型", "验收单号"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"归档证据": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
