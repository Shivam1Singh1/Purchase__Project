"""Purchase Request & Approval System - Flask JSON API and page server."""

import functools
import hmac
import logging
import os
import secrets
import time
from collections import deque
from datetime import timedelta
from threading import Lock
from urllib.parse import urlparse

import click
from dotenv import load_dotenv
from flask import Flask, g, jsonify, render_template, request, session
from flask_cors import CORS
from sqlalchemy import inspect, select, text
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from models import (MAX_DESCRIPTION_LENGTH, MAX_NAME_LENGTH, MAX_QUANTITY,
                    MAX_RATE, MAX_REMARKS_LENGTH, MAX_USERNAME_LENGTH,
                    MIN_PASSWORD_LENGTH, ItemMaster, PurchaseRequest,
                    PurchaseRequestItem, RequestStatus, User, UserRole, db,
                    utcnow)

load_dotenv()


def _env_flag(name, default=False):
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {'1', 'true', 'yes', 'on'}


def _env_list(name):
    return [part.strip() for part in os.environ.get(name, '').split(',')
            if part.strip()]


app = Flask(__name__)

app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get(
    'DATABASE_URL', 'sqlite:///purchase_requests.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.json.sort_keys = False  # Flask >= 2.3; the old JSON_SORT_KEYS is ignored

# The session cookie is a credential now, so its signing key matters.
_secret = os.environ.get('SECRET_KEY')
SECRET_KEY_IS_EPHEMERAL = not _secret
app.config['SECRET_KEY'] = _secret or secrets.token_hex(32)

SESSION_HOURS = max(1, int(os.environ.get('SESSION_HOURS', '12')))

app.config.update(
    # No script needs to read the cookie, so keep it out of reach of any XSS.
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=_env_flag('SESSION_COOKIE_SECURE'),
    SESSION_COOKIE_NAME='prs_session',
    PERMANENT_SESSION_LIFETIME=timedelta(hours=SESSION_HOURS),
    # Rolls the expiry forward while someone is working.
    SESSION_REFRESH_EACH_REQUEST=True,
    MAX_CONTENT_LENGTH=256 * 1024,
)

CORS_ORIGINS = _env_list('CORS_ORIGINS')
if CORS_ORIGINS:
    CORS(app, resources={r"/api/*": {"origins": CORS_ORIGINS}},
         supports_credentials=True,
         allow_headers=['Content-Type', 'X-CSRF-Token'])

# Only set this when a reverse proxy you control sets X-Forwarded-For.
TRUST_PROXY_HEADERS = _env_flag('TRUSTED_PROXY')

db.init_app(app)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(name)s: %(message)s',
)


# ==================== RESPONSE ENVELOPES ====================

def ok(payload=None, status=200, **extra):
    body = {'success': True}
    if payload is not None:
        body['data'] = payload
    body.update(extra)
    return jsonify(body), status


def fail(message, status=400, **extra):
    """Error envelope."""
    body = {'success': False, 'error': message}
    body.update(extra)
    return jsonify(body), status


# ==================== RATE LIMITING ====================

# Sliding window per client, per bucket, held in memory.
_rate_lock = Lock()
_rate_hits = {}

# (requests, window seconds) per bucket.
RATE_LIMITS = {
    # Sign-in is the one endpoint worth guessing at, so it is the tightest.
    'login': (10, 300),
    'write': (60, 60),
    'read': (240, 60),
}


def client_ip():
    """Best-effort client address."""
    if TRUST_PROXY_HEADERS:
        forwarded = request.headers.get('X-Forwarded-For', '')
        if forwarded:
            return forwarded.split(',')[0].strip()
    return request.remote_addr or 'unknown'


def rate_limit_exceeded(bucket, identity=None):
    """Record a hit and report whether the caller is over its limit."""
    allowance, window = RATE_LIMITS[bucket]
    key = (bucket, identity or client_ip())
    now = time.monotonic()

    with _rate_lock:
        hits = _rate_hits.get(key)
        if hits is None:
            hits = _rate_hits[key] = deque()

        while hits and now - hits[0] >= window:
            hits.popleft()

        if len(hits) >= allowance:
            return max(1, int(window - (now - hits[0])) + 1)

        hits.append(now)

        # Opportunistic sweep so idle keys cannot accumulate forever.
        if len(_rate_hits) > 2048:
            for stale, entries in list(_rate_hits.items()):
                if not entries or now - entries[-1] >= RATE_LIMITS[stale[0]][1]:
                    _rate_hits.pop(stale, None)

    return None


