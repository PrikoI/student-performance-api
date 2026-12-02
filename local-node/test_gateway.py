import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography import x509

import gateway
import init_cert


class GatewayTests(unittest.TestCase):
    def test_certificate_is_for_exact_lan_address(self):
        with tempfile.TemporaryDirectory() as directory:
            path = init_cert.create_certificate("192.168.1.20", directory)
            cert = x509.load_pem_x509_certificate(path.read_bytes())
            self.assertEqual(str(cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)[0]), "192.168.1.20")
            self.assertTrue((Path(directory) / "server.key").exists())

    def test_gateway_rejects_missing_key_before_forwarding(self):
        handler = object.__new__(gateway.Handler)
        handler.path = "/rpc/api_identity"
        handler.headers = {}
        handler.rfile = io.BytesIO(b"{}")
        with patch.dict(os.environ, {"PERFECTA_NODE_API_KEY": "a" * 40}), patch.object(handler, "respond") as respond, patch.object(gateway.http.client, "HTTPConnection") as upstream:
            handler.do_POST()
            respond.assert_called_once_with(401, {"error": "Unauthorized"})
            upstream.assert_not_called()

    def test_gateway_rejects_non_rpc_path(self):
        handler = object.__new__(gateway.Handler)
        handler.path = "/accounts"
        handler.headers = {"apikey": "a" * 40}
        with patch.dict(os.environ, {"PERFECTA_NODE_API_KEY": "a" * 40}), patch.object(handler, "respond") as respond:
            handler.do_POST()
            respond.assert_called_once_with(404, {"error": "Not found"})

    def test_gateway_forwards_authorized_rpc(self):
        handler = object.__new__(gateway.Handler)
        handler.path = "/rpc/api_identity"
        handler.headers = {"apikey": "a" * 40, "Content-Length": "2"}
        handler.rfile = io.BytesIO(b"{}")
        handler.wfile = io.BytesIO()
        with patch.dict(os.environ, {"PERFECTA_NODE_API_KEY": "a" * 40}), patch.object(handler, "send_response") as status, patch.object(handler, "send_header"), patch.object(handler, "end_headers"), patch.object(gateway.http.client, "HTTPConnection") as factory:
            connection = factory.return_value
            connection.getresponse.return_value.status = 200
            connection.getresponse.return_value.read.return_value = b'{"ok":true}'
            handler.do_POST()
            connection.request.assert_called_once_with("POST", "/rpc/api_identity", body=b"{}", headers={"Content-Type": "application/json"})
            status.assert_called_once_with(200)
            self.assertEqual(handler.wfile.getvalue(), b'{"ok":true}')


if __name__ == "__main__":
    unittest.main()
