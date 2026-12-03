"""Role-based access control: who may read and decide what."""

import pytest

from conftest import APPROVER, EMPLOYEE

WRITE_ENDPOINTS = [
    ('/api/requests', {'items': [{'item_id': 1, 'quantity': 1}]}),
    ('/api/requests/1/approve', {}),
    ('/api/requests/1/reject', {}),
    ('/api/session/password', {'current_password': 'x' * 12,
                               'new_password': 'y' * 12}),
]

READ_ENDPOINTS = ['/api/items', '/api/requests', '/api/requests/1']


# ------------------------------------------------------- signed out is locked

@pytest.mark.parametrize('path', READ_ENDPOINTS)
def test_reads_require_a_session(anon, path):
    response = anon.get(path)
    assert response.status_code == 401
    assert response.get_json()['error'] == 'Authentication required'


@pytest.mark.parametrize('path, payload', WRITE_ENDPOINTS)
def test_writes_require_a_session(anon, path, payload):
    response = anon.post(path, json=payload)
    assert response.status_code == 401


def test_the_page_itself_is_still_public(anon):
    """The shell has to load so it can show the sign-in form."""
    assert anon.get('/').status_code == 200


# ----------------------------------------------------- employees cannot decide

def test_an_employee_cannot_approve(employee, approver, raise_request):
    created = raise_request(employee)
    response = employee.post('/api/requests/%d/approve' % created['id'],
                             json={})
    assert response.status_code == 403
    assert 'cannot approve' in response.get_json()['error']

    fetched = employee.get('/api/requests/%d' % created['id']).get_json()
    assert fetched['data']['status'] == 'Pending'


def test_an_employee_cannot_reject(employee, raise_request):
    created = raise_request(employee)
    response = employee.post('/api/requests/%d/reject' % created['id'],
                             json={})
    assert response.status_code == 403


def test_an_approver_can_decide(approver, employee, raise_request):
    created = raise_request(employee)
    response = approver.post('/api/requests/%d/approve' % created['id'],
                             json={'remarks': 'Budget confirmed'})
    assert response.status_code == 200
    assert response.get_json()['data']['status'] == 'Approved'


def test_the_decider_is_taken_from_the_session(approver, employee,
                                               raise_request):
    """A name in the body must not influence who is recorded."""
    created = raise_request(employee)
    decided = approver.post(
        '/api/requests/%d/approve' % created['id'],
        json={'manager_name': 'Someone Else Entirely'}).get_json()['data']

    assert decided['approved_by'] == APPROVER['display_name']


def test_an_approver_cannot_decide_their_own_request(approver, raise_request):
    """Separation of duties."""
    own = raise_request(approver)
    response = approver.post('/api/requests/%d/approve' % own['id'], json={})
    assert response.status_code == 403
    assert 'request you raised' in response.get_json()['error']

    assert approver.get('/api/requests/%d' % own['id']) \
        .get_json()['data']['status'] == 'Pending'


# ---------------------------------------------------------- ownership on write

def test_the_raiser_is_taken_from_the_session(employee, catalogue):
    """A name in the body must not let anyone file as somebody else."""
    created = employee.post('/api/requests', json={
        'employee_name': 'Someone Else Entirely',
        'items': [{'item_id': catalogue[0]['id'], 'quantity': 1}],
    }).get_json()['data']

    assert created['employee_name'] == EMPLOYEE['display_name']
    assert created['employee_id'] == employee.user['id']


# --------------------------------------------------------- visibility scoping

def test_an_employee_sees_only_their_own_requests(employee, other_employee,
                                                  raise_request):
    mine = raise_request(employee)
    raise_request(other_employee)

    body = employee.get('/api/requests').get_json()
    assert [row['id'] for row in body['data']] == [mine['id']]
    assert body['scope'] == 'own'


def test_an_approver_sees_every_request(employee, other_employee, approver,
                                        raise_request):
    mine = raise_request(employee)
    theirs = raise_request(other_employee)

    body = approver.get('/api/requests').get_json()
    assert {row['id'] for row in body['data']} == {mine['id'], theirs['id']}
    assert body['scope'] == 'all'


def test_an_employee_cannot_read_another_request_by_reference(
        employee, other_employee, raise_request):
    theirs = raise_request(other_employee)

    response = employee.get('/api/requests/%d' % theirs['id'])
    # 404, not 403: a 403 would confirm the reference exists.
    assert response.status_code == 404
    assert response.get_json()['error'] == 'Purchase request not found'


def test_an_employee_can_read_their_own_request_by_reference(employee,
                                                             raise_request):
    mine = raise_request(employee)
    assert employee.get('/api/requests/%d' % mine['id']).status_code == 200


def test_an_approver_can_read_any_request_by_reference(employee, approver,
                                                       raise_request):
    mine = raise_request(employee)
    assert approver.get('/api/requests/%d' % mine['id']).status_code == 200


def test_an_employee_sees_the_decision_on_their_own_request(
        employee, approver, raise_request):
    created = raise_request(employee, remarks='Replacing a dead laptop')
    approver.post('/api/requests/%d/reject' % created['id'],
                  json={'remarks': 'Use the spare'})

    fetched = employee.get('/api/requests/%d' % created['id']) \
        .get_json()['data']
    assert fetched['status'] == 'Rejected'
    assert fetched['remarks'] == 'Replacing a dead laptop'
    assert fetched['decision_remarks'] == 'Use the spare'


# ------------------------------------------------------- approvers may raise

def test_an_approver_can_raise_a_request(approver, catalogue):
    response = approver.post('/api/requests', json={
        'items': [{'item_id': catalogue[0]['id'], 'quantity': 1}]})
    assert response.status_code == 201
    assert response.get_json()['data']['employee_name'] == \
        APPROVER['display_name']
