import os
import unittest
from unittest.mock import patch

from app import main


class FakeResponse:
    is_error = False
    content = b"{}"

    def json(self):
        return {"ok": True}


class FakeClient:
    def __init__(self, calls):
        self.calls = calls

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, headers, json):
        self.calls.append((url, headers, json))
        return FakeResponse()


def run_immediate(coroutine):
    # Fake HTTP client resolves immediately; no Windows event-loop socket is needed.
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("Unexpected asynchronous I/O in RPC routing test")


class LocalRPCTests(unittest.TestCase):
    def test_local_endpoint_uses_compatible_rpc_path(self):
        calls = []
        with patch.dict(os.environ, {"PERFECTA_RPC_URL": "http://127.0.0.1:8766/", "PERFECTA_RPC_KEY": "local-test"}), patch.object(main.httpx, "AsyncClient", return_value=FakeClient(calls)):
            self.assertEqual(run_immediate(main.rpc("api_identity", {"p_token": "example"})), {"ok": True})
        self.assertEqual(calls[0][0], "http://127.0.0.1:8766/rpc/api_identity")

    def test_default_endpoint_still_uses_supabase_path(self):
        calls = []
        with patch.dict(os.environ, {"SUPABASE_URL": "https://example.supabase.co", "SUPABASE_PUBLISHABLE_KEY": "public"}, clear=True), patch.object(main.httpx, "AsyncClient", return_value=FakeClient(calls)):
            run_immediate(main.rpc("api_identity", {}))
        self.assertEqual(calls[0][0], "https://example.supabase.co/rest/v1/rpc/api_identity")


if __name__ == "__main__":
    unittest.main()
