#!/usr/bin/env python3
"""multi-google-calendar-gmail-mcp — Gmail and Calendar across many accounts.

The differentiator: one server, many Google accounts. Each account is
connected once via `python server.py connect <alias>` (opens a browser,
you click Allow) and its key is stored in tokens/<alias>.json. Every tool
takes an `account` — an alias like "work" — or "all" to fan out across
every connected account.

Complements apple-suite-mcp: that one reads what the Mac's apps already
see (no setup, local); this one speaks Google's APIs directly (real
labels, batch operations, drafts, invites with attendees, works even when
the Mac is asleep).

Setup: see SETUP.md (one-time Google Cloud credentials), then:
    uv run python server.py connect work
    uv run python server.py check
"""

import base64
import json
import sys
import threading
from datetime import datetime
from email.mime.text import MIMEText
from pathlib import Path

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("multi-google")

BASE = Path(__file__).resolve().parent
CRED_FILE = BASE / "credentials.json"
TOKENS_DIR = BASE / "tokens"
CONFIG_PATH = BASE / "config.json"


def load_config() -> dict:
    """Optional scoping config: {"accounts": [aliases tools may use],
    "disabled_tools": [tool names to unregister]}. Missing file or empty
    list = everything allowed. See config.example.json."""
    if not CONFIG_PATH.exists():
        return {}
    try:
        cfg = json.loads(CONFIG_PATH.read_text())
    except json.JSONDecodeError as e:
        raise RuntimeError(f"config.json is not valid JSON: {e}")
    if not isinstance(cfg, dict):
        raise RuntimeError("config.json must contain a JSON object")
    unknown = set(cfg) - {"accounts", "disabled_tools"}
    if unknown:
        raise RuntimeError(f"config.json has unknown keys: {sorted(unknown)}")
    return cfg


CONFIG = load_config()


def alias_allowed(alias: str) -> bool:
    wanted = {a.lower() for a in (CONFIG.get("accounts") or [])}
    return not wanted or alias.lower() in wanted


def tool(fn):
    """Register an MCP tool unless config.json disables it by name."""
    disabled = {t.lower() for t in (CONFIG.get("disabled_tools") or [])}
    if fn.__name__.lower() in disabled:
        return fn
    return mcp.tool()(fn)

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/calendar",
]

_services_lock = threading.Lock()
_services: dict = {}


# ---------------------------------------------------------------------------
# Auth plumbing
# ---------------------------------------------------------------------------

def _token_path(alias: str) -> Path:
    safe = "".join(c for c in alias.lower() if c.isalnum() or c in "-_")
    if not safe:
        raise ValueError(f"Invalid account alias '{alias}'")
    return TOKENS_DIR / f"{safe}.json"


def connected_accounts() -> dict:
    """alias -> email for every connected account."""
    out = {}
    if TOKENS_DIR.is_dir():
        for p in sorted(TOKENS_DIR.glob("*.json")):
            try:
                out[p.stem] = json.loads(p.read_text()).get("email", "?")
            except Exception:
                out[p.stem] = "? (unreadable token file)"
    return out


