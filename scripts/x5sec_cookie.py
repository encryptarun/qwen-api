#!/usr/bin/env python3
"""Solve Qwen's Aliyun Baxia slider and publish the x5sec cookie.

The Qwen web API protects ``/api/v2/chat/completions`` with a Baxia TMD
challenge.  A browser that passes the slider receives an ``x5sec`` clearance
cookie.  The Worker stores that cookie in KV and reuses it for upstream API
requests.

No Qwen account is required: the challenge is triggered anonymously.

Environment:
    QWEN_MINT_URL      Worker endpoint that accepts the cookie (required).
    QWEN_MINT_SECRET   Shared secret for POST /admin/x5sec (required).
    XFF                Client IP shown to the WAF (random public IPv4 by default).
    CHAT_ID            Chat id used for the probe request (random UUID by default).
"""

from __future__ import annotations

import json
import os
import random
import sys
import time
import uuid
from urllib.request import Request, urlopen

try:
    from camoufox.sync_api import Camoufox
except ImportError as error:  # pragma: no cover - only hit without dependencies
    raise SystemExit(
        "Camoufox is not installed. Run: pip install -r scripts/requirements.txt"
    ) from error

QWEN_ORIGIN = "https://chat.qwen.ai"
QWEN_MODEL = os.environ.get("QWEN_MODEL", "qwen3.7-plus")
QWEN_CLIENT_VERSION = os.environ.get("QWEN_CLIENT_VERSION", "0.3.50")
QWEN_BX_VERSION = os.environ.get("QWEN_BX_VERSION", "2.5.37")
PUBLIC_IP_FIRST_OCTETS = (
    11,
    23,
    45,
    77,
    84,
    89,
    93,
    95,
    104,
    109,
    141,
    151,
    176,
    185,
    194,
    203,
    212,
    217,
)


def log(*args: object) -> None:
    """Write a timestamped line to stderr so stdout stays clean."""
    print(f"[{time.strftime('%H:%M:%S')}]", *args, file=sys.stderr, flush=True)


def random_public_ip() -> str:
    """Return a random public IPv4 address for the X-Forwarded-For header."""
    first = random.choice(PUBLIC_IP_FIRST_OCTETS)
    return ".".join(
        str(part)
        for part in (first, random.randint(1, 254), random.randint(1, 254), random.randint(1, 254))
    )


def build_probe_body(chat_id: str) -> str:
    """Build the smallest completion request that triggers the WAF challenge."""
    return json.dumps(
        {
            "chat_id": chat_id,
            "chat_mode": "normal",
            "incremental_output": True,
            "messages": [
                {
                    "role": "user",
                    "content": "hi",
                    "chat_type": "t2t",
                    "extra": {},
                    "feature_config": {
                        "thinking_enabled": False,
                        "output_schema": "phase",
                    },
                    "sub_chat_type": "t2t",
                    "parent_id": None,
                }
            ],
            "model": QWEN_MODEL,
            "parent_id": None,
            "stream": True,
            "timestamp": int(time.time()),
            "version": QWEN_CLIENT_VERSION,
        }
    )


