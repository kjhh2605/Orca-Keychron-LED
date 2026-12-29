from pathlib import Path
import runpy
import unittest


describe = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/check-led.command"))["describe"]


class ConnectionCheckTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            "updated_at": 100, "transport": "host_writes_accepted_unverified",
            "last_host_write_at": 98, "snapshot": {
                "captured_at": 99, "supported": True, "slots": [
                    {"index": 1, "state_name": "waiting", "label": "private", "id": "secret"},
                    {"index": 2, "state_name": "empty", "id": None},
                ],
            },
        }

    def test_no_private_labels_and_no_claim_of_device_receipt(self):
        result = describe(self.data, 101, False, "")
        self.assertEqual(result[0], "F1 질문·승인 대기")
        self.assertIn("Bluetooth 수신 여부", result[-1])
        self.assertNotIn("secret", str(result))
        self.assertNotIn("private", str(result))

    def test_outdated_status_does_not_claim_success(self):
        self.assertNotIn("F1", str(describe(self.data, 120, False, "")))
        self.data["last_host_write_at"] = 80
        self.assertIn("전송 대기", describe(self.data, 101, False, "")[-1])
        self.data["transport"] = "stopped"
        self.assertNotIn("F1", str(describe(self.data, 101, False, "")))

    def test_secure_input_and_retry_are_distinct(self):
        self.data.update(transport="disconnected_or_error", error="IOKit error 0xe00002e2")
        blocked = describe(self.data, 100, True, "Example")
        self.assertIn("Example", blocked[0])
        self.assertIn("보안 입력", blocked[-1])
        self.assertIn("자동 재전송", describe(self.data, 100, False, "")[-1])
        self.data["error"] = "missing device"
        self.assertIn("연결·권한 확인", describe(self.data, 100, True, "Example")[-1])
