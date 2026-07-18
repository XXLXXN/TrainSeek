import json
import re
import unittest
from datetime import datetime
from unittest.mock import patch

import app as trainseek


def bootstrap_from(response):
    html = response.get_data(as_text=True)
    match = re.search(
        r'<script id="trainseek-bootstrap" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    if not match:
        raise AssertionError("React bootstrap payload was not rendered")
    return html, json.loads(match.group(1))


class ReactPageRoutesTest(unittest.TestCase):
    def setUp(self):
        trainseek.app.config.update(TESTING=True)
        self.client = trainseek.app.test_client()

    @patch.object(trainseek, "current_user", return_value=None)
    @patch.object(trainseek, "call_internal_tool")
    def test_home_uses_react_shell(self, call_internal_tool, _current_user):
        call_internal_tool.return_value = ({"dates": ["2026-07-17"]}, 200)

        html, bootstrap = bootstrap_from(self.client.get("/"))

        self.assertIn('id="root" data-react-page="home"', html)
        self.assertEqual(bootstrap["page"], "home")
        self.assertEqual(bootstrap["dates"], ["2026-07-17"])
        self.assertEqual(bootstrap["form"]["date"], "2026-07-17")

    @patch.object(trainseek, "build_pending_result_shell")
    @patch.object(trainseek, "current_user", return_value=None)
    @patch.object(trainseek, "call_internal_tool")
    def test_results_uses_react_shell(
        self,
        call_internal_tool,
        _current_user,
        build_pending_result_shell,
    ):
        call_internal_tool.return_value = ({"dates": ["2026-07-17"]}, 200)
        build_pending_result_shell.return_value = {
            "is_pending": True,
            "start_station_count": 0,
            "end_station_count": 0,
            "selected_start_station_count": 0,
            "selected_end_station_count": 0,
            "all_start_stations": [],
            "all_end_stations": [],
            "start_stations": [],
            "end_stations": [],
        }

        html, bootstrap = bootstrap_from(
            self.client.get("/results?start=上海&end=北京&date=2026-07-17")
        )

        self.assertIn('data-react-page="results"', html)
        self.assertEqual(bootstrap["page"], "results")
        self.assertTrue(bootstrap["autoloadResults"])
        self.assertIn("正在查询路线", bootstrap["dynamicHtml"])

    def test_auth_uses_react_shell(self):
        _, bootstrap = bootstrap_from(self.client.get("/register?next=/results"))

        self.assertEqual(bootstrap["page"], "auth")
        self.assertEqual(bootstrap["mode"], "register")
        self.assertEqual(bootstrap["nextUrl"], "/results")

    @patch.object(trainseek, "list_manage_users")
    @patch.object(trainseek, "current_user")
    def test_admin_data_is_json_serializable(self, current_user, list_manage_users):
        current_user.return_value = {"id": 1, "username": "admin", "role": "admin"}
        list_manage_users.return_value = [{
            "id": 1,
            "username": "admin",
            "role": "admin",
            "is_active": True,
            "created_at": datetime(2026, 7, 15, 10, 30),
            "last_login_at": None,
        }]

        _, bootstrap = bootstrap_from(self.client.get("/admin/users"))

        self.assertEqual(bootstrap["page"], "adminUsers")
        self.assertEqual(bootstrap["users"][0]["created_at"], "2026-07-15 10:30")
        self.assertEqual(bootstrap["users"][0]["toggle_url"], "/admin/users/1/toggle")


if __name__ == "__main__":
    unittest.main()
