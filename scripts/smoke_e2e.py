"""End-to-end smoke test against a running stack (docker compose up).

Signs up, creates a workspace, uploads a PDF, and polls until the worker has
taken it through every pipeline stage. Also checks that the refresh cookie
works and that a second user cannot see the document. Standard library only,
so it runs on a bare CI runner:

    python scripts/smoke_e2e.py --api http://localhost:8000
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Any


def minimal_pdf(text: str) -> bytes:
    """A small but valid one-page PDF, with a correct cross-reference table."""
    content = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Title ({text}) >>".encode(),
    ]
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R /Info 6 0 R >>\n" % (len(objects) + 1)
    out += b"startxref\n%d\n%%%%EOF\n" % xref
    return bytes(out)


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.token: str | None = None
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def call(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        raw: bytes | None = None,
        content_type: str = "application/json",
    ) -> tuple[int, Any]:
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        request = urllib.request.Request(f"{self.base}{path}", data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", content_type)
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        try:
            with self.opener.open(request, timeout=30) as response:
                payload = response.read()
                return response.status, json.loads(payload) if payload else None
        except urllib.error.HTTPError as error:
            payload = error.read()
            return error.code, json.loads(payload) if payload else None

    def signup(self, email: str) -> dict[str, Any]:
        status, body = self.call(
            "POST", "/auth/signup", {"email": email, "password": "smoke-test-password"}
        )
        expect(status == 201, f"signup → {status} {body}")
        self.token = body["access_token"]
        return body

    def upload(self, workspace_id: str, filename: str, data: bytes) -> tuple[int, Any]:
        boundary = uuid.uuid4().hex
        multipart = (
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                "Content-Type: application/pdf\r\n\r\n"
            ).encode()
            + data
            + f"\r\n--{boundary}--\r\n".encode()
        )
        return self.call(
            "POST",
            f"/workspaces/{workspace_id}/documents",
            raw=multipart,
            content_type=f"multipart/form-data; boundary={boundary}",
        )


def expect(condition: bool, message: str) -> None:
    if not condition:
        print(f"FAIL: {message}", file=sys.stderr)
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()

    run = uuid.uuid4().hex[:8]
    alice = Client(args.api)
    alice.signup(f"smoke-{run}@example.com")
    print("signed up")

    status, body = alice.call("POST", "/auth/refresh")
    expect(status == 200 and body["access_token"], f"refresh → {status} {body}")
    alice.token = body["access_token"]
    print("refreshed session from cookie")

    status, workspace = alice.call("POST", "/workspaces", {"name": f"Smoke {run}"})
    expect(status == 201, f"create workspace → {status} {workspace}")

    pdf = minimal_pdf(f"Smoke Test {run}")
    status, doc = alice.upload(workspace["id"], "smoke.pdf", pdf)
    expect(status == 201, f"upload → {status} {doc}")
    expect(doc["num_pages"] == 1, f"page count: {doc}")
    print(f"uploaded document {doc['id']}")

    status, dup = alice.upload(workspace["id"], "again.pdf", pdf)
    expect(status == 200 and dup["duplicate"] and dup["id"] == doc["id"], f"dedupe: {dup}")
    print("duplicate upload deduplicated")

    url = f"/workspaces/{workspace['id']}/documents/{doc['id']}"
    deadline = time.monotonic() + args.timeout
    seen: list[str] = []
    while True:
        status, current = alice.call("GET", url)
        expect(status == 200, f"poll → {status} {current}")
        if not seen or seen[-1] != current["status"]:
            seen.append(current["status"])
            print(f"  status: {current['status']}")
        if current["status"] in ("indexed", "failed"):
            break
        expect(time.monotonic() < deadline, f"timed out; statuses seen: {seen}")
        time.sleep(0.5)

    expect(current["status"] == "indexed", f"pipeline failed: {current['error']}")
    expect(
        [s["status"] for s in current["stages"]] == ["succeeded"] * 4,
        f"stages: {current['stages']}",
    )
    print("pipeline reached indexed")

    mallory = Client(args.api)
    mallory.signup(f"smoke-other-{run}@example.com")
    status, _ = mallory.call("GET", url)
    expect(status == 404, f"another user saw the document: {status}")
    status, listed = mallory.call("GET", "/workspaces")
    expect(status == 200 and listed == [], f"another user's workspaces: {listed}")
    print("isolation holds")
    print("OK")


if __name__ == "__main__":
    main()
