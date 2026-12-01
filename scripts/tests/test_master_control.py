import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import master_control  # noqa: E402


class TestMasterControlContainers(unittest.TestCase):
    def test_audit_containers_detects_crash_loop_and_orphans(self):
        auditor = master_control.MasterControlAuditor.__new__(master_control.MasterControlAuditor)
        auditor.report = master_control.AuditReport()
        auditor.api_key = None

        fake_containers = [
            {
                "Name": "/sonarr",
                "RestartCount": 0,
                "State": {"Status": "running", "Restarting": False, "ExitCode": 0, "Health": {}},
                "Config": {"Labels": {"com.docker.compose.project.config_files": "/tmp/compose.yml"}},
            },
            {
                "Name": "/copyparty",
                "RestartCount": 1100,
                "State": {"Status": "restarting", "Restarting": True, "ExitCode": 0, "Health": {}},
                "Config": {"Labels": {"com.docker.compose.project.config_files": "/nonexistent/phase-2/docker-compose.yml"}},
            },
            {
                "Name": "/mystery-app",
                "RestartCount": 0,
                "State": {"Status": "running", "Restarting": False, "ExitCode": 0, "Health": {}},
                "Config": {"Labels": {}},
            },
        ]

        with patch.object(auditor, "_inspect_all_containers", return_value=fake_containers), \
             patch.object(auditor, "_parse_compose_containers", return_value={"sonarr"}), \
             patch.object(auditor, "_audit_docker_disk"):
            auditor.audit_containers()

        self.assertEqual(auditor.report.status, "CRITICAL")
        titles = {f.title: f for f in auditor.report.findings}
        self.assertIn("Unhealthy or Crash-Looping Containers", titles)
        self.assertIn("copyparty", titles["Unhealthy or Crash-Looping Containers"].details)
        self.assertIn("Orphaned / Unmanaged Running Containers", titles)
        orphan_details = titles["Orphaned / Unmanaged Running Containers"].details
        self.assertIn("copyparty (compose file missing)", orphan_details)
        self.assertIn("mystery-app (no compose project label)", orphan_details)
        self.assertNotIn("sonarr", orphan_details)

    def test_audit_containers_healthy(self):
        auditor = master_control.MasterControlAuditor.__new__(master_control.MasterControlAuditor)
        auditor.report = master_control.AuditReport()
        auditor.api_key = None

        fake_containers = [
            {
                "Name": "/jellyfin",
                "RestartCount": 0,
                "State": {"Status": "running", "Restarting": False, "ExitCode": 0, "Health": {"Status": "healthy"}},
                "Config": {"Labels": {"com.docker.compose.project.config_files": "/tmp/compose.yml"}},
            },
        ]

        with patch.object(auditor, "_inspect_all_containers", return_value=fake_containers), \
             patch.object(auditor, "_parse_compose_containers", return_value={"jellyfin"}), \
             patch.object(auditor, "_audit_docker_disk"):
            auditor.audit_containers()

        self.assertEqual(auditor.report.status, "HEALTHY")
        self.assertEqual(len(auditor.report.findings), 1)
        self.assertEqual(auditor.report.findings[0].level, "OK")


if __name__ == "__main__":
    unittest.main()
