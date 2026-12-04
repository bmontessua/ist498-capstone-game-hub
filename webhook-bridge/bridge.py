import hashlib
import hmac
import json
import os
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer

WEBHOOK_SECRET = os.environ["PLAYMORE_WEBHOOK_SECRET"].encode()
DISCOURSE_URL = os.environ.get("DISCOURSE_URL", "https://forum.bryanmontes.com").rstrip("/")
DISCOURSE_API_KEY = os.environ["DISCOURSE_API_KEY"]
DISCOURSE_USERNAME = os.environ.get("DISCOURSE_USERNAME", "Game_Announcer")
DISCOURSE_CATEGORY_ID = int(os.environ.get("DISCOURSE_CATEGORY_ID", "9"))
PLAYMORE_URL = os.environ.get("PLAYMORE_URL", "https://play.bryanmontes.com").rstrip("/")


def fetch_game_details(game_id: str) -> dict:
    for path in (f"/api/games/{game_id}", f"/api/v1/games/{game_id}"):
        try:
            req = urllib.request.Request(f"{PLAYMORE_URL}{path}", headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode())
                    return data.get("game", data) if isinstance(data, dict) else {}
        except Exception:
            continue
    return {}


def post_to_discourse(title: str, raw: str) -> tuple[int, str]:
    payload = json.dumps({
        "title": title,
        "raw": raw,
        "category": DISCOURSE_CATEGORY_ID,
    }).encode()
    req = urllib.request.Request(
        f"{DISCOURSE_URL}/posts.json",
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Api-Key": DISCOURSE_API_KEY,
            "Api-Username": DISCOURSE_USERNAME,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


class WebhookHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)

        sig_header = self.headers.get("X-PlayMore-Signature", "")
        expected = "sha256=" + hmac.new(WEBHOOK_SECRET, body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig_header, expected):
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"invalid signature")
            return

        event_data = json.loads(body.decode())
        if event_data.get("event") != "game.published":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ignored event")
            return

        payload = event_data.get("payload", {})
        game_id = str(payload.get("game_id", ""))
        title = payload.get("title") or "Untitled Game"

        details = fetch_game_details(game_id) if game_id else {}
        description = (details.get("description") or details.get("summary") or "").strip()
        slug = details.get("slug")
        game_link = f"{PLAYMORE_URL}/games/{slug}" if slug else PLAYMORE_URL

        topic_title = f"New Game Released: {title}"
        lines = [f"**{title}** is now live on GBoro Arcade!", ""]
        if description:
            lines.extend([description, ""])
        lines.append(f"**Play now:** {game_link}")

        status, resp_body = post_to_discourse(topic_title, "\n".join(lines))
        print(f"Published '{title}' -> Discourse HTTP {status}", flush=True)

        self.send_response(200 if 200 <= status < 300 else 502)
        self.end_headers()
        self.wfile.write(resp_body.encode())

    def log_message(self, fmt, *args):
        print(f"[webhook-bridge] {args[0]}", flush=True)


if __name__ == "__main__":
    server = HTTPServer(("0.0.0.0", 9000), WebhookHandler)
    print("Webhook bridge listening on :9000", flush=True)
    server.serve_forever()
