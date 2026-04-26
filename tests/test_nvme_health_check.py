import unittest

from nvme_health_check import classify, parse_dmesg, parse_smart_json


class NvmeHealthCheckTests(unittest.TestCase):
    def test_parse_healthy_smart_json(self):
        smart = parse_smart_json(
            {
                "critical_warning": 0,
                "temperature": 40,
                "avail_spare": 95,
                "spare_thresh": 10,
                "percent_used": 12,
                "media_errors": 0,
                "num_err_log_entries": 0,
            },
            "/dev/nvme0n1",
        )

        self.assertEqual(smart["status"], "HEALTHY")
        self.assertEqual(smart["temperature_status"], "NORMAL")
        self.assertEqual(smart["spare_status"], "OK")

    def test_parse_smart_warnings_and_classifier(self):
        smart = parse_smart_json(
            {
                "critical_warning": 3,
                "temperature": 90,
                "avail_spare": 5,
                "spare_thresh": 10,
                "percent_used": 101,
                "media_errors": 2,
                "num_err_log_entries": 4,
            },
            "/dev/nvme0n1",
        )

        issues = classify(smart, [])

        self.assertEqual(smart["status"], "END_OF_LIFE")
        self.assertGreaterEqual(len(issues), 5)
        self.assertTrue(any(issue["severity"] == "CRITICAL" for issue in issues))

    def test_parse_dmesg_storage_events(self):
        events = parse_dmesg(
            """
            [10.0] nvme nvme0: I/O 23 QID 1 timeout, disable controller
            [11.0] random unrelated line
            [12.0] nvme nvme0: controller reset
            """
        )

        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["category"], "NVME_TIMEOUT")
        self.assertEqual(events[0]["severity"], "CRITICAL")


if __name__ == "__main__":
    unittest.main()
