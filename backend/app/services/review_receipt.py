"""复核办理回执：每轮复核一张回执，误验撤回、签回与结案都以回执为准。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class ReviewReceiptService(BaseModuleService):
    MODULE = "review_receipt"
    ENTITY = "复核办理回执"
    OPERATION_TERM = "下发回执"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "回执编号", "复核轮次", "整改单编号", "验收单号", "关联事件编号", "责任单位",
        "申请人", "申请时间", "受理人", "实地复核人", "办理状态", "生效标记", "下一办理人",
    ]
    REQUIRED_FIELDS = ["回执编号", "整改单编号", "申请人"]
    STATUS_ORDER = ["待受理", "已受理", "实地复核待签", "已签回", "已结案", "已撤回"]
    ACTION_RULES = {}
    NEGATIVE_ACTIONS = []