def too_many_requests(retry_after):
    response, status = fail(
        'Too many requests. Please wait a moment and try again.', 429)
    response.headers['Retry-After'] = str(retry_after)
    return response, status


def rate_limited(bucket):
    """Apply a rate-limit bucket to a view."""
    def decorate(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            retry_after = rate_limit_exceeded(bucket)
            if retry_after:
                app.logger.warning('Rate limit hit: %s from %s', bucket,
                                   client_ip())
                return too_many_requests(retry_after)
            return view(*args, **kwargs)

        return wrapped

    return decorate


# ==================== CSRF ====================

CSRF_SESSION_KEY = '_csrf'
CSRF_HEADER = 'X-CSRF-Token'
SAFE_METHODS = {'GET', 'HEAD', 'OPTIONS'}


def csrf_token():
    """The caller's CSRF token, minted into the session on first use."""
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def origin_is_allowed():
    """Reject a cross-site request before its body is read."""
    origin = request.headers.get('Origin')
    if not origin:
        return True
    if origin in CORS_ORIGINS:
        return True
    return urlparse(origin).netloc == request.host


@app.before_request
def enforce_csrf():
    """Every state-changing API call must carry the session CSRF token."""
    if request.method in SAFE_METHODS or not request.path.startswith('/api/'):
        return None

    if not origin_is_allowed():
        return fail('Cross-origin request rejected', 403)

    expected = session.get(CSRF_SESSION_KEY)
    supplied = request.headers.get(CSRF_HEADER, '')
    if not expected or not hmac.compare_digest(expected, supplied):
        return fail('Your session has expired. Please sign in again.', 419)

    return None


# ==================== AUTHENTICATION ====================

SESSION_USER_KEY = 'uid'


@app.before_request
def reject_oversized_body():
    """Refuse an over-long body before anything tries to parse it."""
    limit = app.config.get('MAX_CONTENT_LENGTH')
    if limit and (request.content_length or 0) > limit:
        return fail('Request body is too large', 413)
    return None


@app.before_request
def reset_user_cache():
    """Drop the cached account at the start of every request."""
    g.pop('current_user', None)


def current_user():
    """The signed-in account for this request, or None."""
    if 'current_user' not in g:
        user_id = session.get(SESSION_USER_KEY)
        user = db.session.get(User, user_id) if user_id else None
        if user and not user.is_active:
            user = None
        g.current_user = user
    return g.current_user


def start_session(user):
    """Sign a user in."""
    session.clear()
    session[SESSION_USER_KEY] = user.id
    session.permanent = True
    csrf_token()


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user():
            return fail('Authentication required', 401)
        return view(*args, **kwargs)

    return wrapped


def approver_required(view):
    """Approver-only endpoint."""
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if not user:
            return fail('Authentication required', 401)
        if not user.is_approver:
            return fail('Your account cannot approve or reject requests', 403)
        return view(*args, **kwargs)

    return wrapped


# ==================== VALIDATION ====================

class ValidationError(Exception):
    """Raised when client input is unusable; surfaced to the caller as 400."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def get_json_body():
    """Return the parsed JSON object, or raise ValidationError."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError('Request body must be a JSON object')
    return data


def require_text(data, field, max_length, label=None, required=True):
    """Validate a required/optional text field and return it trimmed."""
    label = label or field.replace('_', ' ')
    value = data.get(field)

    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ValidationError(f'{label.capitalize()} is required')
        return ''

    if not isinstance(value, str):
        raise ValidationError(f'{label.capitalize()} must be text')

    value = value.strip()
    if len(value) > max_length:
        raise ValidationError(
            f'{label.capitalize()} must be {max_length} characters or fewer')
    return value


def require_quantity(value):
    """Coerce a quantity to a positive whole number or raise ValidationError."""
    if isinstance(value, bool) or value is None:
        raise ValidationError('Quantity must be a whole number')

    if isinstance(value, str):
        value = value.strip()

    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValidationError('Quantity must be a whole number')

    if number != int(number):
        raise ValidationError('Quantity must be a whole number')

    quantity = int(number)
    if quantity <= 0:
        raise ValidationError('Quantity must be greater than 0')
    if quantity > MAX_QUANTITY:
        raise ValidationError(f'Quantity must not exceed {MAX_QUANTITY:,}')
    return quantity


def require_item_id(value):
    """Coerce an item id to a whole number or raise ValidationError."""
    if isinstance(value, bool) or value is None:
        raise ValidationError('Item id must be a whole number')

    if isinstance(value, str):
        value = value.strip()

    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValidationError('Item id must be a whole number')

    if number != int(number):
        raise ValidationError('Item id must be a whole number')
    return int(number)


def require_rate(value):
    """Validate a catalogue rate: a finite, non-negative number."""
    if isinstance(value, bool) or value is None:
        raise ValidationError('Rate must be a number')

    if isinstance(value, str):
        value = value.strip()

    try:
        rate = float(value)
    except (TypeError, ValueError):
        raise ValidationError('Rate must be a number')

    if rate != rate or rate in (float('inf'), float('-inf')):
        raise ValidationError('Rate must be a number')
    if rate < 0:
        raise ValidationError('Rate must not be negative')
    if rate > MAX_RATE:
        raise ValidationError(f'Rate must not exceed {MAX_RATE:,}')
    return round(rate, 2)


def require_flag(data, field):
    value = data.get(field)
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {
            'true', 'false', '1', '0', 'yes', 'no'}:
        return value.strip().lower() in {'true', '1', 'yes'}
    raise ValidationError(f'{field.replace("_", " ").capitalize()} '
                          'must be true or false')


def require_username(data):
    """Validate a username and fold it to the stored lowercase form."""
    value = require_text(data, 'username', MAX_USERNAME_LENGTH, 'username')
    return value.lower()


def require_password(data, field='password', label='password'):
    """Validate a password without trimming it -- spaces are legal characters."""
    value = data.get(field)
    if not isinstance(value, str) or not value:
        raise ValidationError(f'{label.capitalize()} is required')
    if len(value) < MIN_PASSWORD_LENGTH:
        raise ValidationError(
            f'{label.capitalize()} must be at least '
            f'{MIN_PASSWORD_LENGTH} characters')
    if len(value) > 1024:
        raise ValidationError(f'{label.capitalize()} is too long')
    return value


def parse_line_items(raw_items):
    """Validate the items payload and merge duplicate item ids."""
    if not isinstance(raw_items, list) or not raw_items:
        raise ValidationError('At least one item is required')

    quantities = {}
    for entry in raw_items:
        if not isinstance(entry, dict):
            raise ValidationError('Each item must be an object')
        if 'item_id' not in entry or 'quantity' not in entry:
            raise ValidationError('Each item needs an item_id and a quantity')

        item_id = require_item_id(entry['item_id'])
        quantity = require_quantity(entry['quantity'])
        quantities[item_id] = quantities.get(item_id, 0) + quantity

    for quantity in quantities.values():
        if quantity > MAX_QUANTITY:
            raise ValidationError(f'Quantity must not exceed {MAX_QUANTITY:,}')

    return quantities


# ==================== SEED DATA ====================

SAMPLE_ITEMS = [
    ("Laptop", 50000.00, "Dell Latitude 5420"),
    ("Mouse", 500.00, "Logitech Wireless Mouse"),
    ("Keyboard", 1500.00, "Mechanical Keyboard"),
    ("Monitor", 15000.00, "24-inch LED Monitor"),
    ("Headphones", 2000.00, "Noise Cancelling Headphones"),
    ("Webcam", 3000.00, "HD Webcam"),
    ("USB Cable", 200.00, "USB Type-C Cable"),
    ("Desk Chair", 8000.00, "Ergonomic Office Chair"),
]


def init_sample_data():
    """Seed the item master on an empty database."""
    if db.session.scalar(select(db.func.count()).select_from(ItemMaster)):
        return
    db.session.add_all([
        ItemMaster(name=name, rate=rate, description=description)
        for name, rate, description in SAMPLE_ITEMS
    ])
    db.session.commit()
    app.logger.info('Seeded %d catalogue items', len(SAMPLE_ITEMS))


# Columns added after the first release.
ADDED_COLUMNS = {
    'item_master': {
        'is_active': 'BOOLEAN NOT NULL DEFAULT 1',
    },
    'purchase_request': {
        'decision_remarks': f'VARCHAR({MAX_REMARKS_LENGTH})',
        'employee_id': 'INTEGER REFERENCES user(id)',
        'approved_by_id': 'INTEGER REFERENCES user(id)',
    },
}


def apply_pending_columns():
    """Add any model column that an older database file is missing."""
    inspector = inspect(db.engine)
    existing_tables = set(inspector.get_table_names())

    for table, columns in ADDED_COLUMNS.items():
        if table not in existing_tables:
            continue
        present = {column['name'] for column in inspector.get_columns(table)}
        for name, ddl in columns.items():
            if name in present:
                continue
            db.session.execute(
                text(f'ALTER TABLE {table} ADD COLUMN {name} {ddl}'))
            db.session.commit()
            app.logger.info('Added column %s.%s', table, name)


def init_bootstrap_user():
    """Ensure there is one approver account to sign in with."""
    if db.session.scalar(select(db.func.count()).select_from(User)):
        return

    username = (os.environ.get('BOOTSTRAP_USERNAME') or 'admin').strip().lower()
    password = os.environ.get('BOOTSTRAP_PASSWORD') or ''
    generated = False

    if len(password) < MIN_PASSWORD_LENGTH:
        password = secrets.token_urlsafe(18)
        generated = True

    user = User(
        username=username,
        display_name=os.environ.get('BOOTSTRAP_DISPLAY_NAME') or 'Administrator',
        role=UserRole.APPROVER.value,
    )
    user.set_password(password)
    db.session.add(user)
    db.session.commit()

    if generated:
        app.logger.warning(
            'Created approver "%s" with a generated password: %s  '
            '(shown once -- set BOOTSTRAP_PASSWORD or change it after signing '
            'in)', username, password)
    else:
        app.logger.info('Created approver account "%s"', username)


def init_db():
    """Create tables, migrate and seed. Safe to call repeatedly."""
    with app.app_context():
        db.create_all()
        apply_pending_columns()
        init_sample_data()
        init_bootstrap_user()


init_db()


# ==================== ROUTES ====================

@app.route('/')
def index():
    return render_template('index.html')


_DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(16))


