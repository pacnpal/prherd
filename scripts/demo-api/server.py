#!/usr/bin/env python3
"""A stand-in for GitHub's API that serves demo data, for screenshots and tests.

  python3 scripts/demo-api/server.py [--port N]    # prints its URL, then serves until stopped

Point prherd at it with PRHERD_API_URL (only honored for this machine) and any GH_TOKEN, and it
shows a populated window without touching GitHub. It answers only the requests prherd makes,
accepts every write (comment, merge, label) without doing anything, and logs each request to
$DEMO_API_LOG as "METHOD path" or "graphql <what>", so scripts/screenshots.sh can tell when polling
has settled.
"""
import hashlib
import http.server
import json
import os
import re
import sys
import threading
import time

BOT = {"login": "chatgpt-codex-connector[bot]", "id": 199175422}
PUSHED, AFTER = "2026-11-09T13:58:00Z", "2026-11-09T14:08:00Z"
RECEIPT = ("<!-- codex-review-receipt:v1 -->\n\nCodex Review: Didn't find any major issues.\n\n"
           "**Reviewed commit:** `{}`")

# repo -> [(number, title, author, verdict, extra)]; verdict drives the reactions and comments served.
REPOS = {
    "octo-org/storefront": [
        (214, "Checkout: remember the last shipping address", "mira-k", "thumb", {"queued": True}),
        (213, "Lazy-load product images below the fold", "lee-park", "eyes", {}),
        (211, "Bump actions/checkout from 4 to 5", "dependabot", "clean", {"queued": True, "bot": True}),
        (208, "Cart badge counts bundles once", "sam-ortiz", "conflict", {}),
    ],
    "octo-org/api": [
        (97, "Rate-limit the search endpoint per token", "lee-park", "none", {}),
        (95, "Migrate sessions to Redis 8", "mira-k", "hold", {}),
        (94, "Draft: OpenAPI 3.2 schema", "sam-ortiz", "none", {"draft": True}),
    ],
    "octo-org/docs": [
        (41, "Document webhook retries", "mira-k", "thumb", {}),
        (39, "Fix broken links in the quickstart", "dependabot", "failed", {"bot": True}),
    ],
}

# number -> (branch, minutes since it was last updated), for the PR column and the Age column.
BRANCHES = {
    214: ("feat/remember-address", 2), 213: ("perf/lazy-images", 6), 211: ("dependabot/checkout-5", 11),
    208: ("fix/cart-badge", 24), 97: ("feat/search-rate-limit", 38), 95: ("chore/redis-8", 52),
    94: ("docs/openapi-3-2", 190), 41: ("docs/webhook-retries", 9), 39: ("fix/quickstart-links", 1500),
}

# PRs to leave out of the open lists, as "211,41": they've merged. For seeing what prherd does when one does.
GONE = {int(number) for number in os.environ.get("DEMO_API_GONE", "").split(",") if number.strip()}


def sha(repo, number):
    """Stable across calls: the receipt has to name the same head the PR list does."""
    return hashlib.sha1(f"{repo}#{number}".encode()).hexdigest()


def find(repo, number):
    return next((p for p in REPOS.get(repo, ()) if p[0] == number), None)


def pr_node(repo, number, title, author, verdict, extra):
    branch, minutes = BRANCHES[number]
    return {
        "id": f"PR_{number}", "number": number, "title": title, "headRefOid": sha(repo, number),
        "headRefName": branch, "baseRefName": "main",
        "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - minutes * 60)),
        "mergeable": "CONFLICTING" if verdict == "conflict" else "MERGEABLE",
        "labels": {"nodes": [{"name": "do-not-merge"}] if verdict == "hold" else []},
        "autoMergeRequest": {"enabledAt": AFTER} if extra.get("queued") else None,
        "isDraft": bool(extra.get("draft")),
        "author": {"login": author, "__typename": "Bot" if extra.get("bot") else "User"},
    }