def solve(xff: str, chat_id: str) -> tuple[str, int]:
    """Run Camoufox, pass the slider, and return ``(x5sec, expires)``."""
    with Camoufox(
        headless="virtual" if sys.platform == "linux" else True,
        os=["windows"],
        locale=["en-US"],
        humanize=True,
        geoip=False,
        i_know_what_im_doing=True,
    ) as browser:
        context = browser.new_context()

        def add_xff(route) -> None:
            try:
                headers = dict(route.request.headers)
                headers["x-forwarded-for"] = xff
                route.continue_(headers=headers)
            except (TypeError, ValueError):
                route.continue_()

        context.route("**/*", add_xff)
        page = context.new_page()

        log("opening Qwen")
        page.goto(
            f"{QWEN_ORIGIN}/api/v2/models",
            wait_until="domcontentloaded",
            timeout=45_000,
        )
        page.wait_for_timeout(random.randint(600, 1_000))

        probe = page.evaluate(
            """async ({body, xff, chatId, clientVersion, bxVersion}) => {
                const response = await fetch(`/api/v2/chat/completions?chat_id=${chatId}`, {
                    method: 'POST',
                    headers: {
                        'Source': 'web',
                        'Version': clientVersion,
                        'Bx-v': bxVersion,
                        'X-Request-Id': crypto.randomUUID(),
                        'Content-Type': 'application/json',
                        'Accept': 'application/json, text/plain, */*',
                        'X-Forwarded-For': xff,
                    },
                    body,
                });
                const text = await response.text();
                let json = null;
                try { json = JSON.parse(text); } catch {}
                return {
                    status: response.status,
                    text: text.slice(0, 300),
                    url: json?.data?.url || null,
                };
            }""",
            {
                "body": build_probe_body(chat_id),
                "xff": xff,
                "chatId": chat_id,
                "clientVersion": QWEN_CLIENT_VERSION,
                "bxVersion": QWEN_BX_VERSION,
            },
        )
        log(
            "challenge",
            probe["status"],
            "url?",
            bool(probe["url"]),
            probe["text"][:120],
        )
        if not probe["url"]:
            raise RuntimeError("challenge response did not include a punish URL")

        log("solving slider")
        page.goto(probe["url"], wait_until="load", timeout=45_000)
        page.wait_for_selector("#nc_1_n1z", state="visible", timeout=20_000)
        page.wait_for_timeout(random.randint(900, 1_400))

        knob = page.locator("#nc_1_n1z").first.bounding_box()
        track = page.locator("#nc_1_n1t").first.bounding_box()
        if not knob or not track:
            raise RuntimeError("slider widget not found")

        center_x = knob["x"] + knob["width"] / 2
        center_y = knob["y"] + knob["height"] / 2
        span = track["width"] - knob["width"]
        start = (
            center_x - random.uniform(15, 30),
            center_y + random.uniform(8, 22),
        )
        overshoot = (
            center_x + span * random.uniform(1.02, 1.12),
            center_y + random.uniform(1, 3),
        )
        release = (center_x + span, center_y + random.uniform(-0.5, 0.5))

        page.mouse.move(*start)
        page.wait_for_timeout(random.randint(80, 200))
        page.mouse.move(center_x, center_y)
        page.wait_for_timeout(random.randint(80, 200))
        page.mouse.down()
        page.wait_for_timeout(random.randint(80, 200))
        page.mouse.move(*overshoot)
        page.mouse.move(*release)
        page.wait_for_timeout(random.randint(20, 80))
        page.mouse.up()
        page.wait_for_timeout(3_500)

        deadline = time.time() + 8
        while time.time() < deadline:
            cookie = next(
                (
                    item
                    for item in context.cookies()
                    if item["name"] == "x5sec" and item.get("value")
                ),
                None,
            )
            if cookie:
                expires = int(cookie.get("expires") or 0)
                if expires <= time.time():
                    expires = int(time.time() + 1_800)
                log("x5sec acquired", "length", len(cookie["value"]), "expires", expires)
                return cookie["value"], expires
            page.wait_for_timeout(250)

        raise RuntimeError("slider passed but no x5sec cookie was set")


def publish(x5sec: str, expires: int) -> None:
    """POST the cookie to the Worker."""
    mint_url = os.environ.get("QWEN_MINT_URL", "")
    mint_secret = os.environ.get("QWEN_MINT_SECRET", "")
    if not mint_url:
        raise RuntimeError("QWEN_MINT_URL is not set")
    if not mint_secret:
        raise RuntimeError("QWEN_MINT_SECRET is not set")

    payload = json.dumps({"x5sec": x5sec, "expires": expires}).encode()
    request = Request(
        mint_url,
        data=payload,
        method="POST",
        headers={
            "content-type": "application/json",
            "x-mint-secret": mint_secret,
        },
    )
    with urlopen(request, timeout=30) as response:
        body = response.read().decode()
        log("publish", response.status, body[:300])
        if response.status >= 300:
            raise RuntimeError(f"publish failed: {response.status} {body}")


def main() -> int:
    xff = os.environ.get("XFF") or random_public_ip()
    chat_id = os.environ.get("CHAT_ID") or str(uuid.uuid4())
    last_error: Exception | None = None

    for attempt in range(1, 4):
        try:
            log(f"attempt {attempt}/3", "xff", xff)
            x5sec, expires = solve(xff, chat_id)
            publish(x5sec, expires)
            log("done")
            return 0
        except (RuntimeError, OSError, KeyError, TypeError, ValueError) as error:
            last_error = error
            log(f"attempt {attempt} failed:", error)
            time.sleep(5 * attempt)

    raise SystemExit(f"all attempts failed: {last_error}")


if __name__ == "__main__":
    raise SystemExit(main())
