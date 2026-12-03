"""Catalogue management: adding, editing and retiring items."""

import pytest

from models import ItemMaster, db


def make_item(client, name='Standing Desk', rate=18000.0,
              description='Height adjustable'):
    return client.post('/api/items', json={
        'name': name, 'rate': rate, 'description': description})


# ------------------------------------------------------------- authorisation

def test_an_employee_cannot_add_an_item(employee):
    response = make_item(employee)
    assert response.status_code == 403


def test_an_employee_cannot_edit_an_item(employee, catalogue):
    response = employee.post('/api/items/%d' % catalogue[0]['id'], json={})
    # POST is not routed on this path; the PATCH below is the real check.
    assert response.status_code in (403, 405)

    response = employee.patch(
'/api/items/%d' % catalogue[0]['id'],
        json={'rate': 1})
    assert response.status_code == 403


def test_a_signed_out_caller_cannot_add_an_item(anon):
    assert make_item(anon).status_code == 401


def test_adding_an_item_needs_a_csrf_token(approver):
    response = approver.post('/api/items', csrf=False, json={
        'name': 'Sneaky', 'rate': 1})
    assert response.status_code == 419


# -------------------------------------------------------------------- create

def test_an_approver_can_add_an_item(approver):
    response = make_item(approver)
    created = response.get_json()['data']

    assert response.status_code == 201
    assert created['name'] == 'Standing Desk'
    assert created['rate'] == pytest.approx(18000.0)
    assert created['description'] == 'Height adjustable'
    assert created['is_active'] is True


def test_a_new_item_is_immediately_selectable(approver, employee):
    created = make_item(approver).get_json()['data']

    names = [item['name'] for item in
             employee.get('/api/items').get_json()['data']]
    assert 'Standing Desk' in names

    ordered = employee.post('/api/requests', json={
        'items': [{'item_id': created['id'], 'quantity': 2}]})
    assert ordered.status_code == 201
    assert ordered.get_json()['data']['total_amount'] == pytest.approx(36000.0)


def test_duplicate_names_are_refused(approver):
    make_item(approver)
    response = make_item(approver, name='standing desk')
    assert response.status_code == 409
    assert 'already exists' in response.get_json()['error']


@pytest.mark.parametrize('payload, fragment', [
    ({'rate': 10}, 'Item name is required'),
    ({'name': '   ', 'rate': 10}, 'Item name is required'),
    ({'name': 'A' * 201, 'rate': 10}, '200 characters'),
    ({'name': 'A'}, 'Rate is required'),
    ({'name': 'A', 'rate': 'abc'}, 'Rate must be a number'),
    ({'name': 'A', 'rate': None}, 'Rate must be a number'),
    ({'name': 'A', 'rate': True}, 'Rate must be a number'),
    ({'name': 'A', 'rate': -1}, 'must not be negative'),
    ({'name': 'A', 'rate': 10 ** 9}, 'must not exceed'),
    ({'name': 'A', 'rate': 10, 'description': 'D' * 501}, '500 characters'),
])
def test_create_validates_its_input(approver, payload, fragment):
    response = approver.post('/api/items', json=payload)
    assert response.status_code == 400
    assert fragment in response.get_json()['error']


def test_a_free_item_is_allowed(approver):
    response = approver.post('/api/items', json={'name': 'Loaner', 'rate': 0})
    assert response.status_code == 201
    assert response.get_json()['data']['rate'] == 0


# -------------------------------------------------------------------- update

def test_an_approver_can_edit_an_item(approver, catalogue):
    item = catalogue[0]
    response = approver.patch(
'/api/items/%d' % item['id'],
        json={'name': 'Renamed', 'rate': 99.5, 'description': 'New blurb'})

    updated = response.get_json()['data']
    assert response.status_code == 200
    assert updated['name'] == 'Renamed'
    assert updated['rate'] == pytest.approx(99.5)
    assert updated['description'] == 'New blurb'


def test_a_partial_edit_leaves_other_fields_alone(approver, catalogue):
    item = catalogue[0]
    updated = approver.patch(
'/api/items/%d' % item['id'], json={'rate': 42}).get_json()['data']

    assert updated['rate'] == pytest.approx(42)
    assert updated['name'] == item['name']
    assert updated['description'] == item['description']


