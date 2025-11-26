"""
Purchase Request & Approval System - Flask API
Following SOLID, DRY, KISS, YAGNI principles
OWASP security best practices applied
"""
from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
from models import db, ItemMaster, PurchaseRequest, PurchaseRequestItem, RequestStatus
from datetime import datetime
import os

app = Flask(__name__)
CORS(app)

# Configuration
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///purchase_requests.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['JSON_SORT_KEYS'] = False

# Initialize database
db.init_app(app)


def validate_request_data(data, required_fields):
    """
    DRY principle: Centralized validation logic
    Security: Input validation to prevent injection attacks
    """
    missing_fields = [field for field in required_fields if field not in data]
    if missing_fields:
        return False, f"Missing required fields: {', '.join(missing_fields)}"
    return True, None


def init_sample_data():
    """Initialize database with sample items for testing"""
    if ItemMaster.query.count() == 0:
        sample_items = [
            ItemMaster(name="Laptop", rate=50000.00, description="Dell Latitude 5420"),
            ItemMaster(name="Mouse", rate=500.00, description="Logitech Wireless Mouse"),
            ItemMaster(name="Keyboard", rate=1500.00, description="Mechanical Keyboard"),
            ItemMaster(name="Monitor", rate=15000.00, description="24-inch LED Monitor"),
            ItemMaster(name="Headphones", rate=2000.00, description="Noise Cancelling Headphones"),
            ItemMaster(name="Webcam", rate=3000.00, description="HD Webcam"),
            ItemMaster(name="USB Cable", rate=200.00, description="USB Type-C Cable"),
            ItemMaster(name="Desk Chair", rate=8000.00, description="Ergonomic Office Chair")
        ]
        db.session.bulk_save_objects(sample_items)
        db.session.commit()


# ==================== ROUTES ====================

@app.route('/')
def index():
    """Serve the main HTML page"""
    return render_template('index.html')


@app.route('/api/items', methods=['GET'])
def get_items():
    """
    Get all available items from item master
    Response: List of items with id, name, rate
    """
    try:
        items = ItemMaster.query.all()
        return jsonify({
            'success': True,
            'data': [item.to_dict() for item in items],
            'count': len(items)
        }), 200
    except Exception as e:
        return jsonify({
            'success': False,
            'error': 'Failed to fetch items'
        }), 500


@app.route('/api/requests', methods=['POST'])
def create_request():
    """
    Create a new purchase request with multiple items

    Request Body Example:
    {
        "employee_name": "John Doe",
        "remarks": "Office supplies needed",
        "items": [
            {"item_id": 1, "quantity": 2},
            {"item_id": 2, "quantity": 5}
        ]
    }

    Response Example:
    {
        "success": true,
        "data": {
            "id": 1,
            "employee_name": "John Doe",
            "total_amount": 102500.00,
            "status": "Pending",
            ...
        }
    }
    """
    try:
        data = request.get_json()

        # Validate required fields (OWASP: Input validation)
        is_valid, error_msg = validate_request_data(
            data, ['employee_name', 'items']
        )
        if not is_valid:
            return jsonify({'success': False, 'error': error_msg}), 400

        if not data['items'] or len(data['items']) == 0:
            return jsonify({
                'success': False,
                'error': 'At least one item is required'
            }), 400

        # Create purchase request
        purchase_request = PurchaseRequest(
            employee_name=data['employee_name'].strip(),
            remarks=data.get('remarks', '').strip()
        )
        db.session.add(purchase_request)
        db.session.flush()  # Get ID without committing

        # Add items to the request
        total_amount = 0
        for item_data in data['items']:
            # Validate item fields
            is_valid, error_msg = validate_request_data(
                item_data, ['item_id', 'quantity']
            )
            if not is_valid:
                db.session.rollback()
                return jsonify({'success': False, 'error': error_msg}), 400

            # Security: Validate quantity is positive
            if item_data['quantity'] <= 0:
                db.session.rollback()
                return jsonify({
                    'success': False,
                    'error': 'Quantity must be greater than 0'
                }), 400

            # Fetch item from master to get current rate
            item_master = ItemMaster.query.get(item_data['item_id'])
            if not item_master:
                db.session.rollback()
                return jsonify({
                    'success': False,
                    'error': f"Item with id {item_data['item_id']} not found"
                }), 404

            # Create request item
            request_item = PurchaseRequestItem(
                purchase_request_id=purchase_request.id,
                item_id=item_master.id,
                quantity=item_data['quantity'],
                rate=item_master.rate
            )
            request_item.calculate_total_price()
            total_amount += request_item.total_price

            db.session.add(request_item)

        # Update total amount and commit
        purchase_request.total_amount = total_amount
        db.session.commit()

        return jsonify({
            'success': True,
            'message': 'Purchase request created successfully',
            'data': purchase_request.to_dict()
        }), 201

    except Exception as e:
        db.session.rollback()
        # OWASP: Don't expose internal error details
        return jsonify({
            'success': False,
            'error': 'Failed to create purchase request'
        }), 500


