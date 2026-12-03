# Purchase Request System

A purchase-requisition app: employees raise a request made of catalogue items, and an
approver reviews it, approves it or rejects it. A Flask JSON API with a single-page
browser client served from the same process, with no build step.

## What it does

Signed-in employees pick items from the item master, set quantities and submit. Line
totals (`quantity × rate`) and the request total are computed **server-side** from
catalogue rates, so prices cannot be forged and later catalogue edits never rewrite an
existing request. Approvers work a queue, read any request's lines, then approve or
reject it with a note. A decided request cannot be decided again.

## Key features

- **Accounts and roles** — session sign-in with hashed passwords. Employees raise requests and see only their own; approvers also see the full queue and decide on it.
- **Authorisation on the server** — every endpoint checks the session, never a name sent by the client. An approver cannot decide a request they raised themselves.
- **Catalogue management** — approvers add, edit and retire items. Retiring hides an item from the picker without touching requests that already use it.
- **Requests and line items** — one or more lines per request; duplicate item ids merge into a single line.
- **Approval workflow** — `Pending → Approved` or `Pending → Rejected`, recording who decided and when. A second decision returns `409`.
- **Separate notes** — the employee's remarks and the approver's decision note are stored in their own fields; neither overwrites the other.
- **Approval queue** — live status counts, status filters, full-text search, sortable columns and CSV export of exactly what is on screen.
- **Hardened by default** — CSRF tokens on every write, per-client rate limits, HttpOnly `SameSite=Lax` session cookies, a body-size cap, a CSP with no `unsafe-inline`, and fixed error messages that never leak internals.
- **Day / night themes**, responsive to phone width, keyboard-navigable tabs, focus-trapped dialogs.

## Technology stack

| Layer | Technology |
|---|---|
| Language | Python 3.9+ (developed on 3.14) |
| Web framework | Flask 3.1.3 |
| ORM | Flask-SQLAlchemy 3.1.1 (SQLAlchemy 2.x style) |
| Database | SQLite, created and migrated automatically |
| Auth | Flask sessions + werkzeug password hashing (scrypt) |
| Client | Vanilla JavaScript, HTML and CSS — no framework, no build |
| Tests | pytest |

## Installation and configuration

```bash
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt && cp .env.example .env
```

Every setting is server-side only and none reaches the browser. All are optional, but
**set `SECRET_KEY`** — without it a new key is generated per process, so every restart
signs everyone out.

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | random per process | Signs the session cookie. Pin it in production. |
| `DATABASE_URL` | `sqlite:///purchase_requests.db` | SQLAlchemy connection string. |
| `BOOTSTRAP_USERNAME` / `BOOTSTRAP_PASSWORD` | `admin` / generated | First approver account, created only when no accounts exist. |
| `SESSION_HOURS` | `12` | Session lifetime; rolls forward while in use. |
| `SESSION_COOKIE_SECURE` | `false` | Set `true` behind HTTPS. |
| `CORS_ORIGINS` | empty (CORS off) | Origins allowed to call `/api/*` from another host. |
| `TRUSTED_PROXY` | `false` | Trust `X-Forwarded-For` for rate limiting. Only behind your own proxy. |
| `FLASK_DEBUG` | `false` | Development only — the debugger executes arbitrary code. |
| `HOST` / `PORT` | `127.0.0.1` / `5000` | Dev-server interface and port. |

## Running

```bash
python app.py            # development server on http://127.0.0.1:5000
```

Tables are created, migrated and seeded on startup. On a fresh database one approver
account is created; without `BOOTSTRAP_PASSWORD` a generated password is logged **once** —
copy it, sign in, and change it from the account menu. For production, serve the same
`app` object through a real WSGI server:

```bash
pip install waitress && waitress-serve --port 8000 app:app    # or gunicorn app:app
```

## Managing accounts

No public sign-up; accounts are provisioned from the command line.

```bash
flask --app app create-user priya --name "Priya Sharma" --role employee
flask --app app create-user manoj --name "Manoj Iyer"  --role approver
flask --app app set-password priya   # also: list-users, set-role, set-active
```

## Usage

1. Sign in. Employees land on the request form; approvers land on the queue.
2. **New request** — add items, set quantities, submit. You are recorded as the raiser.
3. **Approvals** / **My requests** — filter by status, search, sort, or export to CSV.
   **View** shows the full line items and both notes.
4. Approvers get **Approve** / **Reject** on requests other people raised, and a
   **Catalogue** tab for adding, editing and retiring items.
5. Press `/` to search and `Escape` to close a dialog. The account menu holds
   "change password" and "sign out"; the header switches day/night themes.

## Tests

`pip install -r requirements-dev.txt && pytest` — covers the request lifecycle,
catalogue, authentication, CSRF, rate limiting and every access rule.