def test_editing_a_rate_never_reprices_an_existing_request(
        approver, employee, raise_request, catalogue):
    created = raise_request(employee)
    original = created['total_amount']

    approver.patch('/api/items/%d' % catalogue[0]['id'], json={'rate': 1})

    fetched = approver.get('/api/requests/%d' % created['id']) \
        .get_json()['data']
    assert fetched['total_amount'] == pytest.approx(original)


def test_renaming_cannot_collide(approver, catalogue):
    response = approver.patch(
'/api/items/%d' % catalogue[0]['id'],
        json={'name': catalogue[1]['name'].upper()})
    assert response.status_code == 409


def test_renaming_to_its_own_name_is_fine(approver, catalogue):
    response = approver.patch(
'/api/items/%d' % catalogue[0]['id'],
        json={'name': catalogue[0]['name']})
    assert response.status_code == 200


def test_editing_an_unknown_item_is_404(approver):
    response = approver.patch(
'/api/items/424242', json={'rate': 1})
    assert response.status_code == 404


def test_an_empty_edit_is_rejected(approver, catalogue):
    response = approver.patch(
'/api/items/%d' % catalogue[0]['id'], json={})
    assert response.status_code == 400
    assert 'Nothing to update' in response.get_json()['error']


# -------------------------------------------------------------------- retire

def retire(client, item_id, active=False):
    return client.patch(
'/api/items/%d' % item_id, json={'is_active': active})


def test_retiring_hides_an_item_from_the_picker(approver, employee,
                                                catalogue):
    item = catalogue[0]
    assert retire(approver, item['id']).status_code == 200

    visible = [row['id'] for row in
               employee.get('/api/items').get_json()['data']]
    assert item['id'] not in visible


def test_a_retired_item_cannot_be_ordered(approver, employee, catalogue):
    item = catalogue[0]
    retire(approver, item['id'])

    response = employee.post('/api/requests', json={
        'items': [{'item_id': item['id'], 'quantity': 1}]})
    assert response.status_code == 409
    assert 'no longer available' in response.get_json()['error']
    assert employee.get('/api/requests').get_json()['count'] == 0


def test_retiring_keeps_existing_requests_readable(approver, employee,
                                                   raise_request, catalogue):
    """The row stays, so a request that already uses it still resolves."""
    created = raise_request(employee)
    retire(approver, catalogue[0]['id'])

    fetched = employee.get('/api/requests/%d' % created['id']) \
        .get_json()['data']
    assert fetched['items'][0]['item_name'] == catalogue[0]['name']
    assert fetched['total_amount'] == pytest.approx(created['total_amount'])


def test_a_retired_item_can_be_restored(approver, employee, catalogue):
    item = catalogue[0]
    retire(approver, item['id'])
    assert retire(approver, item['id'], active=True).status_code == 200

    visible = [row['id'] for row in
               employee.get('/api/items').get_json()['data']]
    assert item['id'] in visible


def test_only_an_approver_sees_retired_items(approver, employee, catalogue):
    retire(approver, catalogue[0]['id'])

    managed = approver.get('/api/items?include_retired=1').get_json()['data']
    assert any(not row['is_active'] for row in managed)

    # The flag is ignored for an employee, not honoured.
    theirs = employee.get('/api/items?include_retired=1').get_json()['data']
    assert all(row['is_active'] for row in theirs)


@pytest.mark.parametrize('value', ['maybe', 2, None, []])
def test_the_active_flag_is_validated(approver, catalogue, value):
    response = approver.patch(
'/api/items/%d' % catalogue[0]['id'], json={'is_active': value})
    assert response.status_code == 400
    assert 'true or false' in response.get_json()['error']


def test_retiring_is_a_flag_not_a_delete(approver, catalogue, flask_app):
    """Nothing is removed from the table."""
    before = db.session.query(ItemMaster).count()
    retire(approver, catalogue[0]['id'])
    assert db.session.query(ItemMaster).count() == before
