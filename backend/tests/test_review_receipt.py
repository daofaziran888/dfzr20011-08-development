"""误验复核链路测试：复核回执、撤回信号、历史证据与结案核对。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def reset_store(suffix: str) -> Path:
    path = Path(tempfile.mktemp(suffix=f"_{suffix}.sqlite3"))
    path.unlink(missing_ok=True)
    os.environ["WORKBENCH_DB"] = str(path)
    import app.store as sm
    sm.store.path = path
    sm.store.__init__()
    return path


from app.services import review
from app.services.pollution import PollutionService
from app.services.rectify import RectifyService
from app.store import store

Q17_RECTIFY = 2


class ReviewReceiptBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._db_path = reset_store(cls.__name__)
        cls.rectify = RectifyService()
        cls.pollution = PollutionService()

    @classmethod
    def tearDownClass(cls):
        Path(cls._db_path).unlink(missing_ok=True)


class TestReviewReceiptLifecycle(ReviewReceiptBase):
    """值班员提交复核请求后，另一人从手机撤回误验并补拍。"""

    def test_01_request_creates_receipt_without_touching_original_evidence(self):
        entry, message = self.rectify.run_action(
            Q17_RECTIFY, "申请复核", actor="值班员", reviewer="李监测"
        )
        self.assertIsNotNone(entry, message)
        receipt = review.latest_receipt(Q17_RECTIFY)
        self.assertEqual(receipt["办理状态"], review.STAGE_DRAFT)
        self.assertEqual(receipt["原验收日期"], "2026-10-30")
        self.assertEqual(receipt["原验收影像"], "PHOT-0002")
        # 迟到的补证照片不能冒充原验收证据
        original = review.evidence_by_id(1)
        self.assertEqual(original["拍摄/签署时间"], "2026-10-30 09:20:00")
        self.assertEqual(original["影像编号"], "PHOT-0002")
        late = review.evidence_by_id(2)
        self.assertIn("迟到", late["证据状态"])

    def test_02_responsible_unit_withdraws_wrong_verification(self):
        entry, message = self.rectify.run_action(
            Q17_RECTIFY, "撤回误验", actor="市海事局", signal_id="SIG-Q17-R1",
            evidence_image="PHOT-0004", evidence_date="2026-12-01",
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["status"], "已撤回")
        self.assertEqual(entry["复核状态"], review.REVIEW_WITHDRAWN)
        withdrawn = review.receipt_by_no("REVW-0002-01")
        self.assertEqual(withdrawn["撤回信号"], "SIG-Q17-R1")
        # 原验收的日期、办理者、影像仍可回查
        self.assertEqual(entry["验收日期"], "2026-10-30")
        self.assertEqual(entry["原验收签署人"], "王河长")
        self.assertEqual(entry["原验收影像"], "PHOT-0002")

    def test_03_second_field_review_waits_for_signature(self):
        follow_up = review.receipt_by_no("REVW-0002-02")
        self.assertIsNotNone(follow_up)
        self.assertEqual(follow_up["办理状态"], review.STAGE_FIELD)
        self.assertEqual(follow_up["前置回执"], "REVW-0002-01")
        self.assertEqual(follow_up["下一办理人"], "李监测")

    def test_04_replayed_signal_only_exits_its_own_verification(self):
        before = [(row["回执编号"], row["办理状态"]) for row in review.receipts_for_rectify(Q17_RECTIFY)]
        entry, message = self.rectify.run_action(
            Q17_RECTIFY, "撤回误验", actor="市海事局", signal_id="SIG-Q17-R1"
        )
        self.assertIsNotNone(entry, message)
        self.assertIn("重放", message)
        after = [(row["回执编号"], row["办理状态"]) for row in review.receipts_for_rectify(Q17_RECTIFY)]
        self.assertEqual(before, after)

    def test_05_late_photo_stays_with_withdrawn_round(self):
        late = review.evidence_by_id(2)
        self.assertEqual(late["复核轮次"], 1)
        self.assertIn("不能作为下一轮已看证据", late["证据状态"])

    def test_06_settlement_blocked_until_review_signed(self):
        entry, message = self.rectify.run_action(Q17_RECTIFY, "结案确认", actor="李监测")
        self.assertIsNone(entry)
        self.assertIn("签回", message)

    def test_07_sign_back_then_close(self):
        entry, message = self.rectify.run_action(
            Q17_RECTIFY, "复核签回", actor="李监测",
            result="油膜已清理，岸线恢复", evidence_image="PHOT-0004",
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["生效复核编号"], "REVW-0002-02")
        entry, message = self.rectify.run_action(Q17_RECTIFY, "结案确认", actor="李监测")
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["结案结论"], "已结案")
        settlement = self.pollution.settlement_status(2)
        self.assertEqual(settlement["结案结论"], "已结案")
        self.assertEqual(settlement["整改单"][0]["生效复核"]["回执编号"], "REVW-0002-02")

    def test_08_original_verification_cannot_be_closed_on(self):
        options = self.rectify.verification_options(Q17_RECTIFY)
        original = next(row for row in options if row["验收类型"] == "原验收")
        self.assertEqual(original["裁决"], review.VERDICT_SUPERSEDED)
        effective = next(row for row in options if row["裁决"] == review.VERDICT_ACTIVE)
        self.assertEqual(effective["办理人"], "李监测")
        self.assertEqual(effective["影像编号"], "PHOT-0004")


class TestReceiverClosePermission(ReviewReceiptBase):
    """结案前先查已受理复核与确认权限，非受理人不能直接结案。"""

    def test_01_request_and_accept(self):
        self.rectify.run_action(Q17_RECTIFY, "申请复核", actor="值班员", reviewer="李监测")
        entry, message = self.rectify.run_action(
            Q17_RECTIFY, "复核签回", actor="李监测", evidence_image="PHOT-0004"
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["生效复核编号"], "REVW-0002-01")

    def test_02_non_receiver_cannot_close(self):
        entry, message = self.rectify.run_action(Q17_RECTIFY, "结案确认", actor="值班员")
        self.assertIsNone(entry)
        self.assertIn("无权", message)

    def test_03_receiver_closes_and_checks_signer(self):
        entry, message = self.rectify.run_action(Q17_RECTIFY, "结案确认", actor="李监测")
        self.assertIsNotNone(entry, message)
        self.assertIn("PHOT-0002", message)
        settlement = store.rows(review.SETTLEMENT_MODULE)
        self.assertEqual(settlement[-1]["原验收签署人"], "王河长")
        self.assertEqual(settlement[-1]["生效复核编号"], "REVW-0002-01")
        self.assertEqual(settlement[-1]["迟到补证数"], 1)


class TestEvidenceCannotBeFaked(ReviewReceiptBase):
    """补拍照片不能替代原验收影像：原影像缺失时拒绝结案。"""

    def test_01_remove_original_image(self):
        with store.edit("rectify"):
            row = store.find("rectify", Q17_RECTIFY)
            row["原验收影像"] = ""
            row["验收影像"] = ""

    def test_02_close_rejected(self):
        self.rectify.run_action(Q17_RECTIFY, "申请复核", actor="值班员", reviewer="李监测")
        self.rectify.run_action(Q17_RECTIFY, "复核签回", actor="李监测")
        entry, message = self.rectify.run_action(Q17_RECTIFY, "结案确认", actor="李监测")
        self.assertIsNone(entry)
        self.assertIn("原验收影像", message)


class TestPendingAssignees(ReviewReceiptBase):
    """误撤或补证后仍能找到下一办理人。"""

    def test_01_withdraw_assigns_next_handler(self):
        self.rectify.run_action(Q17_RECTIFY, "申请复核", actor="值班员", reviewer="李监测")
        entry, message = self.rectify.run_action(
            Q17_RECTIFY, "撤回误验", actor="市海事局", signal_id="SIG-Q17-R2"
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["下一办理人"], "李监测")
        pending = [
            row for row in store.rows(review.RECEIPT_MODULE)
            if row.get("办理状态") not in ("已结案", "已撤回")
        ]
        self.assertTrue(any(row["下一办理人"] == "李监测" for row in pending))


if __name__ == "__main__":
    unittest.main()
