"""The request lifecycle: creation, pricing, validation, reading, decisions."""

import pytest

from conftest import APPROVER, EMPLOYEE
from models import ItemMaster, db


# ---------------------------------------------------------------- page & items

def test_index_is_served_with_security_headers(anon):
    response = anon.get('/')
    assert response.status_code == 200
    assert "default-src 'self'" in response.headers['Content-Security-Policy']
    assert response.headers['X-Content-Type-Options'] == 'nosniff'
    assert response.headers['X-Frame-Options'] == 'DENY'
    assert response.headers['Referrer-Policy'] == 'same-origin'


def test_catalogue_is_seeded_and_sorted_by_name(employee):
    body = employee.get('/api/items').get_json()
    names = [item['name'] for item in body['data']]
    assert body['success'] is True
    assert body['count'] == len(names) > 0
    assert names == sorted(names)


# -------------------------------------------------------------------- creation

def test_create_computes_the_total_from_catalogue_rates(employee, catalogue):
    item = catalogue[0]
    response = employee.post('/api/requests', json={
        'remarks': 'Replacing a dead laptop',
        'items': [{'item_id': item['id'], 'quantity': 3}],
    })

    created = response.get_json()['data']
    assert response.status_code == 201
    assert created['employee_name'] == EMPLOYEE['display_name']
    assert created['status'] == 'Pending'
    assert created['total_amount'] == pytest.approx(item['rate'] * 3)
    assert created['items'][0]['rate'] == pytest.approx(item['rate'])


def test_remarks_are_trimmed(employee, catalogue):
    created = employee.post('/api/requests', json={
        'remarks': '   needed by Friday   ',
        'items': [{'item_id': catalogue[0]['id'], 'quantity': 1}],
    }).get_json()['data']
    assert created['remarks'] == 'needed by Friday'


def test_remarks_are_optional(employee, catalogue):
    created = employee.post('/api/requests', json={
        'items': [{'item_id': catalogue[0]['id'], 'quantity': 1}],
    }).get_json()['data']
    assert created['remarks'] is None


def test_duplicate_item_ids_merge_into_one_line(employee, catalogue):
    item = catalogue[0]
    created = employee.post('/api/requests', json={
        'items': [
            {'item_id': item['id'], 'quantity': 1},
            {'item_id': item['id'], 'quantity': 3},
        ],
    }).get_json()['data']

    assert created['item_count'] == 1
    assert created['items'][0]['quantity'] == 4


def test_client_supplied_rate_is_ignored(employee, catalogue):
    """Pricing is never taken from the request body."""
    item = catalogue[0]
    created = employee.post('/api/requests', json={
        'items': [{'item_id': item['id'], 'quantity': 1, 'rate': 1}],
    }).get_json()['data']

    assert created['total_amount'] == pytest.approx(item['rate'])


def test_stored_rate_survives_a_later_catalogue_change(employee, catalogue):
    item = catalogue[0]
    created = employee.post('/api/requests', json={
        'items': [{'item_id': item['id'], 'quantity': 1}],
    }).get_json()['data']

    master = db.session.get(ItemMaster, item['id'])
    master.rate = item['rate'] * 2
    db.session.commit()
    try:
        fetched = employee.get('/api/requests/%d' % created['id']).get_json()
        assert fetched['data']['total_amount'] == pytest.approx(item['rate'])
    finally:
        master.rate = item['rate']
        db.session.commit()


@pytest.mark.parametrize('payload, status, fragment', [
    ({'remarks': 'B' * 501, 'items': [{'item_id': 1, 'quantity': 1}]},
     400, '500 characters'),
    ({'items': []}, 400, 'At least one item'),
    ({'items': 'nope'}, 400, 'At least one item'),
    ({'items': [{'item_id': 1}]}, 400, 'needs an item_id'),
    ({'items': [{'item_id': 1, 'quantity': 0}]}, 400, 'greater than 0'),
    ({'items': [{'item_id': 1, 'quantity': -2}]}, 400, 'greater than 0'),
    ({'items': [{'item_id': 1, 'quantity': 1.5}]}, 400, 'whole number'),
    ({'items': [{'item_id': 1, 'quantity': 'abc'}]}, 400, 'whole number'),
    ({'items': [{'item_id': 1, 'quantity': True}]}, 400, 'whole number'),
    ({'items': [{'item_id': 1, 'quantity': 1000001}]}, 400, 'must not exceed'),
    ({'items': [{'item_id': 1.9, 'quantity': 1}]}, 400, 'Item id'),
    ({'items': [{'item_id': 'abc', 'quantity': 1}]}, 400, 'Item id'),
    ({'items': ['not-an-object']}, 400, 'must be an object'),
    ({'items': [{'item_id': 10 ** 9, 'quantity': 1}]}, 404, 'not found'),
])
def test_create_rejects_bad_input(employee, payload, status, fragment):
    response = employee.post('/api/requests', json=payload)
    assert response.status_code == status
    assert fragment in response.get_json()['error']


def test_a_rejected_create_writes_nothing(employee):
    employee.post('/api/requests', json={
        'items': [{'item_id': 10 ** 9, 'quantity': 1}],
    })
    assert employee.get('/api/requests').get_json()['count'] == 0