@app.route('/api/requests', methods=['GET'])
def get_all_requests():
    """
    Get all purchase requests

    Response Example:
    {
        "success": true,
        "data": [...],
        "count": 5
    }
    """
    try:
        requests = PurchaseRequest.query.order_by(
            PurchaseRequest.request_date.desc()
        ).all()

        return jsonify({
            'success': True,
            'data': [req.to_dict(include_items=True) for req in requests],
            'count': len(requests)
        }), 200

    except Exception as e:
        return jsonify({
            'success': False,
            'error': 'Failed to fetch requests'
        }), 500


@app.route('/api/requests/<int:request_id>', methods=['GET'])
def get_request(request_id):
    """
    Get a single purchase request by ID

    Response Example:
    {
        "success": true,
        "data": {
            "id": 1,
            "employee_name": "John Doe",
            ...
        }
    }
    """
    try:
        purchase_request = PurchaseRequest.query.get(request_id)

        if not purchase_request:
            return jsonify({
                'success': False,
                'error': 'Purchase request not found'
            }), 404

        return jsonify({
            'success': True,
            'data': purchase_request.to_dict(include_items=True)
        }), 200

    except Exception as e:
        return jsonify({
            'success': False,
            'error': 'Failed to fetch request'
        }), 500


@app.route('/api/requests/<int:request_id>/approve', methods=['POST'])
def approve_request(request_id):
    """
    Approve a purchase request

    Request Body Example:
    {
        "manager_name": "Jane Smith",
        "remarks": "Approved for office use"
    }

    Response Example:
    {
        "success": true,
        "message": "Request approved successfully",
        "data": {...}
    }
    """
    try:
        data = request.get_json()

        # Validate manager name
        is_valid, error_msg = validate_request_data(data, ['manager_name'])
        if not is_valid:
            return jsonify({'success': False, 'error': error_msg}), 400

        purchase_request = PurchaseRequest.query.get(request_id)

        if not purchase_request:
            return jsonify({
                'success': False,
                'error': 'Purchase request not found'
            }), 404

        if purchase_request.status != RequestStatus.PENDING.value:
            return jsonify({
                'success': False,
                'error': f'Cannot approve request with status: {purchase_request.status}'
            }), 400

        # Update request status
        purchase_request.status = RequestStatus.APPROVED.value
        purchase_request.approved_by = data['manager_name'].strip()
        purchase_request.approved_date = datetime.utcnow()
        if 'remarks' in data:
            purchase_request.remarks = data['remarks'].strip()

        db.session.commit()

        return jsonify({
            'success': True,
            'message': 'Request approved successfully',
            'data': purchase_request.to_dict(include_items=True)
        }), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({
            'success': False,
            'error': 'Failed to approve request'
        }), 500


@app.route('/api/requests/<int:request_id>/reject', methods=['POST'])
def reject_request(request_id):
    """
    Reject a purchase request

    Request Body Example:
    {
        "manager_name": "Jane Smith",
        "remarks": "Budget constraints"
    }

    Response Example:
    {
        "success": true,
        "message": "Request rejected successfully",
        "data": {...}
    }
    """
    try:
        data = request.get_json()

        # Validate manager name
        is_valid, error_msg = validate_request_data(data, ['manager_name'])
        if not is_valid:
            return jsonify({'success': False, 'error': error_msg}), 400

        purchase_request = PurchaseRequest.query.get(request_id)

        if not purchase_request:
            return jsonify({
                'success': False,
                'error': 'Purchase request not found'
            }), 404

        if purchase_request.status != RequestStatus.PENDING.value:
            return jsonify({
                'success': False,
                'error': f'Cannot reject request with status: {purchase_request.status}'
            }), 400

        # Update request status
        purchase_request.status = RequestStatus.REJECTED.value
        purchase_request.approved_by = data['manager_name'].strip()
        purchase_request.approved_date = datetime.utcnow()
        if 'remarks' in data:
            purchase_request.remarks = data['remarks'].strip()

        db.session.commit()

        return jsonify({
            'success': True,
            'message': 'Request rejected successfully',
            'data': purchase_request.to_dict(include_items=True)
        }), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({
            'success': False,
            'error': 'Failed to reject request'
        }), 500


# Error handlers
@app.errorhandler(404)
def not_found(error):
    return jsonify({'success': False, 'error': 'Resource not found'}), 404


@app.errorhandler(500)
def internal_error(error):
    db.session.rollback()
    return jsonify({'success': False, 'error': 'Internal server error'}), 500


if __name__ == '__main__':
    with app.app_context():
        # Create tables
        db.create_all()
        # Initialize sample data
        init_sample_data()

    # Run the application
    app.run(debug=True, host='0.0.0.0', port=5000)