def _creds(alias: str):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    path = _token_path(alias)
    if not path.exists():
        known = ", ".join(connected_accounts()) or "none yet"
        raise ValueError(
            f"No account connected as '{alias}' (connected: {known}). "
            f"Run: uv run python server.py connect {alias}"
        )
    data = json.loads(path.read_text())
    creds = Credentials.from_authorized_user_info(data["token"], SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        data["token"] = json.loads(creds.to_json())
        path.write_text(json.dumps(data, indent=2))
    return creds


def _service(alias: str, api: str, version: str):
    from googleapiclient.discovery import build
    key = (alias, api)
    with _services_lock:
        if key not in _services:
            _services[key] = build(api, version, credentials=_creds(alias),
                                   cache_discovery=False)
        return _services[key]


def _gmail(alias):
    return _service(alias, "gmail", "v1")


def _calendar(alias):
    return _service(alias, "calendar", "v3")


def _resolve(account: str) -> list[str]:
    """Turn an account arg into a list of aliases. Accepts an alias, an
    email address, or "all"/None for every connected (and allowed) account."""
    accounts = {a: e for a, e in connected_accounts().items()
                if alias_allowed(a)}
    if not accounts:
        raise ValueError("No Google accounts connected yet (or all are "
                         "excluded by config.json). See SETUP.md, then: "
                         "uv run python server.py connect <alias>")
    if account is None or account == "all":
        return list(accounts)
    if account.lower() in accounts:
        return [account.lower()]
    for alias, email in accounts.items():
        if email.lower() == account.lower():
            return [alias]
    if account.lower() in connected_accounts():
        raise ValueError(f"Account '{account}' is not in the accounts "
                         "allowlist (config.json) — it is invisible to "
                         "this server")
    raise ValueError(f"Unknown account '{account}'. "
                     f"Connected: {json.dumps(accounts)}")


def connect(alias: str):
    """CLI: run the browser OAuth flow for one account and store its token."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    if not CRED_FILE.exists():
        sys.exit(f"Missing {CRED_FILE}.\nFollow SETUP.md to create the "
                 "Google Cloud OAuth client and download credentials.json "
                 "into this folder first.")
    TOKENS_DIR.mkdir(exist_ok=True)
    flow = InstalledAppFlow.from_client_secrets_file(str(CRED_FILE), SCOPES)
    print(f"\nA browser window will open — sign in as the account you want "
          f"to connect as '{alias}' and click Allow.\n")
    creds = flow.run_local_server(port=0)
    profile = build("gmail", "v1", credentials=creds,
                    cache_discovery=False).users().getProfile(userId="me").execute()
    email = profile["emailAddress"]
    _token_path(alias).write_text(json.dumps(
        {"email": email, "token": json.loads(creds.to_json())}, indent=2))
    print(f"Connected '{alias}' -> {email}")
    print(f"All connected accounts: {json.dumps(connected_accounts(), indent=2)}")


def disconnect(alias: str):
    """CLI: remove one account's stored key."""
    path = _token_path(alias)
    if not path.exists():
        sys.exit(f"No account connected as '{alias}'. "
                 f"Connected: {json.dumps(connected_accounts())}")
    email = connected_accounts().get(path.stem, "?")
    path.unlink()
    print(f"Disconnected '{alias}' ({email}) — its key is deleted.")
    print("To also revoke the app's access entirely, visit "
          "https://myaccount.google.com/permissions while signed in as "
          "that account.")
    print(f"Remaining: {json.dumps(connected_accounts(), indent=2)}")


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _headers(msg: dict) -> dict:
    return {h["name"].lower(): h["value"]
            for h in msg.get("payload", {}).get("headers", [])}


def _label_maps(alias: str) -> tuple[dict, dict]:
    labels = _gmail(alias).users().labels().list(userId="me").execute()["labels"]
    by_name = {l["name"].lower(): l["id"] for l in labels}
    by_id = {l["id"]: l["name"] for l in labels}
    return by_name, by_id


def _rfc3339(s: str, what: str) -> str:
    try:
        dt = datetime.fromisoformat(s)
    except (ValueError, TypeError):
        raise ValueError(f'Invalid {what} "{s}" — use ISO format like '
                         '"2026-07-20" or "2026-07-20T15:00"')
    return dt.astimezone().isoformat()


def _mime(to, subject, body, cc):
    m = MIMEText(body)
    m["to"] = ", ".join(to)
    if cc:
        m["cc"] = ", ".join(cc)
    m["subject"] = subject
    return {"raw": base64.urlsafe_b64encode(m.as_bytes()).decode()}


# ---------------------------------------------------------------------------
# Accounts / diagnostics
# ---------------------------------------------------------------------------

@tool
def accounts_list() -> dict:
    """List connected Google accounts (alias -> email)."""
    return {a: e for a, e in connected_accounts().items() if alias_allowed(a)}


@tool
def check() -> dict:
    """Diagnose setup: credentials file, connected accounts, and whether
    each account's Gmail API actually responds."""
    report: dict = {"credentials_file": CRED_FILE.exists()}
    if not CRED_FILE.exists():
        report["fix"] = ("Follow SETUP.md: create the OAuth client in Google "
                         "Cloud console and put credentials.json in "
                         + str(BASE))
        return report
    accounts = {a: e for a, e in connected_accounts().items()
                if alias_allowed(a)}
    if CONFIG:
        report["scoping"] = CONFIG
    report["accounts"] = {}
    for alias, email in accounts.items():
        try:
            profile = _gmail(alias).users().getProfile(userId="me").execute()
            report["accounts"][alias] = {
                "email": email,
                "ok": True,
                "total_messages": profile.get("messagesTotal"),
            }
        except Exception as e:
            report["accounts"][alias] = {"email": email, "ok": False,
                                         "error": str(e)[:200]}
    if not accounts:
        report["fix"] = "Connect accounts: uv run python server.py connect <alias>"
    report["ok"] = bool(accounts) and all(
        a.get("ok") for a in report["accounts"].values())
    return report


# ---------------------------------------------------------------------------
# Gmail
# ---------------------------------------------------------------------------

@tool
def gmail_search(query: str, account: str = "all", limit: int = 20) -> list[dict]:
    """Search mail with Gmail's full query syntax (from:, subject:,
    is:unread, older_than:1y, has:attachment, ...). account is an alias,
    an email, or "all" for every connected account."""
    out = []
    per = max(1, min(int(limit), 50))
    for alias in _resolve(account):
        svc = _gmail(alias)
        resp = svc.users().messages().list(
            userId="me", q=query, maxResults=per).execute()
        for stub in resp.get("messages", []):
            msg = svc.users().messages().get(
                userId="me", id=stub["id"], format="metadata",
                metadataHeaders=["From", "Subject", "Date"]).execute()
            h = _headers(msg)
            out.append({
                "account": alias,
                "id": msg["id"],
                "thread_id": msg.get("threadId"),
                "from": h.get("from"),
                "subject": h.get("subject"),
                "date": h.get("date"),
                "unread": "UNREAD" in msg.get("labelIds", []),
                "labels": msg.get("labelIds", []),
                "snippet": msg.get("snippet"),
            })
    return out


@tool
def gmail_read(account: str, message_id: str, max_chars: int = 20000) -> dict:
    """Read one message's full body by the id from gmail_search."""
    aliases = _resolve(account)
    if len(aliases) != 1:
        raise ValueError("gmail_read needs one specific account")
    msg = _gmail(aliases[0]).users().messages().get(
        userId="me", id=message_id, format="full").execute()
    h = _headers(msg)

    def walk(part):
        if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
            return base64.urlsafe_b64decode(part["body"]["data"]).decode(errors="replace")
        for sub in part.get("parts", []) or []:
            got = walk(sub)
            if got:
                return got
        return None

    body = walk(msg.get("payload", {})) or msg.get("snippet", "")
    return {"id": msg["id"], "from": h.get("from"), "to": h.get("to"),
            "subject": h.get("subject"), "date": h.get("date"),
            "labels": msg.get("labelIds", []),
            "body": body[:int(max_chars)]}


@tool
def gmail_labels(account: str) -> list[str]:
    """List label names for one account."""
    aliases = _resolve(account)
    if len(aliases) != 1:
        raise ValueError("gmail_labels needs one specific account")
    by_name, _ = _label_maps(aliases[0])
    return sorted(by_name)


@tool
def gmail_modify(account: str, message_ids: list[str],
                 add_labels: list[str] = None, remove_labels: list[str] = None,
                 archive: bool = False, mark_read: bool = False) -> dict:
    """Batch-modify up to 500 messages in one account: add/remove labels
    (created automatically if new), archive (leave the inbox), mark read.
    Reversible — nothing is deleted."""
    aliases = _resolve(account)
    if len(aliases) != 1:
        raise ValueError("gmail_modify needs one specific account")
    alias = aliases[0]
    if not message_ids:
        raise ValueError("message_ids must not be empty")
    if len(message_ids) > 500:
        raise ValueError("Max 500 ids per call")
    svc = _gmail(alias)
    by_name, _ = _label_maps(alias)
    add_ids, remove_ids = [], []
    for name in add_labels or []:
        lid = by_name.get(name.lower())
        if lid is None:
            created = svc.users().labels().create(
                userId="me", body={"name": name}).execute()
            lid = created["id"]
        add_ids.append(lid)
    for name in remove_labels or []:
        lid = by_name.get(name.lower())
        if lid is None:
            raise ValueError(f"No label named '{name}' in {alias}")
        remove_ids.append(lid)
    if archive:
        remove_ids.append("INBOX")
    if mark_read:
        remove_ids.append("UNREAD")
    if not add_ids and not remove_ids:
        raise ValueError("Nothing to do — pass labels, archive, or mark_read")
    svc.users().messages().batchModify(userId="me", body={
        "ids": message_ids,
        "addLabelIds": add_ids,
        "removeLabelIds": remove_ids,
    }).execute()
    return {"modified": len(message_ids), "added": add_labels or [],
            "removed": (remove_labels or []) + (["INBOX"] if archive else [])
            + (["UNREAD"] if mark_read else [])}


@tool
def gmail_draft(account: str, to: list[str], subject: str, body: str,
                cc: list[str] = None) -> dict:
    """Create a draft (does NOT send). Safer default than gmail_send."""
    aliases = _resolve(account)
    if len(aliases) != 1:
        raise ValueError("gmail_draft needs one specific account")
    if not to:
        raise ValueError("'to' must contain at least one recipient")
    draft = _gmail(aliases[0]).users().drafts().create(
        userId="me", body={"message": _mime(to, subject, body, cc)}).execute()
    return {"draft_id": draft["id"], "account": aliases[0]}


@tool
def gmail_send(account: str, to: list[str], subject: str, body: str,
               cc: list[str] = None) -> dict:
    """Send an email from one account. Always confirm with the user first."""
    aliases = _resolve(account)
    if len(aliases) != 1:
        raise ValueError("gmail_send needs one specific account")
    if not to:
        raise ValueError("'to' must contain at least one recipient")
    sent = _gmail(aliases[0]).users().messages().send(
        userId="me", body=_mime(to, subject, body, cc)).execute()
    return {"sent": sent["id"], "account": aliases[0]}


# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------

@tool
def calendar_list(account: str = "all") -> list[dict]:
    """List calendars for one or all connected accounts."""
    out = []
    for alias in _resolve(account):
        for c in _calendar(alias).calendarList().list().execute().get("items", []):
            out.append({"account": alias, "id": c["id"],
                        "title": c.get("summary"),
                        "primary": c.get("primary", False)})
    return out


@tool
def calendar_events(start: str, end: str, account: str = "all",
                    calendar_id: str = "primary") -> list[dict]:
    """List events between two ISO dates/datetimes across one or all
    accounts. calendar_id defaults to each account's primary calendar."""
    out = []
    for alias in _resolve(account):
        resp = _calendar(alias).events().list(
            calendarId=calendar_id,
            timeMin=_rfc3339(start, "start"), timeMax=_rfc3339(end, "end"),
            singleEvents=True, orderBy="startTime", maxResults=100).execute()
        for e in resp.get("items", []):
            out.append({
                "account": alias,
                "id": e["id"],
                "title": e.get("summary"),
                "start": e.get("start", {}).get("dateTime") or e.get("start", {}).get("date"),
                "end": e.get("end", {}).get("dateTime") or e.get("end", {}).get("date"),
                "location": e.get("location"),
                "attendees": [a.get("email") for a in e.get("attendees", [])],
                "link": e.get("htmlLink"),
            })
    out.sort(key=lambda x: x["start"] or "")
    return out


@tool
def calendar_create_event(account: str, title: str, start: str, end: str,
                          attendees: list[str] = None, location: str = None,
                          description: str = None,
                          calendar_id: str = "primary",
                          send_invites: bool = True) -> dict:
    """Create an event, optionally inviting attendees by email (Google
    sends real invitations — confirm with the user first when inviting)."""
    aliases = _resolve(account)
    if len(aliases) != 1:
        raise ValueError("calendar_create_event needs one specific account")
    body = {
        "summary": title,
        "start": {"dateTime": _rfc3339(start, "start")},
        "end": {"dateTime": _rfc3339(end, "end")},
    }
    if location:
        body["location"] = location
    if description:
        body["description"] = description
    if attendees:
        body["attendees"] = [{"email": a} for a in attendees]
    ev = _calendar(aliases[0]).events().insert(
        calendarId=calendar_id, body=body,
        sendUpdates="all" if (attendees and send_invites) else "none").execute()
    return {"created": title, "account": aliases[0], "id": ev["id"],
            "link": ev.get("htmlLink")}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    argv = sys.argv[1:]
    if argv and argv[0] == "connect":
        if len(argv) < 2:
            sys.exit("Usage: python server.py connect <alias>   "
                     "(e.g. connect work)")
        connect(argv[1])
    elif argv and argv[0] == "disconnect":
        if len(argv) < 2:
            sys.exit("Usage: python server.py disconnect <alias>")
        disconnect(argv[1])
    elif argv and argv[0] == "check":
        print(json.dumps(check(), indent=2, ensure_ascii=False))
    elif argv and argv[0] == "test":
        fn = globals()[argv[1]]
        kwargs = json.loads(argv[2]) if len(argv) > 2 else {}
        print(json.dumps(fn(**kwargs), indent=2, ensure_ascii=False, default=str))
    else:
        mcp.run()


if __name__ == "__main__":
    main()
