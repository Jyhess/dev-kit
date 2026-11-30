"""Tests of plugins/tracking-linear/scripts/linear_api.py against a fake Linear API."""

import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "tracking-linear" / "scripts"))
import linear_api  # noqa: E402

QUERY = "query($id: String!) { issue(id: $id) { id } }"


class TransportTest(unittest.TestCase):
    def test_key_from_the_environment(self):
        with mock.patch.dict(os.environ, {"LINEAR_API_KEY": "lin_api_test"}):
            self.assertEqual(linear_api.api_key(), "lin_api_test")

    def test_client_sends_the_key_and_reads_graphql_errors(self):
        sent = {}

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def urlopen(request, timeout):
            sent["auth"] = request.get_header("Authorization")
            return Response(b'{"errors": [{"message": "Entity not found"}]}')

        with mock.patch("urllib.request.urlopen", urlopen):
            with self.assertRaisesRegex(linear_api.LinearError, "Entity not found"):
                linear_api.client("lin_api_test")(QUERY, {"id": "ABC-1"})
        self.assertEqual(sent["auth"], "lin_api_test")



if __name__ == "__main__":
    unittest.main()
