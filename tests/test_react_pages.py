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

    def test_hot_cities_prefer_city_station_and_capitalize_pinyin(self):
        class Cursor:
            def execute(self, query, params):
                self.query = query
                self.params = params

            def fetchall(self):
                return [
                    {"city_name": "上海", "station_pinyin": "shanghai"},
                    {"city_name": "北京", "station_pinyin": "beijing"},
                ]

        cursor = Cursor()
        cities = trainseek.get_hot_station_cities(cursor)

        self.assertIn("ROW_NUMBER() OVER", cursor.query)
        self.assertIn("city_rank = 1", cursor.query)
        self.assertEqual(cities[0], {"city_name": "北京", "station_pinyin": "Beijing"})
        self.assertEqual(cities[1], {"city_name": "上海", "station_pinyin": "Shanghai"})

    @patch.object(trainseek, "current_user", return_value=None)
    @patch.object(trainseek, "call_internal_tool")
    def test_results_uses_react_shell(
        self,
        call_internal_tool,
        _current_user,
    ):
        call_internal_tool.return_value = ({"dates": ["2026-07-17"]}, 200)
        html, bootstrap = bootstrap_from(
            self.client.get("/results?start=上海&end=北京&date=2026-07-17")
        )

        self.assertIn('data-react-page="results"', html)
        self.assertEqual(bootstrap["page"], "results")
        self.assertTrue(bootstrap["autoloadResults"])
        self.assertNotIn("dynamicHtml", bootstrap)
        self.assertNotIn("stationControlsHtml", bootstrap)

    @patch.object(trainseek, "store_search_cache", return_value="search-123")
    @patch.object(trainseek, "current_user", return_value=None)
    @patch.object(trainseek, "perform_search")
    def test_search_api_returns_cached_json_routes(self, perform_search, _current_user, _cache):
        perform_search.return_value = ({
            "routes": [{"total_text": "2小时"}],
            "_all_routes": [{"total_text": "2小时"}],
            "returned_count": 1,
            "has_more": False,
        }, 200)

        response = self.client.get("/api/search?start=上海&end=北京&date=2026-07-17")
        payload = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["search_id"], "search-123")
        self.assertEqual(payload["routes"][0]["total_text"], "2小时")
        self.assertNotIn("_all_routes", payload)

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