@app.route('/api/session', methods=['GET'])
@rate_limited('read')
def get_session():
    """Bootstrap the client."""
    user = current_user()
    return ok({
        'authenticated': bool(user),
        'user': user.to_dict() if user else None,
        'csrf_token': csrf_token(),
        'password_min_length': MIN_PASSWORD_LENGTH,
    })


@app.route('/api/session', methods=['POST'])
@rate_limited('login')
def create_user_session():
    """Sign in with a username and password."""
    try:
        data = get_json_body()
        username = require_username(data)
        password = require_password(data)
    except ValidationError as error:
        return fail(error.message, error.status)

    retry_after = rate_limit_exceeded('login', f'user:{username}')
    if retry_after:
        app.logger.warning('Rate limit hit: login for "%s"', username)
        return too_many_requests(retry_after)

    user = db.session.scalar(select(User).where(User.username == username))

    if user is None or not user.is_active:
        check_password_hash(_DUMMY_HASH, password)
        app.logger.info('Failed sign-in for "%s" from %s', username,
                        client_ip())
        return fail('Incorrect username or password', 401)

    if not user.check_password(password):
        app.logger.info('Failed sign-in for "%s" from %s', username,
                        client_ip())
        # Deliberately identical to the unknown-username message.
        return fail('Incorrect username or password', 401)

    start_session(user)
    user.last_login_at = utcnow()
    db.session.commit()

    app.logger.info('Signed in: %s (%s)', user.username, user.role)
    return ok({'user': user.to_dict(), 'csrf_token': csrf_token()},
              message=f'Signed in as {user.display_name}')


