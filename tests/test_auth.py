"""Sign-in, sessions, CSRF and rate limiting."""

import pytest

import app as application
from conftest import EMPLOYEE, ApiClient
from models import User, db


# ------------------------------------------------------------------- bootstrap

def test_session_endpoint_is_readable_when_signed_out(anon):
    body = anon.get('/api/session').get_json()
    assert body['success'] is True
    assert body['data']['authenticated'] is False
    assert body['data']['user'] is None
    assert body['data']['csrf_token']


def test_session_endpoint_reports_the_signed_in_account(employee):
    data = employee.get('/api/session').get_json()['data']
    assert data['authenticated'] is True
    assert data['user']['username'] == EMPLOYEE['username']
    assert data['user']['role'] == 'employee'
    assert data['user']['is_approver'] is False


def test_session_never_exposes_the_password_hash(approver):
    data = approver.get('/api/session').get_json()['data']
    assert 'password_hash' not in data['user']
    assert 'password' not in data['user']


# ---------------------------------------------------------------------- log in

def test_sign_in_succeeds_with_correct_credentials(anon):
    response = anon.post('/api/session', json={
        'username': EMPLOYEE['username'], 'password': EMPLOYEE['password']})
    assert response.status_code == 200
    assert response.get_json()['data']['user']['display_name'] == \
        EMPLOYEE['display_name']


def test_username_is_case_insensitive(anon):
    response = anon.post('/api/session', json={
        'username': EMPLOYEE['username'].upper(),
        'password': EMPLOYEE['password']})
    assert response.status_code == 200


def test_wrong_password_is_rejected(anon):
    response = anon.post('/api/session', json={
        'username': EMPLOYEE['username'], 'password': 'not-the-password'})
    assert response.status_code == 401
    assert response.get_json()['error'] == 'Incorrect username or password'


def test_unknown_username_gives_the_same_message(anon):
    """A different message would make the endpoint an account oracle."""
    response = anon.post('/api/session', json={
        'username': 'nobody-at-all', 'password': 'not-the-password'})
    assert response.status_code == 401
    assert response.get_json()['error'] == 'Incorrect username or password'


def test_a_disabled_account_cannot_sign_in(anon, flask_app):
    user = db.session.query(User).filter_by(
        username=EMPLOYEE['username']).one()
    user.is_active = False
    db.session.commit()

    response = anon.post('/api/session', json={
        'username': EMPLOYEE['username'], 'password': EMPLOYEE['password']})
    assert response.status_code == 401


def test_disabling_an_account_ends_its_live_session(employee, flask_app):
    assert employee.get('/api/items').status_code == 200

    user = db.session.query(User).filter_by(
        username=EMPLOYEE['username']).one()
    user.is_active = False
    db.session.commit()

    assert employee.get('/api/items').status_code == 401


@pytest.mark.parametrize('payload, fragment', [
    ({}, 'Username is required'),
    ({'username': 'priya'}, 'Password is required'),
    ({'username': '', 'password': 'x' * 12}, 'Username is required'),
    ({'username': 'priya', 'password': 'short'}, 'at least 10 characters'),
    ({'username': 'x' * 65, 'password': 'x' * 12}, '64 characters or fewer'),
])
def test_sign_in_validates_its_input(anon, payload, fragment):
    response = anon.post('/api/session', json=payload)
    assert response.status_code == 400
    assert fragment in response.get_json()['error']


def test_sign_in_rotates_the_csrf_token(anon):
    """A token fixed before sign-in must not survive it."""
    before = anon.csrf_token
    anon.post('/api/session', json={'username': EMPLOYEE['username'],
                                    'password': EMPLOYEE['password']})
    after = anon.get('/api/session').get_json()['data']['csrf_token']
    assert before != after


# --------------------------------------------------------------------- log out

def test_sign_out_ends_the_session(employee):
    assert employee.logout().status_code == 200
    assert employee.get('/api/session').get_json()['data']['authenticated'] \
        is False
    assert employee.get('/api/items').status_code == 401


def test_sign_out_without_a_session_is_harmless(anon):
    assert anon.delete('/api/session').status_code == 200


# ----------------------------------------------------------- password changes

def test_password_change_requires_the_current_password(employee):
    response = employee.post('/api/session/password', json={
        'current_password': 'wrong-password-here',
        'new_password': 'a-brand-new-password'})
    assert response.status_code == 403
    assert 'current password is incorrect' in response.get_json()['error']


def test_password_change_rejects_an_unchanged_password(employee):
    response = employee.post('/api/session/password', json={
        'current_password': EMPLOYEE['password'],
        'new_password': EMPLOYEE['password']})
    assert response.status_code == 400
    assert 'must differ' in response.get_json()['error']


def test_password_change_rejects_a_short_password(employee):
    response = employee.post('/api/session/password', json={
        'current_password': EMPLOYEE['password'], 'new_password': 'short'})
    assert response.status_code == 400
    assert 'at least 10 characters' in response.get_json()['error']


