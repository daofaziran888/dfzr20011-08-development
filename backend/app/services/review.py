"""复核领域公共规则。

复核办理回执是「误验能不能撤回、复看后能不能签回、能不能结案」的唯一凭据：

* 回执记录按下发时间排序，每一轮复核办理对应一张回执，不覆盖旧回执；
* 整改单上的复核信号带 ``signal_id``，只让对应那一轮退出当前办理，重复上报
  （客户端重放、断网重传）按同一信号号幂等处理；
* 结案只看 ``生效复核编号`` 指向的那一轮，历史签署与迟到补证都不参与。
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from app.store import store

RECEIPT_MODULE = "review_receipt"
EVIDENCE_MODULE = "verification_evidence"
SETTLEMENT_MODULE = "settlement_check"

# 回执办理阶段：现场验收被误验 → 申请复核 → 复核受理 → 实地复看 → 签回/退回 → 结案核对
STAGE_DRAFT = "待受理"
STAGE_ACCEPTED = "已受理"
STAGE_FIELD = "实地复核待签"
STAGE_SIGNED = "已签回"
STAGE_RETURNED = "已退回重办"
STAGE_CLOSED = "已结案核对"
STAGE_WITHDRAWN = "已撤回"

OPEN_STAGES = {STAGE_DRAFT, STAGE_ACCEPTED, STAGE_FIELD, STAGE_RETURNED, STAGE_SIGNED}

# 整改单上的复核状态（供手机端列表直接展示）
REVIEW_NONE = "未申请"
REVIEW_REQUESTED = "复核已申请"
REVIEW_ACCEPTED = "复核已受理"
REVIEW_FIELD = "第二轮实地复核"
REVIEW_SIGNED = "复核已签回"
REVIEW_WITHDRAWN = "误验已撤回"
REVIEW_CLOSED = "复核已结案"

# 验收轮次标签：手机端两份验收同时打开时据此区分“哪一份能办结”
VERDICT_ACTIVE = "生效验收（据以结案）"
VERDICT_SUPERSEDED = "已退出办理（不可结案）"
VERDICT_PENDING = "复核办理中（暂不可结案）"
VERDICT_HISTORICAL = "历史影像（不可结案）"


def now_text() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def signal_id_for(rectify_id: int, round_no: int, action: str) -> str:
    """同一整改单、同一轮次、同一动作只对应一个复核信号号。"""
    digest = hashlib.sha1(f"{rectify_id}:{round_no}:{action}".encode()).hexdigest()[:10]
    return f"RVW-{rectify_id}-{round_no}-{digest}"


def next_id(module: str) -> int:
    return max((int(row.get("id", 0)) for row in store.rows(module)), default=0) + 1


def find_rectify(rectify_id: int) -> dict[str, Any] | None:
    return store.find("rectify", rectify_id)


def find_event_by_no(event_no: str) -> dict[str, Any] | None:
    return next(
        (row for row in store.rows("pollution") if row.get("事件编号") == event_no),
        None,
    )


def receipts_for_rectify(rectify_id: int) -> list[dict[str, Any]]:
    """按轮次、下发时间升序返回某整改单的全部回执。"""
    rows = [
        row for row in store.rows(RECEIPT_MODULE)
        if int(row.get("整改单编号") or 0) == int(rectify_id)
    ]
    return sorted(rows, key=lambda row: (int(row.get("复核轮次") or 0), str(row.get("下发时间") or "")))


def latest_receipt(rectify_id: int) -> dict[str, Any] | None:
    rows = receipts_for_rectify(rectify_id)
    return rows[-1] if rows else None


def receipt_by_no(receipt_no: str) -> dict[str, Any] | None:
    return next(
        (row for row in store.rows(RECEIPT_MODULE) if row.get("回执编号") == receipt_no),
        None,
    )


def receipt_row(receipt: dict[str, Any]) -> dict[str, Any]:
    """回执本身即办理回执照录，返回完整字段副本。"""
    return dict(receipt)


def save_receipts(rows: list[dict[str, Any]]) -> None:
    store.save(RECEIPT_MODULE, rows)


def save_evidence(rows: list[dict[str, Any]]) -> None:
    store.save(EVIDENCE_MODULE, rows)


def save_settlements(rows: list[dict[str, Any]]) -> None:
    store.save(SETTLEMENT_MODULE, rows)


def pending_receipt_for_rectify(rectify_id: int) -> dict[str, Any] | None:
    """当前仍在办理中的回执（未结案、未撤回）。"""
    for row in reversed(receipts_for_rectify(rectify_id)):
        if row.get("办理状态") not in (STAGE_CLOSED, STAGE_WITHDRAWN):
            return row
    return None


def effective_receipt(rectify: dict[str, Any] | None) -> dict[str, Any] | None:
    """整改单上「生效复核编号」指向的那一轮回执，结案只看它。"""
    if not rectify:
        return None
    receipt_no = str(rectify.get("生效复核编号") or "")
    return receipt_by_no(receipt_no) if receipt_no else None


def evidence_for(rectify_no: str, *, round_no: int | None = None) -> list[dict[str, Any]]:
    """某验收单对应的证据，按签署/拍摄时间升序；可按复核轮次过滤。"""
    rows = [
        row for row in store.rows(EVIDENCE_MODULE)
        if row.get("验收单号") == rectify_no
        and (round_no is None or int(row.get("复核轮次") or 0) == round_no)
    ]
    return sorted(rows, key=lambda row: str(row.get("拍摄/签署时间") or ""))


def evidence_by_id(evidence_id: int) -> dict[str, Any] | None:
    return store.find(EVIDENCE_MODULE, evidence_id)


def append_timeline(record: dict[str, Any], text: str) -> None:
    """在回执上追加办理轨迹，保留全部历史。"""
    entry = f"{now_text()} {text}"
    record.setdefault("办理轨迹", []).append(entry)


def current_actor_default(owner: str | None) -> str:
    return str(owner or "值班员")


def withdraw_permission(actor: str, rectify: dict[str, Any], receipt: dict[str, Any] | None) -> tuple[bool, str]:
    """撤回误验的权限核对：谁签的原验收、谁受理的复核、谁被指派复看。

    * 复核请求刚提交、尚未受理确认时，责任单位可撤回此前点过的验收；
    * 复核受理后进入现场办理，只由本轮复核人或原验收签署人撤回；
    * 责任人一律以整改单上的责任单位 / 验收签署人为准，申请人不替代签署人。
    """
    signer = str(rectify.get("原验收签署人") or rectify.get("验收办理人") or "")
    unit = str(rectify.get("责任单位") or "")
    stage = str((receipt or {}).get("办理状态") or "")
    if receipt is not None and stage in (STAGE_ACCEPTED, STAGE_FIELD):
        reviewer = str(receipt.get("实地复核人") or receipt.get("受理人") or "")
        if actor and reviewer and actor == reviewer:
            return True, f"由本轮实地复核人 {actor} 撤回误验"
        if actor and actor == signer:
            return True, f"由原验收签署人 {actor} 撤回误验"
        if actor and actor == unit:
            return True, f"由责任单位 {actor} 撤回误验，复核人 {reviewer or '未指派'} 已知会"
        return False, (
            f"复核已受理进入现场办理，需复核人 {reviewer or '未指派'}、原签署人 "
            f"{signer or '未记录'} 或责任单位 {unit or '未记录'} 操作撤回"
        )
    if actor and actor in {signer, unit}:
        return True, f"撤回误验由 {actor} 发起，原签署人 {signer or '未记录'}"
    if actor and receipt is not None and actor == str(receipt.get("申请人") or ""):
        return True, f"复核申请尚未受理，申请人 {actor} 在责任单位授权下撤回误验"
    if actor and signer and actor != signer and actor != unit:
        return False, (
            f"撤回误验需原验收签署人 {signer} 或责任单位 {unit or '未记录'} 操作，"
            "申请人只登记复核请求"
        )
    return True, f"撤回误验由 {actor or signer or unit or '责任单位'} 发起，原签署人 {signer or '未记录'}"


def close_permission(actor: str, receipt: dict[str, Any] | None) -> tuple[bool, str]:
    if receipt is None:
        return False, "没有已受理的复核，无法核对结案权限"
    closer = str(receipt.get("结案确认人") or receipt.get("受理人") or "")
    if actor and closer and actor != closer:
        return False, f"结案确认需复核受理人 {closer} 操作，{actor} 无权直接结案"
    return True, f"结案权限已核对：{closer or '复核受理人'}"
