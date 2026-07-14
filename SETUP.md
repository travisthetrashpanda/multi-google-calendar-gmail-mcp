# One-time Google Cloud setup (~15 minutes, free)

Google requires any app that touches Gmail/Calendar to have an "OAuth
client" — an ID card for the app. You create it once in Google's developer
console; after that, connecting each of your five accounts is just a
browser click each.

Do all of this signed in as **one** of your Google accounts (whichever you
consider "main" — it only determines who owns the Cloud project; all five
accounts can connect regardless).

## 1. Create the project

1. Go to **console.cloud.google.com**
2. Click the project dropdown (top-left, next to the Google Cloud logo) →
   **New Project**
3. Name: `suite-mail-mcp` → **Create** → wait a few seconds, then make
   sure the dropdown now shows this project
   (don't put the word "Google" in any name here — Google rejects app
   names containing its trademarks)

## 2. Enable the two APIs

1. In the search bar at the top, type **Gmail API** → open it → **Enable**
2. Search **Google Calendar API** → open it → **Enable**

## 3. Configure the consent screen

1. Search **OAuth consent screen** (or Menu → APIs & Services → OAuth
   consent screen)
2. If asked for a user type: choose **External** → Create
3. Fill only the required fields:
   - App name: `suite-mail-mcp` (must NOT contain the word "Google")
   - User support email: your email
   - Developer contact email: your email
   → Save and continue through the remaining screens (skip scopes and
   test users — nothing needed there)
4. **IMPORTANT — flip to production:** back on the consent screen page,
   find **Publishing status** and click **Publish app** → Confirm.
   (If it stays in "Testing" mode, Google kills your logins every 7 days.
   "In production" without verification just means you'll click through an
   "unverified app" warning once per account — that's fine, you're the
   developer.)

## 4. Create the credentials file

1. Search **Credentials** (or Menu → APIs & Services → Credentials)
2. **+ Create Credentials** → **OAuth client ID**
3. Application type: **Desktop app**, name: `suite-mail-mcp` → **Create**
4. In the popup, click **Download JSON**
5. Rename the downloaded file to exactly `credentials.json` and move it
   into this folder (`~/multi-google-calendar-gmail-mcp/`)

## 5. Connect your accounts

In Terminal (or ask Claude to run these — you'll click Allow in the
browser for each):

```sh
cd ~/multi-google-calendar-gmail-mcp
uv run python server.py connect personal    # then sign in as that account
uv run python server.py connect work        # repeat once per account,
uv run python server.py connect sideproject # with any alias you like
```

Each opens a browser: pick the right account → "Google hasn't verified
this app" → **Advanced** → **Go to suite-mail-mcp (unsafe)** → Allow.
(That warning is Google's standard screen for personal apps; you built
this one.)

## 6. Verify

```sh
uv run python server.py check
```

Every account should show `"ok": true`. Done — the keys live in `tokens/`
on this Mac only (git-ignored, never published).