def test_non_json_body_is_a_400_not_a_500(employee):
    response = employee.post('/api/requests', data='nope',
                             content_type='text/plain')
    assert response.status_code == 400
    assert 'JSON object' in response.get_json()['error']


def test_integer_valued_strings_are_accepted(employee, catalogue):
    created = employee.post('/api/requests', json={
        'items': [{'item_id': str(catalogue[0]['id']), 'quantity': '4'}],
    }).get_json()['data']
    assert created['items'][0]['quantity'] == 4


# --------------------------------------------------------------------- reading

def test_list_is_newest_first(employee, raise_request):
    first = raise_request(employee, remarks='First')
    second = raise_request(employee, remarks='Second')

    body = employee.get('/api/requests').get_json()
    assert [row['id'] for row in body['data']] == [second['id'], first['id']]
    assert body['count'] == 2


def test_get_unknown_request_is_404(employee):
    response = employee.get('/api/requests/424242')
    assert response.status_code == 404
    assert response.get_json()['success'] is False


# ------------------------------------------------------------------- decisions

def test_approve_records_the_decision(employee, approver, raise_request):
    created = raise_request(employee)
    response = approver.post('/api/requests/%d/approve' % created['id'],
                             json={'remarks': 'Budget confirmed'})

    decided = response.get_json()['data']
    assert response.status_code == 200
    assert decided['status'] == 'Approved'
    assert decided['approved_by'] == APPROVER['display_name']
    assert decided['approved_date'] is not None
    assert decided['decision_remarks'] == 'Budget confirmed'


def test_a_decision_never_overwrites_the_employee_remarks(employee, approver,
                                                          raise_request):
    """Regression: the approver's note used to replace the justification."""
    created = raise_request(employee, remarks='Replacing a dead laptop')
    approver.post('/api/requests/%d/reject' % created['id'],
                  json={'remarks': 'Use the spare'})

    fetched = approver.get('/api/requests/%d' % created['id']) \
        .get_json()['data']
    assert fetched['remarks'] == 'Replacing a dead laptop'
    assert fetched['decision_remarks'] == 'Use the spare'


def test_reject_records_the_decision(employee, approver, raise_request):
    created = raise_request(employee)
    decided = approver.post('/api/requests/%d/reject' % created['id'],
                            json={}).get_json()['data']

    assert decided['status'] == 'Rejected'
    assert decided['approved_by'] == APPROVER['display_name']
    assert decided['decision_remarks'] is None


def test_a_decided_request_cannot_be_decided_again(employee, approver,
                                                   raise_request):
    created = raise_request(employee)
    approver.post('/api/requests/%d/approve' % created['id'], json={})

    response = approver.post('/api/requests/%d/reject' % created['id'],
                             json={})
    assert response.status_code == 409
    assert 'already been approved' in response.get_json()['error']

    assert approver.get('/api/requests/%d' % created['id']) \
        .get_json()['data']['status'] == 'Approved'


def test_a_decision_note_over_the_limit_is_rejected(employee, approver,
                                                    raise_request):
    created = raise_request(employee)
    response = approver.post('/api/requests/%d/approve' % created['id'],
                             json={'remarks': 'x' * 501})
    assert response.status_code == 400
    assert '500 characters' in response.get_json()['error']


def test_decision_on_unknown_request_is_404(approver):
    response = approver.post('/api/requests/424242/approve', json={})
    assert response.status_code == 404


# --------------------------------------------------------------- error routing

def test_unknown_api_path_returns_json(employee):
    response = employee.get('/api/does-not-exist')
    assert response.status_code == 404
    assert response.get_json()['success'] is False


def test_unknown_page_returns_the_client(anon):
    response = anon.get('/does-not-exist')
    assert response.status_code == 404
    assert b'<!DOCTYPE html>' in response.data


def test_wrong_method_is_405(employee):
    response = employee.put('/api/items')
    assert response.status_code == 405
    assert response.get_json()['error'] == 'Method not allowed'


def test_errors_never_leak_internals(employee):
    """Error bodies carry a fixed message and nothing else."""
    body = employee.get('/api/requests/424242').get_json()
    assert set(body) == {'success', 'error'}
    for leak in ('Traceback', 'SELECT', 'sqlalchemy', 'app.py', 'line '):
        assert leak not in body['error']


# --------------------------------------------------------------------- storage

def test_markup_in_a_display_name_is_stored_verbatim(employee, flask_app):
    """Stored as given: the client renders it with textContent."""
    from models import User
    payload = '<img src=x onerror=alert(1)>'
    user = db.session.query(User).filter_by(
        username=EMPLOYEE['username']).one()
    user.display_name = payload
    db.session.commit()

    created = employee.post('/api/requests', json={
        'items': [{'item_id': 1, 'quantity': 1}],
    }).get_json()['data']
    assert created['employee_name'] == payload


def test_timestamps_are_utc_labelled(employee, raise_request):
    created = raise_request(employee)
    assert created['request_date'].endswith('+00:00')