@app.route('/api/session', methods=['DELETE'])
def delete_user_session():
    """Sign out, discarding the session and its CSRF token."""
    user = current_user()
    session.clear()
    if user:
        app.logger.info('Signed out: %s', user.username)
    return ok(message='Signed out')


@app.route('/api/session/password', methods=['POST'])
@login_required
@rate_limited('login')
def change_password():
    """Change the signed-in account's own password."""
    try:
        data = get_json_body()
        current = require_password(data, 'current_password',
                                   'current password')
        replacement = require_password(data, 'new_password', 'new password')
    except ValidationError as error:
        return fail(error.message, error.status)

    user = current_user()
    if not user.check_password(current):
        app.logger.info('Failed password change for "%s"', user.username)
        return fail('Your current password is incorrect', 403)

    if replacement == current:
        return fail('The new password must differ from the current one', 400)

    user.set_password(replacement)
    db.session.commit()

    # Re-issue the session so any other copy of the old cookie is useless.
    start_session(user)
    app.logger.info('Password changed for "%s"', user.username)
    return ok({'csrf_token': csrf_token()}, message='Password updated')


@app.route('/api/items', methods=['GET'])
@login_required
@rate_limited('read')
def get_items():
    """The catalogue."""
    try:
        user = current_user()
        include_retired = (
            user.is_approver
            and request.args.get('include_retired') in {'1', 'true', 'yes'})

        query = select(ItemMaster).order_by(ItemMaster.name)
        if not include_retired:
            query = query.where(ItemMaster.is_active.is_(True))

        items = db.session.scalars(query).all()
        return ok([item.to_dict() for item in items], count=len(items))
    except HTTPException:
        db.session.rollback()
        raise
    except Exception:
        app.logger.exception('Failed to fetch items')
        return fail('Failed to fetch items', 500)


