"""整改督办领域服务：验收 / 复核 / 撤回 / 签回 / 结案核对。

关键约束：

1. 验收可被误验，误验通过「复核办理回执」撤回；回执逐轮留存，旧回执不被覆盖。
2. 整改单上的两份验收（原验收、复核验收）各自带裁决标签，手机端据此指出能办结的一份。
3. 结案只看「生效复核编号」指向的那一轮复核，原验收的历史影像与迟到补证都不参与。
4. 撤回信号带 ``signal_id``，重复上报按信号号幂等，只让对应那轮验收退出当前办理。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services import review
from app.store import store


class RectifyService(BaseModuleService):
    MODULE = "rectify"
    ENTITY = "整改单"
    OPERATION_TERM = "验收整改"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "整改事项", "责任单位", "整改期限", "验收结果", "登记编号", "负责人", "生效版本", "备注说明",
        "关联事件编号", "验收日期", "验收办理人", "验收影像", "原验收影像", "原验收签署人",
        "复核状态", "生效复核编号", "结案结论", "下一办理人", "验收轮次",
    ]
    REQUIRED_FIELDS = ["整改事项", "责任单位", "整改期限"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "验收整改": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
        "申请复核": "已确认",
        "撤回误验": "已撤回",
        "复核签回": "已确认",
        "结案确认": "已确认",
    }
    NEGATIVE_ACTIONS = ["撤回记录", "撤回误验"]

    # ── 动作分派 ──

    def _run_action(
        self, entry_id: int, action: str, actor: str | None = None, **context: Any
    ) -> tuple[dict[str, Any] | None, str]:
        handlers = {
            "验收整改": self._accept_verification,
            "申请复核": self._request_review,
            "提交确认": self._request_review,
            "撤回误验": self._withdraw_wrong_verification,
            "撤回记录": self._withdraw_wrong_verification,
            "复核签回": self._sign_back,
            "结案确认": self._confirm_settlement,
        }
        handler = handlers.get(action)
        if handler is not None:
            entry, message = handler(entry_id, actor=actor, **context)
            if entry is not None:
                self._sync_event(entry)
            return entry, message
        return super()._run_action(entry_id, action, actor=actor, **context)

    @staticmethod
    def _sync_event(entry: dict[str, Any]) -> None:
        """把整改单的结案结论与下一办理人回写到关联污染事件（如油膜 Q17）。"""
        event_no = str(entry.get("关联事件编号") or "")
        if not event_no:
            return
        rows = store.rows("pollution")
        for row in rows:
            if row.get("事件编号") == event_no:
                row["结案结论"] = entry.get("结案结论", "未结案")
                row["下一办理人"] = entry.get("下一办理人", "")
                row["生效复核编号"] = entry.get("生效复核编号", "")
                row["复核状态"] = entry.get("复核状态", review.REVIEW_NONE)
                break
        store.save("pollution", rows)

    # ── 验收整改：登记原验收，并给出证据裁决 ──

    def _accept_verification(
        self, entry_id: int, *, actor: str | None = None,
        evidence_date: str | None = None, evidence_image: str | None = None,
        evidence_signer: str | None = None, **_: Any,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        state = str(entry.get("复核状态") or review.REVIEW_NONE)
        if state in (review.REVIEW_FIELD, review.REVIEW_SIGNED, review.REVIEW_CLOSED):
            receipt = review.pending_receipt_for_rectify(entry_id)
            tip = receipt.get("回执编号") if receipt else "已受理复核"
            return None, f"复核已进入办理（{tip}），请走复核签回或结案确认，不能重复验收"
        round_no = int(entry.get("验收轮次") or 1)
        if entry.get("status") == "已撤回":
            round_no += 1
        accepted_date = evidence_date or review.now_text()[:10]
        accepted_image = evidence_image or str(entry.get("原验收影像") or entry.get("验收影像") or "")
        accepted_signer = evidence_signer or actor or str(entry.get("原验收签署人") or entry.get("负责人") or "")
        entry["验收日期"] = accepted_date
        entry["验收办理人"] = accepted_signer
        entry["验收影像"] = accepted_image
        entry["原验收影像"] = accepted_image
        entry["原验收签署人"] = accepted_signer
        entry["验收轮次"] = round_no
        entry["复核状态"] = review.REVIEW_NONE
        entry["结案结论"] = "未结案"
        entry["生效复核编号"] = ""
        entry["下一办理人"] = ""
        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        return entry, f"{self.ENTITY}已验收整改（第{round_no}轮，验收人 {accepted_signer}）"

    # ── 申请复核：生成复核办理回执，不改动原验收证据 ──

    def _request_review(
        self, entry_id: int, *, actor: str | None = None,
        reason: str | None = None, reviewer: str | None = None, **_: Any,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != "已确认":
            return None, "仅已确认的验收可以申请复核"
        pending = review.pending_receipt_for_rectify(entry_id)
        if pending is not None:
            return None, f"该验收已有复核在办理中：{pending.get('回执编号')}"
        if not entry.get("验收日期") or not entry.get("原验收签署人"):
            return None, "缺少原验收日期或签署人，无法发起复核"
        rows = store.rows(review.RECEIPT_MODULE)
        round_no = int(len(review.receipts_for_rectify(entry_id))) + 1
        receipt_no = f"REVW-{entry_id:04d}-{round_no:02d}"
        applicant = review.current_actor_default(actor)
        receipt = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "status": review.STAGE_DRAFT,
            "pending": True,
            "abnormal": False,
            "回执编号": receipt_no,
            "复核轮次": round_no,
            "整改单编号": entry_id,
            "验收单号": entry.get("登记编号", ""),
            "关联事件编号": entry.get("关联事件编号", ""),
            "责任单位": entry.get("责任单位", ""),
            "申请人": applicant,
            "申请时间": review.now_text(),
            "申请原因": reason or "原验收与现场不符，申请复核",
            "下发时间": review.now_text(),
            "受理人": reviewer or "",
            "实地复核人": reviewer or "",
            "办理状态": review.STAGE_DRAFT,
            "签回结论": "",
            "原验收日期": entry.get("验收日期", ""),
            "原验收办理人": entry.get("原验收签署人", ""),
            "原验收影像": entry.get("原验收影像", ""),
            "生效标记": "待受理（尚不能据以结案）",
            "下一办理人": reviewer or applicant,
            "下一办理说明": f"受理后安排现场复看，签回人 {reviewer or applicant}",
            "信号编号": review.signal_id_for(entry_id, round_no, "复核申请"),
            "撤回信号": "",
            "办理轨迹": [],
        }
        review.append_timeline(
            receipt, f"值班员 {applicant} 提交复核请求，等待受理（原因：{receipt['申请原因']}）"
        )
        rows.append(receipt)
        review.save_receipts(rows)
        entry["复核状态"] = review.REVIEW_REQUESTED
        entry["下一办理人"] = receipt["下一办理人"]
        entry["pending"] = True
        return entry, f"复核请求已登记，回执 {receipt_no} 待受理"

    # ── 撤回误验：只让对应那轮验收退出当前办理，重复信号幂等 ──

    def _withdraw_wrong_verification(
        self, entry_id: int, *, actor: str | None = None,
        signal_id: str | None = None, evidence_date: str | None = None,
        evidence_image: str | None = None, signer: str | None = None,
        **_: Any,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("结案结论") == "已结案":
            return None, "该验收已结案，历史复核信号不再改变当前办理"
        rows = store.rows(review.RECEIPT_MODULE)
        history = [row for row in rows if int(row.get("整改单编号") or 0) == int(entry_id)]
        history.sort(key=lambda row: (int(row.get("复核轮次") or 0), str(row.get("下发时间") or "")))
        receipt = next(
            (row for row in reversed(history)
             if row.get("办理状态") not in (review.STAGE_CLOSED, review.STAGE_WITHDRAWN)),
            None,
        )
        actor_name = review.current_actor_default(actor)
        # 1) 信号重放：同一信号号已处理过，只确认状态，不重复退出
        replayed = next(
            (row for row in history if signal_id and row.get("撤回信号") == signal_id),
            None,
        ) or next(
            (row for row in history if signal_id and signal_id in (row.get("历史撤回信号") or [])),
            None,
        )
        if replayed is not None:
            return entry, (
                f"撤回信号 {signal_id} 已于 {replayed.get('撤回时间', '先前')} 处理，"
                f"本次重放不重复生效（对应验收仍为「{replayed.get('办理状态')}」）"
            )
        # 2) 当前轮次已签回 / 已结案：迟到信号只能留痕，不能把第二轮打回
        if receipt is None:
            latest = history[-1] if history else None
            if latest is not None and latest.get("办理状态") in (review.STAGE_SIGNED, review.STAGE_CLOSED):
                latest.setdefault("历史撤回信号", []).append(signal_id or "未编号信号")
                review.save_receipts(rows)
                return entry, (
                    f"撤回信号 {signal_id or '未编号信号'} 对应的验收已"
                    f"「{latest.get('办理状态')}」，仅记录，不影响当前办理"
                )
        # 3) 权限核对：原签署人、责任单位或本轮实地复核人可撤回
        allowed, note = review.withdraw_permission(actor_name, entry, receipt)
        if not allowed:
            return None, note
        round_no = int(receipt.get("复核轮次") or 1) if receipt else int(entry.get("验收轮次") or 1)
        clean_signal = signal_id or review.signal_id_for(entry_id, round_no, "撤回误验")
        if receipt is not None:
            receipt["撤回信号"] = clean_signal
            receipt["撤回人"] = actor_name
            receipt["撤回时间"] = review.now_text()
            receipt["办理状态"] = review.STAGE_WITHDRAWN
            receipt["status"] = review.STAGE_WITHDRAWN
            receipt["pending"] = False
            receipt["生效标记"] = "已撤回（对应验收退出当前办理）"
            receipt["下一办理人"] = entry.get("责任单位") or entry.get("负责人") or ""
            receipt["下一办理说明"] = "重新提交验收单后再申请复核"
            review.append_timeline(
                receipt,
                f"{actor_name} 撤回误验（信号 {clean_signal}），原验收证据继续留档，"
                f"下一办理人 {receipt['下一办理人']}",
            )
            # 4) 第二轮实地复核回到待签状态，等待复看人签回
            follow_up = self._follow_up_receipt(rows, entry, receipt, round_no + 1)
            rows.append(follow_up)
            entry["下一办理人"] = follow_up["下一办理人"]
        else:
            entry["下一办理人"] = entry.get("责任单位") or entry.get("负责人") or ""
        # 原验收证据留档：打上“随误验撤回”标记，但保留日期、办理人、影像
        evidence_rows = store.rows(review.EVIDENCE_MODULE)
        for evidence in evidence_rows:
            if evidence.get("验收单号") != entry.get("登记编号"):
                continue
            if str(evidence.get("证据状态") or "").startswith("原验收"):
                evidence["证据状态"] = "原验收证据（随误验撤回，可回查）"
                evidence["status"] = "已撤回"
            # 迟到的现场照片仍属于刚撤回的那一轮：不并入下一轮，也不能冒充已看过的证据
            if evidence.get("证据类型") == "补充现场照片":
                evidence["复核轮次"] = int(evidence.get("复核轮次") or round_no)
                evidence["证据状态"] = (
                    f"迟到补证（仍属第{evidence['复核轮次']}轮，不能作为下一轮已看证据）"
                )
        review.save_evidence(evidence_rows)
        review.save_receipts(rows)
        entry["status"] = "已撤回"
        entry["pending"] = False
        entry["abnormal"] = True
        entry["验收结果"] = "验收已撤回"
        entry["复核状态"] = review.REVIEW_WITHDRAWN
        entry["生效复核编号"] = ""
        entry["结案结论"] = "未结案"
        entry.setdefault("撤回信号记录", []).append(clean_signal)
        if evidence_image:
            entry["补证影像"] = evidence_image
        if evidence_date:
            entry["补证时间"] = evidence_date
        if signer:
            entry["撤回申请人"] = signer
        return entry, (
            f"误验已撤回（信号 {clean_signal}），原验收日期 {entry.get('验收日期')}、"
            f"办理人 {entry.get('原验收签署人')}、影像 {entry.get('原验收影像')} 仍可回查；"
            f"第二轮实地复核待签，下一办理人 {entry.get('下一办理人')}"
        )

    def _follow_up_receipt(
        self, rows: list[dict[str, Any]], entry: dict[str, Any],
        withdrawn: dict[str, Any], round_no: int,
    ) -> dict[str, Any]:
        """误验撤回后开出的下一轮回执：第二轮实地复核回到待签状态。"""
        receipt_no = f"REVW-{entry['id']:04d}-{round_no:02d}"
        reviewer = str(withdrawn.get("实地复核人") or withdrawn.get("受理人") or entry.get("负责人") or "")
        follow_up = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "status": review.STAGE_FIELD,
            "pending": True,
            "abnormal": False,
            "回执编号": receipt_no,
            "复核轮次": round_no,
            "整改单编号": entry["id"],
            "验收单号": entry.get("登记编号", ""),
            "关联事件编号": entry.get("关联事件编号", ""),
            "责任单位": entry.get("责任单位", ""),
            "申请人": withdrawn.get("申请人", ""),
            "申请时间": withdrawn.get("申请时间", ""),
            "申请原因": withdrawn.get("申请原因", ""),
            "下发时间": review.now_text(),
            "受理人": withdrawn.get("受理人", ""),
            "实地复核人": reviewer,
            "办理状态": review.STAGE_FIELD,
            "签回结论": "",
            "原验收日期": entry.get("验收日期", ""),
            "原验收办理人": entry.get("原验收签署人", ""),
            "原验收影像": entry.get("原验收影像", ""),
            "生效标记": "第二轮实地复核待签（尚未生效）",
            "下一办理人": reviewer,
            "下一办理说明": f"现场复看后由 {reviewer} 签回",
            "信号编号": review.signal_id_for(entry["id"], round_no, "实地复核"),
            "撤回信号": "",
            "前置回执": withdrawn.get("回执编号", ""),
            "办理轨迹": [
                f"{review.now_text()} 因回执 {withdrawn.get('回执编号')} 撤回误验，"
                f"转入第二轮实地复核，待 {reviewer} 签回",
            ],
        }
        return follow_up

    # ── 复核签回：现场复看后回填复核验收 ──

    def _sign_back(
        self, entry_id: int, *, actor: str | None = None,
        result: str | None = None, evidence_image: str | None = None,
        evidence_date: str | None = None, **_: Any,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        rows = store.rows(review.RECEIPT_MODULE)
        history = [row for row in rows if int(row.get("整改单编号") or 0) == int(entry_id)]
        if not history:
            return None, "没有复核办理回执，无法签回"
        receipt = sorted(
            history, key=lambda row: int(row.get("复核轮次") or 0)
        )[-1]
        stage = receipt.get("办理状态")
        if stage == review.STAGE_SIGNED:
            return entry, f"回执 {receipt.get('回执编号')} 已签回，重复提交不改变生效轮次"
        if stage == review.STAGE_CLOSED:
            return entry, f"回执 {receipt.get('回执编号')} 已结案，无需重复签回"
        if stage == review.STAGE_WITHDRAWN:
            return None, f"回执 {receipt.get('回执编号')} 已随误验撤回，需重新验收后再申请复核"
        if stage not in (review.STAGE_DRAFT, review.STAGE_ACCEPTED, review.STAGE_FIELD):
            return None, f"回执 {receipt.get('回执编号')} 当前为「{stage}」，不在可签回状态"
        if stage == review.STAGE_DRAFT:
            receipt["办理状态"] = review.STAGE_ACCEPTED
            receipt["status"] = review.STAGE_ACCEPTED
            receipt["受理人"] = receipt.get("受理人") or review.current_actor_default(actor)
            review.append_timeline(receipt, f"复核受理：{receipt['受理人']}")
        actor_name = review.current_actor_default(actor)
        signer = str(receipt.get("实地复核人") or actor_name)
        signed_date = evidence_date or review.now_text()[:10]
        signed_image = evidence_image or str(entry.get("验收影像") or entry.get("原验收影像") or "")
        receipt["办理状态"] = review.STAGE_SIGNED
        receipt["status"] = review.STAGE_SIGNED
        receipt["pending"] = False
        receipt["签回结论"] = result or "现场复看符合整改要求，同意签回"
        receipt["签回人"] = signer
        receipt["签回时间"] = review.now_text()
        receipt["复核验收日期"] = signed_date
        receipt["复核验收影像"] = signed_image
        receipt["生效标记"] = "本轮复核已签回（结案只看本轮）"
        receipt["下一办理人"] = receipt.get("受理人") or actor_name
        receipt["下一办理说明"] = f"由受理人 {receipt['下一办理人']} 执行结案确认"
        review.append_timeline(receipt, f"{signer} 实地复核后签回：{receipt['签回结论']}")
        review.save_receipts(rows)
        entry["复核状态"] = review.REVIEW_SIGNED
        entry["status"] = "已确认"
        entry["pending"] = True
        entry["abnormal"] = False
        entry["复核验收日期"] = signed_date
        entry["复核验收影像"] = signed_image
        entry["复核签回人"] = signer
        entry["生效复核编号"] = receipt.get("回执编号", "")
        entry["验收结果"] = "复核已签回，待结案"
        entry["下一办理人"] = receipt["下一办理人"]
        return entry, (
            f"复核已签回（回执 {receipt.get('回执编号')}，第{receipt.get('复核轮次')}轮），"
            f"可据本轮办结，下一办理人 {receipt['下一办理人']}"
        )

    # ── 结案确认：先查已受理复核与确认权限，再回查原验收历史影像 ──

    def _confirm_settlement(
        self, entry_id: int, *, actor: str | None = None, **_: Any,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("结案结论") == "已结案":
            return entry, f"{self.ENTITY}已结案，无需重复核对"
        accepted = [
            row for row in review.receipts_for_rectify(entry_id)
            if row.get("办理状态") not in (review.STAGE_DRAFT, review.STAGE_WITHDRAWN)
        ]
        if not accepted:
            return None, "没有已受理的复核，结案前必须先受理复核"
        receipt = review.effective_receipt(entry)
        if receipt is None:
            return None, "生效复核编号为空，结案只认已签回的那一轮复核"
        if receipt.get("办理状态") != review.STAGE_SIGNED:
            return None, f"生效复核 {receipt.get('回执编号')} 尚未签回，不能结案"
        actor_name = review.current_actor_default(actor)
        allowed, note = review.close_permission(actor_name, receipt)
        if not allowed:
            return None, note
        # 回查原验收历史影像，核对原签署人；补证照片不得替代
        historical = [
            row for row in review.evidence_for(str(entry.get("登记编号") or ""))
            if row.get("证据类型") == "现场验收单"
        ]
        historical_image = historical[0].get("影像编号") if historical else entry.get("原验收影像")
        historical_signer = historical[0].get("签署人") if historical else entry.get("原验收签署人")
        if not entry.get("原验收影像"):
            return None, "原验收影像缺失，不能凭迟到补证结案"
        if str(historical_signer or "") != str(entry.get("原验收签署人") or ""):
            return None, (
                f"原验收签署人核对不一致：验收单记录 {entry.get('原验收签署人')}，"
                f"历史影像签署 {historical_signer}"
            )
        late_evidence = [
            row for row in review.evidence_for(str(entry.get("登记编号") or ""))
            if "迟到" in str(row.get("证据状态") or "") or row.get("证据类型") == "补充现场照片"
        ]
        evidence_rows = store.rows(review.EVIDENCE_MODULE)
        for evidence in evidence_rows:
            if evidence.get("验收单号") == entry.get("登记编号") and evidence.get("证据类型") == "现场验收单":
                evidence["是否已核对"] = "是"
                evidence["证据状态"] = "原验收证据（已核对，随本轮结案留档）"
        review.save_evidence(evidence_rows)
        rows = store.rows(review.RECEIPT_MODULE)
        for row in rows:
            if row.get("回执编号") == receipt.get("回执编号"):
                row["办理状态"] = review.STAGE_CLOSED
                row["status"] = review.STAGE_CLOSED
                row["pending"] = False
                row["结案确认人"] = actor_name
                row["结案时间"] = review.now_text()
                row["生效标记"] = "已结案（本轮为生效复核）"
                row["下一办理人"] = ""
                row["下一办理说明"] = "已办结"
                review.append_timeline(
                    row,
                    f"{actor_name} 核对已受理复核与确认权限，回查原验收日期 "
                    f"{entry.get('验收日期')}、办理人 {historical_signer}、影像 {historical_image}，准予结案",
                )
        review.save_receipts(rows)
        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["复核状态"] = review.REVIEW_CLOSED
        entry["结案结论"] = "已结案"
        entry["结案复核编号"] = receipt.get("回执编号", "")
        entry["结案确认人"] = actor_name
        entry["下一办理人"] = ""
        self._write_settlement(entry, receipt, actor_name, historical_image, historical_signer, late_evidence)
        message = f"结案核对通过，生效复核 {receipt.get('回执编号')}，原验收影像 {historical_image} 已留档"
        if late_evidence:
            message += f"，{len(late_evidence)} 张迟到补证仅作参考"
        return entry, message

    def _write_settlement(
        self, entry: dict[str, Any], receipt: dict[str, Any], actor: str,
        image: str | None, signer: str | None, late: list[dict[str, Any]],
    ) -> None:
        rows = store.rows(review.SETTLEMENT_MODULE)
        new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        rows.append({
            "id": new_id,
            "status": "已确认",
            "pending": False,
            "abnormal": False,
            "结案单号": f"SETT-{new_id:04d}",
            "整改单编号": entry.get("id"),
            "关联事件编号": entry.get("关联事件编号", ""),
            "生效复核编号": receipt.get("回执编号", ""),
            "原验收日期": entry.get("验收日期", ""),
            "原验收签署人": signer or "",
            "原验收影像": image or "",
            "迟到补证数": len(late),
            "结案结论": "准予结案",
            "结案确认人": actor,
            "登记编号": f"SETT-{new_id:04d}",
            "负责人": actor,
            "生效版本": "v1.0",
            "备注说明": "已核对已受理复核、确认权限与原验收历史影像",
        })
        review.save_settlements(rows)

    # ── 查询：手机端两份验收并排时指出可办结的一份 ──

    def verification_options(self, entry_id: int) -> list[dict[str, Any]] | None:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        receipts = review.receipts_for_rectify(entry_id)
        effective = review.effective_receipt(entry)
        # 原验收何时退出当前办理：被撤回信号撤过，或已有签回/结案的复核；仅受理未撤回时只是暂缓
        original_exited = any(
            row.get("撤回信号") or row.get("办理状态") in (review.STAGE_SIGNED, review.STAGE_CLOSED)
            for row in receipts
        ) or entry.get("status") == "已撤回"
        options: list[dict[str, Any]] = []
        if entry.get("验收日期"):
            if original_exited:
                verdict, hint = review.VERDICT_SUPERSEDED, "原验收已被复核信号退出当前办理，仅留档回查"
            elif receipts:
                verdict, hint = review.VERDICT_PENDING, "复核办理中，原验收暂不能作为结案依据"
            else:
                verdict, hint = review.VERDICT_ACTIVE, "复核申请前，原验收为唯一依据"
            options.append({
                "验收轮次": int(entry.get("验收轮次") or 1),
                "验收类型": "原验收",
                "验收日期": entry.get("验收日期", ""),
                "办理人": entry.get("原验收签署人") or entry.get("验收办理人", ""),
                "影像编号": entry.get("原验收影像", ""),
                "裁决": verdict,
                "说明": hint,
            })
        for receipt in receipts:
            stage = receipt.get("办理状态")
            active = (
                stage in (review.STAGE_SIGNED, review.STAGE_CLOSED)
                and entry.get("生效复核编号") == receipt.get("回执编号")
            )
            if active:
                verdict, hint = review.VERDICT_ACTIVE, f"回执 {receipt.get('回执编号')} 已签回，结案只看本轮"
                if stage == review.STAGE_CLOSED:
                    hint = f"回执 {receipt.get('回执编号')} 已结案，本轮为生效复核"
            elif stage in (review.STAGE_DRAFT, review.STAGE_ACCEPTED, review.STAGE_FIELD):
                verdict, hint = (
                    review.VERDICT_PENDING,
                    f"回执 {receipt.get('回执编号')} 处于「{stage}」，待签回后生效",
                )
            else:
                verdict, hint = (
                    review.VERDICT_SUPERSEDED,
                    f"回执 {receipt.get('回执编号')} 处于「{stage}」，不可办结",
                )
            options.append({
                "验收轮次": int(receipt.get("复核轮次") or 0),
                "验收类型": f"复核第{receipt.get('复核轮次')}轮",
                "验收日期": receipt.get("复核验收日期", ""),
                "办理人": receipt.get("签回人") or receipt.get("实地复核人", ""),
                "影像编号": receipt.get("复核验收影像", ""),
                "裁决": verdict,
                "说明": hint,
            })
        return options

    def get_review_receipt(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        history = review.receipts_for_rectify(entry_id)
        effective = review.effective_receipt(entry)
        pending = review.pending_receipt_for_rectify(entry_id)
        return {
            "rectify": entry,
            "receipts": [review.receipt_row(row) for row in history],
            "effective": review.receipt_row(effective) if effective else None,
            "pending": review.receipt_row(pending) if pending else None,
            "verification_options": self.verification_options(entry_id) or [],
            "evidence": review.evidence_for(str(entry.get("登记编号") or "")),
        }