def test_password_change_takes_effect(employee, flask_app):
    response = employee.post('/api/session/password', json={
        'current_password': EMPLOYEE['password'],
        'new_password': 'a-brand-new-password'})
    assert response.status_code == 200

    fresh = ApiClient(flask_app.test_client())
    assert fresh.login(EMPLOYEE['username'], EMPLOYEE['password']).status_code \
        == 401
    assert fresh.login(EMPLOYEE['username'],
                       'a-brand-new-password').status_code == 200


def test_password_is_stored_hashed_not_in_clear(flask_app):
    user = db.session.query(User).filter_by(
        username=EMPLOYEE['username']).one()
    assert user.password_hash
    assert EMPLOYEE['password'] not in user.password_hash
    assert user.password_hash.startswith(('scrypt:', 'pbkdf2:', 'argon2'))
    assert user.check_password(EMPLOYEE['password'])
    assert not user.check_password('not-the-password')


def test_changing_a_password_rotates_the_csrf_token(employee):
    before = employee.csrf_token
    employee.post('/api/session/password', json={
        'current_password': EMPLOYEE['password'],
        'new_password': 'a-brand-new-password'})
    after = employee.get('/api/session').get_json()['data']['csrf_token']
    assert before != after


# ------------------------------------------------------------------------ CSRF

def test_a_write_without_a_csrf_token_is_rejected(employee, catalogue):
    response = employee.post('/api/requests', csrf=False, json={
        'items': [{'item_id': catalogue[0]['id'], 'quantity': 1}]})
    assert response.status_code == 419
    assert employee.get('/api/requests').get_json()['count'] == 0


def test_a_write_with_a_wrong_csrf_token_is_rejected(employee, catalogue):
    response = employee.post(
        '/api/requests', csrf=False,
        headers={application.CSRF_HEADER: 'not-the-real-token'},
        json={'items': [{'item_id': catalogue[0]['id'], 'quantity': 1}]})
    assert response.status_code == 419


def test_reads_do_not_need_a_csrf_token(employee):
    employee.csrf_token = None
    assert employee.get('/api/items').status_code == 200
    assert employee.get('/api/requests').status_code == 200


def test_a_cross_site_origin_is_rejected(employee, catalogue):
    response = employee.post(
        '/api/requests',
        headers={'Origin': 'https://attacker.example'},
        json={'items': [{'item_id': catalogue[0]['id'], 'quantity': 1}]})
    assert response.status_code == 403
    assert 'Cross-origin' in response.get_json()['error']


def test_the_same_origin_is_accepted(employee, catalogue):
    response = employee.post(
        '/api/requests',
        headers={'Origin': 'http://localhost'},
        json={'items': [{'item_id': catalogue[0]['id'], 'quantity': 1}]})
    assert response.status_code == 201


# ---------------------------------------------------------------- cookie flags

def test_the_session_cookie_is_hardened(flask_app, anon):
    response = anon.post('/api/session', json={
        'username': EMPLOYEE['username'], 'password': EMPLOYEE['password']})
    cookie = next(value for key, value in response.headers
                  if key == 'Set-Cookie' and 'prs_session' in value)
    assert 'HttpOnly' in cookie
    assert 'SameSite=Lax' in cookie
    assert flask_app.config['SESSION_COOKIE_HTTPONLY'] is True
    assert flask_app.config['PERMANENT_SESSION_LIFETIME'].total_seconds() > 0


# -------------------------------------------------------------- rate limiting

def test_repeated_failed_sign_ins_are_throttled(anon):
    allowance = application.RATE_LIMITS['login'][0]
    statuses = [
        anon.post('/api/session', json={'username': EMPLOYEE['username'],
                                        'password': 'wrong-password-x'})
        .status_code
        for _ in range(allowance + 2)
    ]
    assert statuses[0] == 401
    assert 429 in statuses, statuses
    assert statuses[-1] == 429


def test_a_throttled_response_says_how_long_to_wait(anon):
    allowance = application.RATE_LIMITS['login'][0]
    response = None
    for _ in range(allowance + 2):
        response = anon.post('/api/session',
                             json={'username': 'someone-else',
                                   'password': 'wrong-password-x'})
    assert response.status_code == 429
    assert int(response.headers['Retry-After']) > 0
    assert 'Too many requests' in response.get_json()['error']


def test_writes_are_throttled(approver, raise_request, catalogue):
    allowance = application.RATE_LIMITS['write'][0]
    statuses = []
    for _ in range(allowance + 2):
        statuses.append(approver.post('/api/requests', json={
            'items': [{'item_id': catalogue[0]['id'], 'quantity': 1}],
        }).status_code)
    assert 201 in statuses
    assert statuses[-1] == 429


def test_throttling_is_per_bucket_so_reads_survive_a_write_flood(
        approver, catalogue):
    allowance = application.RATE_LIMITS['write'][0]
    for _ in range(allowance + 2):
        approver.post('/api/requests', json={
            'items': [{'item_id': catalogue[0]['id'], 'quantity': 1}]})
    assert approver.get('/api/requests').status_code == 200


# ------------------------------------------------------------- body size limit

def test_an_oversized_body_is_refused(employee):
    response = employee.post('/api/requests', json={
        'remarks': 'x' * (300 * 1024),
        'items': [{'item_id': 1, 'quantity': 1}]})
    assert response.status_code == 413
