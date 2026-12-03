"""Shared pytest fixtures."""

import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_DB_FILE = Path(tempfile.mkdtemp(prefix='prs-tests-')) / 'test.db'

os.environ['DATABASE_URL'] = f'sqlite:///{_DB_FILE.as_posix()}'
os.environ['SECRET_KEY'] = 'testing-only-key'
os.environ['CORS_ORIGINS'] = ''
os.environ['BOOTSTRAP_USERNAME'] = 'bootstrap'
os.environ['BOOTSTRAP_PASSWORD'] = 'bootstrap-password'

import app as application  # noqa: E402  (import must follow the env setup)
from models import (ItemMaster, PurchaseRequest, PurchaseRequestItem,  # noqa: E402
                    User, UserRole, db)
from werkzeug.security import generate_password_hash  # noqa: E402

EMPLOYEE = {'username': 'priya', 'password': 'employee-password',
            'display_name': 'Priya Sharma', 'role': UserRole.EMPLOYEE.value}
APPROVER = {'username': 'manoj', 'password': 'approver-password',
            'display_name': 'Manoj Iyer', 'role': UserRole.APPROVER.value}
OTHER_EMPLOYEE = {'username': 'arun', 'password': 'arun-password',
                  'display_name': 'Arun Nair', 'role': UserRole.EMPLOYEE.value}

ACCOUNTS = (EMPLOYEE, APPROVER, OTHER_EMPLOYEE)

# Hashed once per session rather than once per test.
_HASHES = {account['username']: generate_password_hash(account['password'])
           for account in ACCOUNTS}


class ApiClient:
    """Test client that carries a session cookie and its CSRF token."""

    def __init__(self, flask_client):
        self.raw = flask_client
        self.csrf_token = None
        self.user = None

    # -- plumbing ---------------------------------------------------------
    def _headers(self, csrf):
        if csrf and self.csrf_token:
            return {application.CSRF_HEADER: self.csrf_token}
        return {}

    def bootstrap(self):
        """GET the session endpoint, picking up a CSRF token."""
        response = self.raw.get('/api/session')
        self.csrf_token = response.get_json()['data']['csrf_token']
        return response

    def get(self, path, **kwargs):
        return self.raw.get(path, **kwargs)

    def post(self, path, json=None, csrf=True, **kwargs):
        headers = {**self._headers(csrf), **kwargs.pop('headers', {})}
        return self.raw.post(path, json=json, headers=headers, **kwargs)

    def patch(self, path, json=None, csrf=True, **kwargs):
        headers = {**self._headers(csrf), **kwargs.pop('headers', {})}
        return self.raw.patch(path, json=json, headers=headers, **kwargs)

    def put(self, path, json=None, csrf=True, **kwargs):
        headers = {**self._headers(csrf), **kwargs.pop('headers', {})}
        return self.raw.put(path, json=json, headers=headers, **kwargs)

    def delete(self, path, csrf=True, **kwargs):
        headers = {**self._headers(csrf), **kwargs.pop('headers', {})}
        return self.raw.delete(path, headers=headers, **kwargs)

    # -- session ----------------------------------------------------------
    def login(self, username, password):
        self.bootstrap()
        response = self.post('/api/session',
                             json={'username': username, 'password': password})
        payload = response.get_json()
        if response.status_code == 200:
            self.csrf_token = payload['data']['csrf_token']
            self.user = payload['data']['user']
        return response

    def logout(self):
        return self.delete('/api/session')


@pytest.fixture()
def flask_app():
    application.app.config.update(TESTING=True)
    with application.app.app_context():
        application._rate_hits.clear()

        db.session.query(PurchaseRequestItem).delete()
        db.session.query(PurchaseRequest).delete()
        db.session.query(ItemMaster).delete()
        db.session.add_all([
            ItemMaster(name=name, rate=rate, description=description)
            for name, rate, description in application.SAMPLE_ITEMS
        ])
        db.session.commit()

        for account in ACCOUNTS:
            user = db.session.query(User).filter_by(
                username=account['username']).one_or_none()
            if user is None:
                user = User(username=account['username'],
                            display_name=account['display_name'],
                            role=account['role'])
                db.session.add(user)
            user.display_name = account['display_name']
            user.role = account['role']
            user.is_active = True
            user.password_hash = _HASHES[account['username']]
        db.session.commit()

        yield application.app


@pytest.fixture()
def anon(flask_app):
    """A signed-out client that has bootstrapped a CSRF token."""
    client = ApiClient(flask_app.test_client())
    client.bootstrap()
    return client


def _signed_in(flask_app, account):
    client = ApiClient(flask_app.test_client())
    response = client.login(account['username'], account['password'])
    assert response.status_code == 200, response.get_json()
    return client


@pytest.fixture()
def employee(flask_app):
    return _signed_in(flask_app, EMPLOYEE)


@pytest.fixture()
def other_employee(flask_app):
    return _signed_in(flask_app, OTHER_EMPLOYEE)


@pytest.fixture()
def approver(flask_app):
    return _signed_in(flask_app, APPROVER)


@pytest.fixture()
def catalogue(flask_app):
    """The seeded item master, ordered by name, as plain dicts."""
    items = db.session.query(ItemMaster).order_by(ItemMaster.name).all()
    return [item.to_dict() for item in items]


@pytest.fixture()
def raise_request(catalogue):
    """Create a purchase request as a given client and return the record."""

    def _raise(client, remarks='Replacing a dead laptop', items=None):
        payload = {
            'remarks': remarks,
            'items': items or [{'item_id': catalogue[0]['id'], 'quantity': 2}],
        }
        response = client.post('/api/requests', json=payload)
        assert response.status_code == 201, response.get_json()
        return response.get_json()['data']

    return _raise