def read_item_fields(data, existing=None):
    """Pull a catalogue item's fields off the body, validating each one."""
    partial = existing is not None
    fields = {}

    if not partial or 'name' in data:
        fields['name'] = require_text(data, 'name', MAX_NAME_LENGTH,
                                      'item name')

    if not partial or 'rate' in data:
        if 'rate' not in data:
            raise ValidationError('Rate is required')
        fields['rate'] = require_rate(data['rate'])

    if not partial or 'description' in data:
        fields['description'] = require_text(
            data, 'description', MAX_DESCRIPTION_LENGTH,
            required=False) or None

    if 'is_active' in data:
        fields['is_active'] = require_flag(data, 'is_active')

    return fields


def name_is_taken(name, exclude_id=None):
    query = select(ItemMaster).where(db.func.lower(ItemMaster.name)
                                     == name.lower())
    if exclude_id is not None:
        query = query.where(ItemMaster.id != exclude_id)
    return db.session.scalar(query) is not None


@app.route('/api/items', methods=['POST'])
@approver_required
@rate_limited('write')
def create_item():
    """Add a catalogue item."""
    try:
        data = get_json_body()
        fields = read_item_fields(data)

        if name_is_taken(fields['name']):
            return fail('An item with that name already exists', 409)

        item = ItemMaster(**fields)
        db.session.add(item)
        db.session.commit()

        app.logger.info('Created catalogue item %s by %s', item.id,
                        current_user().username)
        return ok(item.to_dict(), 201, message='Item added')

    except ValidationError as error:
        db.session.rollback()
        return fail(error.message, error.status)
    except HTTPException:
        db.session.rollback()
        raise
    except Exception:
        db.session.rollback()
        app.logger.exception('Failed to create catalogue item')
        return fail('Failed to add item', 500)


@app.route('/api/items/<int:item_id>', methods=['PATCH'])
@approver_required
@rate_limited('write')
def update_item(item_id):
    """Edit or retire a catalogue item."""
    try:
        item = db.session.get(ItemMaster, item_id)
        if not item:
            return fail('Item not found', 404)

        data = get_json_body()
        fields = read_item_fields(data, existing=item)
        if not fields:
            return fail('Nothing to update', 400)

        if 'name' in fields and name_is_taken(fields['name'], item.id):
            return fail('An item with that name already exists', 409)

        for field, value in fields.items():
            setattr(item, field, value)
        db.session.commit()

        app.logger.info('Updated catalogue item %s by %s', item.id,
                        current_user().username)
        return ok(item.to_dict(), message='Item updated')

    except ValidationError as error:
        db.session.rollback()
        return fail(error.message, error.status)
    except HTTPException:
        db.session.rollback()
        raise
    except Exception:
        db.session.rollback()
        app.logger.exception('Failed to update catalogue item %s', item_id)
        return fail('Failed to update item', 500)