def graphql(query, variables):
    """(what to log it as, the data to answer with)."""
    repo = f"{variables.get('owner')}/{variables.get('name')}"
    if "pullRequests(" in query:
        nodes = [pr_node(repo, *pr) for pr in REPOS.get(repo, ()) if pr[0] not in GONE]
        return "list", {"repository": {"pullRequests": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                                                         "nodes": nodes}}}
    if "viewerPermission" in query:  # the docs repo is someone else's to merge
        return "can merge", {"repository": {"viewerPermission": "READ" if repo.endswith("/docs") else "ADMIN"}}
    if query.startswith("mutation"):
        return re.search(r"\{(\w+)\(", query)[1], {}
    number = variables.get("number")
    pr = find(repo, number)
    if "mergedAt" in query:  # a number that isn't in the demo's open list left it by merging
        merged = pr is None or number in GONE
        return "pr state", {"repository": {"pullRequest": {
            "state": "MERGED" if merged else "OPEN", "mergedAt": AFTER if merged else None, "number": number,
            "title": pr[1] if pr else "A pull request merged earlier"}}}
    node = pr_node(repo, *pr) if pr else {"id": f"PR_{number}", "mergeable": "MERGEABLE", "headRefOid": "0" * 40,
                                          "headRefName": "x", "baseRefName": "main"}
    if "mergeStateStatus" in query:
        return "merge state", {"repository": {"pullRequest": {
            "id": node["id"], "state": "OPEN", "mergeStateStatus": "BLOCKED", "baseRefName": "main",
            "isInMergeQueue": False, "isMergeQueueEnabled": False}}}
    return "update state", {"repository": {"pullRequest": dict(node, headRepositoryOwner={"login": repo.split("/")[0]})}}


def rest(method, path):
    """(status, body, extra headers) for a REST request."""
    if path == "user":
        return 200, {"login": "demo", "id": 42}, {"X-OAuth-Scopes": "repo, workflow"}
    if m := re.fullmatch(r"repos/([^/]+/[^/]+)", path):
        return 200, {"html_url": f"https://github.com/{m[1]}", "full_name": m[1]}, {}
    if method != "GET":
        return 200, {"merged": True, "message": "Pull Request successfully merged"} if path.endswith("/merge") else {}, {}
    if path.endswith("/check-suites"):
        return 200, {"total_count": 1, "check_suites": [{"created_at": PUSHED}]}, {}
    if "/compare/" in path:
        return 200, {"behind_by": 1}, {}
    m = re.fullmatch(r"repos/([^/]+/[^/]+)/issues/(\d+)/([a-z]+)", path)
    if not m:
        return 404, {"message": "Not Found"}, {}
    repo, number, what = m[1], int(m[2]), m[3]
    verdict = (find(repo, number) or (0, "", "", "none"))[3]
    if what == "reactions":
        if verdict == "failed":
            return 502, {"message": "Bad Gateway"}, {}
        content = {"thumb": "+1", "eyes": "eyes"}.get(verdict)
        return 200, [{"user": BOT, "content": content, "created_at": AFTER}] if content else [], {}
    if what == "comments" and verdict == "clean":
        return 200, [{"user": BOT, "body": RECEIPT.format(sha(repo, number)[:10]), "created_at": AFTER}], {}
    if what == "labels":
        return 200, [{"name": "do-not-merge"}] if verdict == "hold" else [], {}
    return 200, [], {}


class Handler(http.server.BaseHTTPRequestHandler):
    def answer(self):
        path = self.path.split("?")[0].lstrip("/")
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if path == "graphql":
            request = json.loads(body or b"{}")
            what, data = graphql(request.get("query", ""), request.get("variables") or {})
            status, payload, headers, logged = 200, {"data": data}, {}, f"graphql {what}"
        else:
            status, payload, headers = rest(self.command, path)
            logged = f"{self.command} {path}"
        with open(os.environ.get("DEMO_API_LOG", os.devnull), "a") as log:
            log.write(logged + "\n")
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = answer

    def log_message(self, *args):  # the log file says what was asked; stderr stays quiet
        pass


def serve(port=0):
    """Start serving on 127.0.0.1 in a thread. Returns the server; its URL is server.url."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 0
    server = serve(port)
    print(server.url, flush=True)
    threading.Event().wait()
