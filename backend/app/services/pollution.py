"""污染事件领域服务：上报事件时自动创建整改督办单。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.services.rectify import RectifyService


class PollutionService(BaseModuleService):
    MODULE = "pollution"
    ENTITY = "事件记录"
    OPERATION_TERM = "上报事件"
    ACTION_HOLD = None
    LIST_FIELDS = ["事件描述", "发现位置", "污染类型", "紧急程度", "事件编号", "结案结论", "下一办理人", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["事件描述", "发现位置", "污染类型"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"上报事件": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(
        self, entry_id: int, action: str, actor: str | None = None, **context: Any
    ) -> tuple[dict[str, Any] | None, str]:
        entry, message = super()._run_action(entry_id, action, actor=actor, **context)
        if entry and action == "上报事件":
            # 跨模块数据流：上报污染事件时自动生成整改督办单
            rectify = store.create_rectify_from_pollution(entry_id)
            if rectify:
                message += "，已自动生成整改督办单"
        return entry, message

    def get_rectifications(self, pollution_id: int) -> list[dict[str, Any]]:
        """获取此污染事件关联的整改督办单。"""
        return store.get_pollution_rectifications(pollution_id)

    def settlement_status(self, pollution_id: int) -> dict[str, Any] | None:
        """污染事件（如油膜 Q17）能否结案：只看生效的那一次复核。

        结案前先查已受理的复核与确认权限，再打开误验的原验收历史影像核对
        原签署人；迟到补拍的照片单独列出，不能冒充已看过的证据。
        """
        from app.services import review

        event = store.find(self.MODULE, pollution_id)
        if event is None:
            return None
        event_no = str(event.get("事件编号") or "")
        rectifies = store.get_pollution_rectifications(pollution_id)
        if not rectifies and event_no:
            rectifies = [
                row for row in store.rows("rectify")
                if row.get("关联事件编号") == event_no
            ]
        effective_rows = []
        for rectify in rectifies:
            effective = review.effective_receipt(rectify)
            receipts = review.receipts_for_rectify(rectify["id"])
            effective_rows.append({
                "整改单编号": rectify["id"],
                "登记编号": rectify.get("登记编号", ""),
                "复核状态": rectify.get("复核状态", ""),
                "生效复核编号": rectify.get("生效复核编号", ""),
                "结案结论": rectify.get("结案结论", "未结案"),
                "下一办理人": rectify.get("下一办理人", ""),
                "已受理复核": [
                    row.get("回执编号") for row in receipts
                    if row.get("办理状态") not in (review.STAGE_DRAFT, review.STAGE_WITHDRAWN)
                ],
                "生效复核": (
                    {
                        "回执编号": effective.get("回执编号", ""),
                        "办理状态": effective.get("办理状态", ""),
                        "签回人": effective.get("签回人", ""),
                        "签回结论": effective.get("签回结论", ""),
                        "结案确认人": effective.get("结案确认人", ""),
                    }
                    if effective else None
                ),
                "全部复核": [
                    {
                        "回执编号": row.get("回执编号", ""),
                        "办理状态": row.get("办理状态", ""),
                        "撤回信号": row.get("撤回信号", ""),
                        "下一办理人": row.get("下一办理人", ""),
                    }
                    for row in receipts
                ],
                "验收裁决": RectifyService().verification_options(rectify["id"]) or [],
                "原验收": {
                    "验收日期": rectify.get("验收日期", ""),
                    "签署人": rectify.get("原验收签署人", ""),
                    "影像": rectify.get("原验收影像", ""),
                },
                "迟到补证": [
                    {
                        "影像编号": evidence.get("影像编号", ""),
                        "拍摄时间": evidence.get("拍摄/签署时间", ""),
                        "签署人": evidence.get("签署人", ""),
                        "证据状态": evidence.get("证据状态", ""),
                    }
                    for evidence in review.evidence_for(str(rectify.get("登记编号") or ""))
                    if evidence.get("证据类型") == "补充现场照片"
                ],
            })
        can_close = any(
            row["生效复核"] and row["生效复核"]["办理状态"] == review.STAGE_SIGNED
            for row in effective_rows
        )
        verdict = "可结案" if can_close else "不可结案"
        if any(row["复核状态"] == review.REVIEW_CLOSED for row in effective_rows):
            verdict = "已结案"
        handlers = sorted({
            row["下一办理人"] for row in effective_rows if row["下一办理人"]
        })
        return {
            "event": event,
            "事件编号": event_no,
            "结案结论": verdict,
            "结案依据": "只认生效复核编号对应的那一轮",
            "下一办理人": handlers,
            "整改单": effective_rows,
        }