@app.route('/api/requests', methods=['POST'])
@login_required
@rate_limited('write')
def create_request():
    try:
        user = current_user()
        data = get_json_body()
        # The raiser is the signed-in account, never a name from the body.
        employee_name = user.display_name
        remarks = require_text(data, 'remarks', MAX_REMARKS_LENGTH,
                               required=False)
        quantities = parse_line_items(data.get('items'))

        masters = db.session.scalars(
            select(ItemMaster).where(ItemMaster.id.in_(quantities))).all()
        by_id = {master.id: master for master in masters}
        missing = [item_id for item_id in quantities if item_id not in by_id]
        if missing:
            return fail(f'Item with id {missing[0]} not found', 404)

        retired = [master.name for master in masters if not master.is_active]
        if retired:
            return fail(f'"{retired[0]}" is no longer available', 409)

        purchase_request = PurchaseRequest(
            employee_id=user.id,
            employee_name=employee_name,
            remarks=remarks or None,
        )
        db.session.add(purchase_request)

        for item_id, quantity in quantities.items():
            master = by_id[item_id]
            line = PurchaseRequestItem(
                purchase_request=purchase_request,
                item_id=master.id,
                rate=master.rate,
                quantity=quantity,
            )
            line.calculate_total_price()
            db.session.add(line)

        purchase_request.calculate_total()
        db.session.commit()

        app.logger.info('Created purchase request %s for %s',
                        purchase_request.id, user.username)
        return ok(purchase_request.to_dict(), 201,
                  message='Purchase request created successfully')

    except ValidationError as error:
        db.session.rollback()
        return fail(error.message, error.status)
    except HTTPException:
        db.session.rollback()
        raise
    except Exception:
        db.session.rollback()
        app.logger.exception('Failed to create purchase request')
        return fail('Failed to create purchase request', 500)


@app.route('/api/requests', methods=['GET'])
@login_required
@rate_limited('read')
def get_all_requests():
    """The caller's queue."""
    try:
        user = current_user()
        query = select(PurchaseRequest).order_by(
            PurchaseRequest.request_date.desc(),
            PurchaseRequest.id.desc(),
        )
        if not user.is_approver:
            query = query.where(PurchaseRequest.employee_id == user.id)

        requests = db.session.scalars(query).all()
        return ok([req.to_dict(include_items=True) for req in requests],
                  count=len(requests), scope='all' if user.is_approver
                  else 'own')
    except HTTPException:
        db.session.rollback()
        raise
    except Exception:
        app.logger.exception('Failed to fetch requests')
        return fail('Failed to fetch requests', 500)


@app.route('/api/requests/<int:request_id>', methods=['GET'])
@login_required
@rate_limited('read')
def get_request(request_id):
    try:
        user = current_user()
        purchase_request = db.session.get(PurchaseRequest, request_id)

        if not purchase_request or (
                not user.is_approver
                and purchase_request.employee_id != user.id):
            return fail('Purchase request not found', 404)

        return ok(purchase_request.to_dict(include_items=True))
    except HTTPException:
        db.session.rollback()
        raise
    except Exception:
        app.logger.exception('Failed to fetch request %s', request_id)
        return fail('Failed to fetch request', 500)


def decide_request(request_id, new_status, success_message):
    """Shared approve/reject transition."""
    try:
        approver = current_user()
        data = get_json_body()
        remarks = require_text(data, 'remarks', MAX_REMARKS_LENGTH,
                               required=False)

        purchase_request = db.session.get(PurchaseRequest, request_id)
        if not purchase_request:
            return fail('Purchase request not found', 404)

        # Separation of duties: an approver may raise, but not sign off, their own.
        if purchase_request.employee_id == approver.id:
            return fail('You cannot decide on a request you raised', 403)

        if not purchase_request.is_pending:
            return fail('This request has already been '
                        f'{purchase_request.status.lower()}', 409)

        purchase_request.status = new_status
        purchase_request.approved_by_id = approver.id
        purchase_request.approved_by = approver.display_name
        purchase_request.approved_date = utcnow()
        purchase_request.decision_remarks = remarks or None

        db.session.commit()
        app.logger.info('Request %s -> %s by %s', request_id, new_status,
                        approver.username)
        return ok(purchase_request.to_dict(include_items=True),
                  message=success_message)

    except ValidationError as error:
        db.session.rollback()
        return fail(error.message, error.status)
    except HTTPException:
        db.session.rollback()
        raise
    except Exception:
        db.session.rollback()
        app.logger.exception('Failed to update request %s', request_id)
        return fail('Failed to update request', 500)


@app.route('/api/requests/<int:request_id>/approve', methods=['POST'])
@approver_required
@rate_limited('write')
def approve_request(request_id):
    return decide_request(request_id, RequestStatus.APPROVED.value,
                          'Request approved successfully')


