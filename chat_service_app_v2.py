"""
chat_service_app.py (updated)
Now supports POST /itemlines to update itemlines from a browser or script.
"""

import argparse
import asyncio
import json
import logging
import signal
import socket
import sys
import threading
import time
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Dict, Tuple
import requests
import stripe

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s")
logger = logging.getLogger("chat_service_app")

# -------------------------
# DEPTH 1: ServiceRunner (Base)
# -------------------------
class ServiceRunner:
    def __init__(self, name: str = "Service"):
        self.name = name
        self._tasks = []
        self._loop = None

    async def start(self):
        logger.info("Service %s starting...", self.name)

    async def stop(self):
        logger.info("Service %s stopping...", self.name)
        for t in list(self._tasks):
            t.cancel()

    def add_task(self, task: asyncio.Task):
        self._tasks.append(task)

# -------------------------
# DEPTH 2: Async Chat Server/Client (Parallel Concurrent)
# -------------------------
class AsyncChatServer:
    def __init__(self, host="127.0.0.1", port=12345):
        self.host = host
        self.port = port
        self.server = None
        self.clients: Dict[asyncio.StreamWriter, Tuple[str, str]] = {}
        self._lock = asyncio.Lock()

    async def start(self):
        self.server = await asyncio.start_server(self.handle_client, self.host, self.port)
        addr = ", ".join(str(s.getsockname()) for s in self.server.sockets or [])
        logger.info("Chat server started on %s", addr)

    async def stop(self):
        logger.info("Stopping chat server")
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        async with self._lock:
            for w in list(self.clients.keys()):
                try:
                    w.close()
                    await w.wait_closed()
                except Exception:
                    pass
            self.clients.clear()

    async def broadcast(self, message: str, exclude=None):
        async with self._lock:
            for writer in list(self.clients.keys()):
                if writer is exclude:
                    continue
                try:
                    writer.write(message.encode() + b"\n")
                    await writer.drain()
                except Exception:
                    await self._remove_client(writer)

    async def _remove_client(self, writer):
        async with self._lock:
            self.clients.pop(writer, None)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def handle_client(self, reader, writer):
        peer = writer.get_extra_info("peername")
        name = None
        try:
            name_bytes = await reader.readline()
            if not name_bytes:
                return
            name = name_bytes.decode().strip() or str(peer)
            async with self._lock:
                self.clients[writer] = (name, str(peer))
            logger.info("%s connected: %s", name, peer)
            await self.broadcast(f"[SYSTEM] {name} joined.", exclude=writer)

            while True:
                line = await reader.readline()
                if not line:
                    break
                text = line.decode().rstrip("\n")
                logger.info("<%s> %s", name, text)
                await self.broadcast(f"<{name}> {text}", exclude=writer)
        finally:
            await self._remove_client(writer)
            await self.broadcast(f"[SYSTEM] {name or peer} left.")

class AsyncChatClient:
    def __init__(self, host="127.0.0.1", port=12345, name="Guest"):
        self.host = host
        self.port = port
        self.name = name
        self.reader = None
        self.writer = None

    async def connect(self):
        self.reader, self.writer = await asyncio.open_connection(self.host, self.port)
        self.writer.write((self.name + "\n").encode())
        await self.writer.drain()
        asyncio.create_task(self._receiver_loop())

    async def _receiver_loop(self):
        try:
            while True:
                line = await self.reader.readline()
                if not line:
                    break
                print(line.decode().rstrip())
        except asyncio.CancelledError:
            pass

    async def send(self, text):
        self.writer.write((text + "\n").encode())
        await self.writer.drain()

# -------------------------
# DEPTH 3: User I/O (Console)
# -------------------------
class ConsoleIO:
    def __init__(self, client: AsyncChatClient):
        self.client = client
        self._loop = asyncio.get_event_loop()

    async def start(self):
        while True:
            text = await self._loop.run_in_executor(None, sys.stdin.readline)
            if not text:
                break
            text = text.strip()
            if text.lower() in {"/quit", "/exit"}:
                break
            await self.client.send(text)

# -------------------------
# MERCHANT / CUSTOMER DAEMONS
# -------------------------
itemlines = []
WEBHOOK_SECRET = "whsec_123456..."

class LegacyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/itemlines":
            self.send_response(200)
            self.send_header("Content-type", "text/plain")
            self.end_headers()
            if not itemlines:
                self.wfile.write(b"<custom>No items yet</custom>\n")
            else:
                for t in itemlines:
                    self.wfile.write(f"<custom>{t}</custom>\n".encode())
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path == "/itemlines":
            length = int(self.headers.get('Content-Length', 0))
            payload = self.rfile.read(length)
            try:
                data = json.loads(payload)
                if "line_items" in data and isinstance(data["line_items"], list):
                    itemlines.clear()
                    itemlines.extend(data["line_items"])
                    logger.info("[A] Updated itemlines via POST: %s", itemlines)
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"OK")
                else:
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(b"Missing 'line_items'")
            except json.JSONDecodeError:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Invalid JSON")
        else:
            self.send_response(404)
            self.end_headers()

class StripeWebhookHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        global itemlines
        content_length = int(self.headers['Content-Length'])
        payload = self.rfile.read(content_length)
        sig_header = self.headers.get('Stripe-Signature')
        try:
            event = stripe.Webhook.construct_event(payload, sig_header, WEBHOOK_SECRET)
        except stripe.error.SignatureVerificationError:
            self.send_response(400)
            self.end_headers()
            return
        if event['type'] == 'payment_intent.succeeded':
            pi = event['data']['object']
            itemlines[:] = generate_itemlines(pi)
            notify_customer_daemon(pi)
        self.send_response(200)
        self.end_headers()

def generate_itemlines(payment_intent):
    new_items = [
        f"{payment_intent['id']} Item A x1 {payment_intent['amount']/100:.2f}",
        f"{payment_intent['id']} Item B x2 {(payment_intent['amount']/100)*2:.2f}",
    ]
    logger.info("[MERCHANT] Updated itemlines: %s", new_items)
    return new_items

def notify_customer_daemon(payment_intent):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.connect(("127.0.0.1", 6000))
            s.sendall(json.dumps(payment_intent).encode())
        except ConnectionRefusedError:
            logger.warning("Customer daemon not running.")

def run_http_server(host="0.0.0.0", port=8443):
    server = HTTPServer((host, port), LegacyHandler)
    logger.info("[A] Legacy server at http://%s:%s/itemlines", host, port)
    server.serve_forever()

def run_webhook_server():
    server = HTTPServer(('0.0.0.0', 5000), StripeWebhookHandler)
    logger.info("[MERCHANT] Listening on port 5000 for Stripe events...")
    server.serve_forever()

def run_customer_daemon():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 6000))
        s.listen(1)
        logger.info("[CUSTOMER] Waiting for payment events...")
        while True:
            conn, _ = s.accept()
            with conn:
                data = conn.recv(4096)
                if data:
                    pi = json.loads(data.decode())
                    logger.info("[CUSTOMER] Payment success: %s", pi['id'])
                    time.sleep(1)
                    try:
                        r = requests.get("http://127.0.0.1:8443/itemlines", timeout=3)
                        items = extract_strings_recursive(r.text, "custom")
                        logger.info("[B] Parsed items: %s", items)
                    except Exception as e:
                        logger.error("[B] Error fetching from merchant: %s", e)

def extract_strings_recursive(test_str, tag):
    start_idx = test_str.find("<" + tag + ">");
    if start_idx == -1:
        return []
    end_idx = test_str.find("</" + tag + ">", start_idx)
    res = [test_str[start_idx+len(tag)+2:end_idx]]
    res += extract_strings_recursive(test_str[end_idx+len(tag)+3:], tag)
    return res

# -------------------------
# CLI Entrypoint
# -------------------------
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--client", action="store_true")
    parser.add_argument("--merchant", action="store_true")
    parser.add_argument("--customer", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=12345)
    parser.add_argument("--name", default="Guest")
    args = parser.parse_args()

    if args.serve:
        asyncio.run(AsyncChatServer(args.host, args.port).start())
    elif args.client:
        asyncio.run(run_client_console(args.host, args.port, args.name))
    elif args.merchant:
        threading.Thread(target=run_http_server, daemon=True).start()
        run_webhook_server()
    elif args.customer:
        run_customer_daemon()

async def run_client_console(host, port, name):
    client = AsyncChatClient(host, port, name)
    await client.connect()
    console = ConsoleIO(client)
    await console.start()

if __name__ == "__main__":
    main()
