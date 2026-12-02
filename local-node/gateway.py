"""TLS and API-key gateway for a Perfecta node on a trusted LAN."""

import argparse
import hmac
import http.client
import ipaddress
import json
import os
import re
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RPC_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")
MAX_BODY = 131072


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, payload):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        expected = os.environ.get("PERFECTA_NODE_API_KEY", "")
        supplied = self.headers.get("apikey", "")
        return len(expected) >= 32 and hmac.compare_digest(supplied, expected)

    def do_GET(self):
        if not self.authorized():
            return self.respond(401, {"error": "Unauthorized"})
        if self.path != "/health":
            return self.respond(404, {"error": "Not found"})
        try:
            connection = http.client.HTTPConnection("127.0.0.1", 8766, timeout=3)
            connection.request("GET", "/")
            response = connection.getresponse()
            response.read()
            connection.close()
            return self.respond(200 if response.status < 500 else 503, {"ready": response.status < 500})
        except OSError:
            return self.respond(503, {"ready": False})

    def do_POST(self):
        if not self.authorized():
            return self.respond(401, {"error": "Unauthorized"})
        if not self.path.startswith("/rpc/") or not RPC_NAME.fullmatch(self.path[5:]):
            return self.respond(404, {"error": "Not found"})
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            return self.respond(413, {"error": "Invalid request size"})
        body = self.rfile.read(length)
        try:
            json.loads(body)
        except (ValueError, UnicodeDecodeError):
            return self.respond(400, {"error": "Invalid JSON"})
        try:
            connection = http.client.HTTPConnection("127.0.0.1", 8766, timeout=25)
            connection.request("POST", self.path, body=body, headers={"Content-Type": "application/json"})
            response = connection.getresponse()
            data = response.read(MAX_BODY * 4 + 1)
            connection.close()
            if len(data) > MAX_BODY * 4:
                return self.respond(502, {"error": "Upstream response too large"})
            self.send_response(response.status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            self.respond(503, {"error": "Local database API unavailable"})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="127.0.0.1", help="Laptop's LAN IPv4 address, or 127.0.0.1")
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    address = ipaddress.ip_address(args.bind)
    if address.version != 4 or not (address.is_private or address.is_loopback) or address.is_unspecified:
        parser.error("Bind to a specific private IPv4 address, never the public internet")
    if len(os.environ.get("PERFECTA_NODE_API_KEY", "")) < 32:
        parser.error("PERFECTA_NODE_API_KEY must be at least 32 characters")
    cert = ROOT / "server.crt"
    key = ROOT / "server.key"
    if not cert.is_file() or not key.is_file():
        parser.error("Generate server.crt and server.key for this LAN address first")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile=cert, keyfile=key)
    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    print(f"Perfecta node gateway listening on https://{args.bind}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
