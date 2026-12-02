import contextlib
import io
import json
import os
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

import cloud_signin
import signin


def credentials():
    return {"WORKBUDDY_ACCESS_TOKEN": "synthetic-access-token",
            "WORKBUDDY_UID": "synthetic-user-id",
            "WORKBUDDY_ENTERPRISE_ID": "synthetic-enterprise",
            "WORKBUDDY_DOMAIN": "www.workbuddy.cn"}


class CloudSigninTests(unittest.TestCase):
    def setUp(self):
        signin._sensitive_values.clear()
        self.addCleanup(signin._sensitive_values.clear)

    def test_status_uses_only_read_only_endpoint(self):
        calls = []

        def request(url, headers, method="GET", payload=None, timeout=30):
            calls.append((url, headers, method))
            return 200, {"today_checked_in": False, "private": "should not be logged"}

        with patch.object(cloud_signin, "make_request", return_value=request):
            code, out = cloud_signin.run("status", credentials())
        self.assertEqual(code, 0)
        self.assertEqual(out["result"], "STATUS_OK")
        self.assertEqual(out["http"], 200)
        self.assertNotIn("private", json.dumps(out))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "https://copilot.tencent.com/v2/billing/meter/checkin-activity-status")
        self.assertEqual(calls[0][2], "POST")
        self.assertEqual(calls[0][1]["Authorization"], "Bearer synthetic-access-token")

    def test_auto_reuses_checkin_and_growth_and_propagates_failure(self):
        calls = []

        def request(url, headers, method="GET", payload=None, timeout=30):
            calls.append(url.rsplit("/", 1)[-1])
            if calls[-1] == "daily-checkin":
                return 200, {"credit": 100}
            return 200, {"today_checked_in": False}

        growth = {"result": "ERROR", "report": "成长中心失败", "credits_gained": 0}
        with patch.object(cloud_signin, "make_request", return_value=request), \
                patch.object(signin, "run_growth", return_value=(1, growth)) as run_growth:
            code, out = cloud_signin.run("auto", credentials())
        self.assertEqual(code, 1)
        self.assertEqual(out["result"], "CLAIMED")
        self.assertEqual(out["growth_result"], "ERROR")
        self.assertEqual(out["credits_gained"], 100)
        self.assertTrue(out["needs_attention"])
        self.assertEqual(calls, ["checkin-activity-status", "daily-checkin", "checkin-activity-status"])
        run_growth.assert_called_once()

    def test_rejected_auth_stops_before_growth_and_claim(self):
        calls = []

        def rejected(url, headers, **kwargs):
            calls.append(url)
            return 401, {"msg": "expired"}

        with patch.object(cloud_signin, "make_request", return_value=rejected), \
                patch.object(signin, "run_growth") as growth:
            code, out = cloud_signin.run("auto", credentials())
        self.assertEqual(code, 1)
        self.assertEqual(out["result"], "AUTH_REJECTED")
        self.assertEqual(len(calls), 1)
        growth.assert_not_called()

    def test_invalid_or_encrypted_token_and_domain_fail_before_network(self):
        for change in ({"WORKBUDDY_ACCESS_TOKEN": ""},
                       {"WORKBUDDY_ACCESS_TOKEN": '{"$wbEncrypted":1}'},
                       {"WORKBUDDY_UID": "uid\ninjected"},
                       {"WORKBUDDY_DOMAIN": "evil.example"},
                       {"WORKBUDDY_EDITION": "unknown"}):
            with self.subTest(change=change):
                with patch.object(cloud_signin, "make_request") as make_request:
                    with self.assertRaises(cloud_signin.CloudConfigError):
                        cloud_signin.run("auto", dict(credentials(), **change))
                make_request.assert_not_called()

    def test_ai_edition_uses_its_own_endpoint(self):
        env = dict(credentials(), WORKBUDDY_EDITION="ai", WORKBUDDY_DOMAIN="www.workbuddy.ai")
        session, endpoint = cloud_signin.load_cloud_session(env)
        self.assertEqual(endpoint, "https://www.workbuddy.ai")
        self.assertEqual(signin.build_headers(session)["X-Domain"], "www.workbuddy.ai")
        with self.assertRaises(cloud_signin.CloudConfigError):
            cloud_signin.load_cloud_session(dict(env, WORKBUDDY_DOMAIN="www.workbuddy.cn"))

    def test_transport_blocks_other_hosts_ports_and_redirects(self):
        class Opener:
            def __init__(self):
                self.calls = []

            def open(self, req, timeout):
                self.calls.append(req.full_url)
                raise urllib.error.HTTPError(req.full_url, 302, "redirect",
                                             {"Location": "https://evil.example/"}, io.BytesIO(b""))

        opener = Opener()
        with patch("cloud_signin.urllib.request.build_opener", return_value=opener):
            request = cloud_signin.make_request("https://copilot.tencent.com")
        for url in ("https://evil.example/", "http://copilot.tencent.com/",
                    "https://copilot.tencent.com:444/", "https://copilot.tencent.com@evil.example/"):
            self.assertEqual(request(url, {})[0], signin.CODE_NO_NETWORK)
        self.assertEqual(opener.calls, [])
        code, _ = request("https://copilot.tencent.com/test", {"Authorization": "Bearer token"})
        self.assertEqual(code, 302)
        self.assertEqual(len(opener.calls), 1)
        handler = cloud_signin.NoRedirect()
        req = urllib.request.Request("https://copilot.tencent.com/")
        self.assertIsNone(handler.redirect_request(req, None, 302, "", {}, "https://evil.example/"))

    def test_redaction_and_failure_notification_use_no_credentials(self):
        env = dict(credentials(), WORKBUDDY_SERVERCHAN_SENDKEY="synthetic-send-key")
        output = io.StringIO()

        def failed(mode, environ):
            cloud_signin.load_cloud_session(environ)
            return 1, {"result": "ERROR", "needs_attention": True,
                       "report": " ".join((environ["WORKBUDDY_ACCESS_TOKEN"],
                                           environ["WORKBUDDY_UID"],
                                           environ["WORKBUDDY_ENTERPRISE_ID"],
                                           environ["WORKBUDDY_SERVERCHAN_SENDKEY"]))}

        with patch.dict(os.environ, env, clear=True), patch.object(cloud_signin, "run", side_effect=failed), \
                patch.object(signin, "_serverchan_notify", return_value=None) as notify, \
                contextlib.redirect_stdout(output):
            code = cloud_signin.main(["auto"])
        self.assertEqual(code, 1)
        for value in (env["WORKBUDDY_ACCESS_TOKEN"], env["WORKBUDDY_UID"],
                      env["WORKBUDDY_ENTERPRISE_ID"], env["WORKBUDDY_SERVERCHAN_SENDKEY"]):
            self.assertNotIn(value, output.getvalue())
            self.assertNotIn(value, notify.call_args.args[0])
        self.assertEqual(json.loads(output.getvalue())["result"], "ERROR")

    def test_unexpected_exception_does_not_leak_message(self):
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(cloud_signin, "run", side_effect=RuntimeError("secret-from-exception")), \
                contextlib.redirect_stdout(output):
            self.assertEqual(cloud_signin.main(["auto"]), 2)
        self.assertNotIn("secret-from-exception", output.getvalue())
        self.assertTrue(json.loads(output.getvalue())["needs_attention"])

    def test_short_sensitive_values_cannot_corrupt_json(self):
        env = {"WORKBUDDY_ACCESS_TOKEN": "a", "WORKBUDDY_UID": "1"}
        output = io.StringIO()

        def request(url, headers, method="GET", payload=None, timeout=30):
            return 200, {"today_checked_in": True}

        with patch.dict(os.environ, env, clear=True), \
                patch.object(cloud_signin, "make_request", return_value=request), \
                contextlib.redirect_stdout(output):
            self.assertEqual(cloud_signin.main(["status"]), 0)
        parsed = json.loads(output.getvalue())
        self.assertFalse(parsed["needs_attention"])
        self.assertIn("result", parsed)


if __name__ == "__main__":
    unittest.main()
