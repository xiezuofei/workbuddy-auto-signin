import contextlib
import io
import unittest
from unittest.mock import patch

import copy_cloud_secret


class CopyCloudSecretTests(unittest.TestCase):
    def setUp(self):
        self.session = {"auth": {"accessToken": "test-secret-value"},
                        "account": {"uid": "test-user-value"}}

    def test_copies_only_requested_secret_to_clipboard_without_output(self):
        for choice, value in (("token", "test-secret-value"), ("uid", "test-user-value")):
            with self.subTest(choice=choice):
                out = io.StringIO()
                with patch.object(copy_cloud_secret.sys, "platform", "darwin"), \
                        patch.object(copy_cloud_secret.signin, "find_auth_file", return_value=("mock-file", [])), \
                        patch.object(copy_cloud_secret.signin, "load_session_retry", return_value=self.session), \
                        patch.object(copy_cloud_secret.signin, "resolve_session", return_value=self.session), \
                        patch.object(copy_cloud_secret.subprocess, "run") as clipboard, \
                        contextlib.redirect_stdout(out):
                    self.assertEqual(copy_cloud_secret.main([choice]), 0)
                self.assertEqual(clipboard.call_args.kwargs["input"], value.encode())
                self.assertNotIn(value, out.getvalue())

    def test_clipboard_failure_does_not_output_exception(self):
        out = io.StringIO()
        with patch.object(copy_cloud_secret.sys, "platform", "darwin"), \
                patch.object(copy_cloud_secret.subprocess, "run", side_effect=RuntimeError("test-secret-value")), \
                contextlib.redirect_stdout(out):
            self.assertEqual(copy_cloud_secret.main(["clear"]), 1)
        self.assertNotIn("test-secret-value", out.getvalue())

    def test_wrong_platform_does_not_read_credentials(self):
        with patch.object(copy_cloud_secret.sys, "platform", "linux"), \
                patch.object(copy_cloud_secret.signin, "find_auth_file") as find, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(copy_cloud_secret.main(["token"]), 2)
        find.assert_not_called()


if __name__ == "__main__":
    unittest.main()