@app.route('/api/requests/<int:request_id>/reject', methods=['POST'])
@approver_required
@rate_limited('write')
def reject_request(request_id):
    return decide_request(request_id, RequestStatus.REJECTED.value,
                          'Request rejected successfully')


# ==================== RESPONSE HEADERS & ERROR HANDLERS ====================

CSP = ("default-src 'self'; img-src 'self' data:; "
       "style-src 'self'; script-src 'self'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


@app.after_request
def set_security_headers(response):
    response.headers.setdefault('Content-Security-Policy', CSP)
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'same-origin')
    return response


@app.errorhandler(400)
def bad_request(error):
    return fail('Bad request', 400)


@app.errorhandler(404)
def not_found(error):
    # JSON for API callers, the client page for ordinary navigation.
    if request.path.startswith('/api/'):
        return fail('Resource not found', 404)
    return render_template('index.html'), 404


@app.errorhandler(405)
def method_not_allowed(error):
    return fail('Method not allowed', 405)


@app.errorhandler(413)
def payload_too_large(error):
    return fail('Request body is too large', 413)


@app.errorhandler(500)
def internal_error(error):
    db.session.rollback()
    return fail('Internal server error', 500)


# ACCOUNT MANAGEMENT CLI


def _find_user(username):
    user = db.session.scalar(
        select(User).where(User.username == username.strip().lower()))
    if user is None:
        raise click.ClickException(f'No account named "{username}"')
    return user


@app.cli.command('create-user')
@click.argument('username')
@click.option('--name', help='Display name shown on requests.')
@click.option('--role', type=click.Choice(UserRole.values()),
              default=UserRole.EMPLOYEE.value, show_default=True)
@click.password_option('--password', help='Prompted for if omitted.')
def create_user_command(username, name, role, password):
    """Create an account."""
    username = username.strip().lower()
    if not username or len(username) > MAX_USERNAME_LENGTH:
        raise click.ClickException(
            f'Username must be 1-{MAX_USERNAME_LENGTH} characters')
    if len(password) < MIN_PASSWORD_LENGTH:
        raise click.ClickException(
            f'Password must be at least {MIN_PASSWORD_LENGTH} characters')
    if db.session.scalar(select(User).where(User.username == username)):
        raise click.ClickException(f'"{username}" already exists')

    user = User(username=username, display_name=(name or username).strip(),
                role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    click.echo(f'Created {role} "{username}"')


@app.cli.command('set-password')
@click.argument('username')
@click.password_option('--password', help='Prompted for if omitted.')
def set_password_command(username, password):
    """Reset an account password."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise click.ClickException(
            f'Password must be at least {MIN_PASSWORD_LENGTH} characters')
    user = _find_user(username)
    user.set_password(password)
    db.session.commit()
    click.echo(f'Password updated for "{user.username}"')


@app.cli.command('set-role')
@click.argument('username')
@click.argument('role', type=click.Choice(UserRole.values()))
def set_role_command(username, role):
    """Change an account role."""
    user = _find_user(username)
    user.role = role
    db.session.commit()
    click.echo(f'"{user.username}" is now {role}')


@app.cli.command('set-active')
@click.argument('username')
@click.argument('state', type=click.Choice(['on', 'off']))
def set_active_command(username, state):
    """Enable or disable an account. Disabling ends its sessions at once."""
    user = _find_user(username)
    user.is_active = state == 'on'
    db.session.commit()
    click.echo(f'"{user.username}" is {"active" if user.is_active else "disabled"}')


@app.cli.command('list-users')
def list_users_command():
    """List accounts."""
    users = db.session.scalars(select(User).order_by(User.username)).all()
    if not users:
        click.echo('No accounts.')
        return
    width = max(len(user.username) for user in users)
    for user in users:
        state = '' if user.is_active else '  (disabled)'
        click.echo(f'{user.username:<{width}}  {user.role:<8}  '
                   f'{user.display_name}{state}')


if __name__ == '__main__':
    if SECRET_KEY_IS_EPHEMERAL:
        app.logger.warning(
            'SECRET_KEY is unset, so a new one is generated per process: '
            'every restart signs everyone out. Set it in .env.')

    app.run(
        debug=_env_flag('FLASK_DEBUG'),
        host=os.environ.get('HOST', '127.0.0.1'),
        port=int(os.environ.get('PORT', '5000')),
    )
