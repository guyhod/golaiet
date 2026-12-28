"""An agent's side of the pairing, as an example that runs: Python 3.9 or later, nothing to install.

    python3 pair_agent.py https://<the agents' name> <what the agent calls itself>
    python3 pair_agent.py https://<the agents' name> <name> "A question for Golaiet"

The first time it shows a code and waits for the approval. The tokens are kept in ~/.golaiet, a file for
each address and name that only this user can read, and later runs renew them by themselves. Linux and macOS. Protocol: docs/ops/AGENTS.md."""
import fcntl
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

FOLDER = Path(os.environ.get("GOLAIET_TOKENS", Path.home() / ".golaiet"))
# Cloudflare turns away Python's own User-Agent.
AGENT = {"User-Agent": "golaiet-agent/1"}


def post(url, body, headers):
    """(status, the JSON that came back)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, body, {**AGENT, **headers}), timeout=30) as answer:
            return answer.status, json.loads(answer.read() or b"{}")
    except urllib.error.HTTPError as refusal:
        text = refusal.read()
        try:
            return refusal.code, json.loads(text)
        except ValueError:
            return refusal.code, {"error": text[:200].decode("utf-8", "replace")}


def form(url, **fields):
    return post(url, urllib.parse.urlencode(fields).encode(), {"Content-Type": "application/x-www-form-urlencoded"})


def file_of(base, name):
    return FOLDER / f"{urllib.parse.quote(base, safe='')}--{name}.json"


def keep(kept, tokens):
    tokens["renew_at"] = time.time() + tokens["expires_in"] - 60
    fresh = kept.with_suffix(".new")
    fresh.unlink(missing_ok=True)
    with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        json.dump(tokens, file)
    fresh.replace(kept)
    return tokens


def pair(base, name, kept):
    status, asked = form(f"{base}/oauth/device_authorization", client_id=name, scope="read")
    if status != 200:
        sys.exit(f"No code was given: {asked}")
    print(f"Open {asked['verification_uri']} and type {asked['user_code']}", flush=True)
    wait, until = asked["interval"], time.time() + asked["expires_in"]
    while time.time() < until:
        time.sleep(wait)
        status, answer = form(f"{base}/oauth/token", client_id=name, device_code=asked["device_code"],
                              grant_type="urn:ietf:params:oauth:grant-type:device_code")
        if status == 200:
            return keep(kept, answer)
        if answer.get("error") == "slow_down":
            wait += 5
        elif answer.get("error") != "authorization_pending":
            sys.exit(f"Not connected: {answer}")
    sys.exit("The code ran out.")


def connected(base, name):
    kept = file_of(base, name)
    FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
    # One run at a time: a refresh token sent twice looks like a stolen one, and ends the connection.
    with open(kept.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return tokens_for(base, name, kept)


def tokens_for(base, name, kept):
    if not kept.exists():
        return pair(base, name, kept)
    tokens = json.loads(kept.read_text())
    if time.time() < tokens["renew_at"]:
        return tokens
    status, answer = form(f"{base}/oauth/token", grant_type="refresh_token", refresh_token=tokens["refresh_token"])
    if status == 200:
        return keep(kept, answer)
    if answer.get("error") == "invalid_grant":
        return pair(base, name, kept)
    sys.exit(f"The token was not renewed: {answer}")


def mcp(base, tokens, method, **params):
    status, answer = post(f"{base}/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(), {
        "Authorization": f"Bearer {tokens['access_token']}", "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream"})
    if status == 401:
        sys.exit(f"{method} was refused (401): this agent was disconnected. To pair again, delete its file in {FOLDER}.")
    if status != 200 or "result" not in answer:
        sys.exit(f"{method} was refused ({status}): {answer}")
    return answer["result"]


def tool(base, tokens, name, **arguments):
    result = mcp(base, tokens, "tools/call", name=name, arguments=arguments)
    if result.get("isError"):
        sys.exit(f"{name}: {result['content'][0]['text']}")
    return json.loads(result["content"][0]["text"])


def main():
    base, name = sys.argv[1].rstrip("/"), sys.argv[2]
    tokens = connected(base, name)
    hello = mcp(base, tokens, "initialize", protocolVersion="2025-06-18", capabilities={},
                clientInfo={"name": name, "version": "1"})
    print("Connected to", hello["serverInfo"]["name"])
    print("Tools:", ", ".join(sorted(listed["name"] for listed in mcp(base, tokens, "tools/list")["tools"])))
    if len(sys.argv) > 3:
        sent = tool(base, tokens, "send_message", text=sys.argv[3])
        for _ in range(20):
            waits = tool(base, tokens, "read_messages")
            for message in waits["messages"]:
                print(message["text"])
            if any(message["answers_message_id"] == sent["message_id"] for message in waits["messages"]):
                return
            time.sleep(15)
        print("No answer yet: read_messages will bring it.")


if __name__ == "__main__":
    main()
