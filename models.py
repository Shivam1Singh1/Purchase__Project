"""SQLAlchemy models for the Purchase Request & Approval System."""

from datetime import datetime, timezone
from enum import Enum

from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

MAX_NAME_LENGTH = 200
MAX_DESCRIPTION_LENGTH = 500
MAX_REMARKS_LENGTH = 500

# Guards against a single line item overflowing the request total.
MAX_QUANTITY = 1_000_000

# Ceiling on a catalogue rate, for the same reason.
MAX_RATE = 10_000_000

MAX_USERNAME_LENGTH = 64
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_HASH_LENGTH = 256


def utcnow():
    """Timezone-aware UTC now, used for all stored timestamps."""
    return datetime.now(timezone.utc)


def to_iso_utc(value):
    """Serialise a datetime as an unambiguous UTC ISO-8601 string."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


class UserRole(Enum):
    """What a signed-in account is allowed to do."""

    EMPLOYEE = "employee"
    APPROVER = "approver"

    @classmethod
    def values(cls):
        return [member.value for member in cls]


class User(db.Model):
    __tablename__ = 'user'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(MAX_USERNAME_LENGTH), nullable=False,
                         unique=True, index=True)
    display_name = db.Column(db.String(MAX_NAME_LENGTH), nullable=False)
    password_hash = db.Column(db.String(MAX_PASSWORD_HASH_LENGTH),
                              nullable=False)
    role = db.Column(db.String(20), default=UserRole.EMPLOYEE.value,
                     nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    last_login_at = db.Column(db.DateTime)

    def set_password(self, password):
        """Hash and store a password. The plaintext is never persisted."""
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        """Constant-time comparison against the stored hash."""
        if not self.password_hash:
            return False
        return check_password_hash(self.password_hash, password)

    @property
    def is_approver(self):
        return self.role == UserRole.APPROVER.value

    def to_dict(self):
        """Public shape of an account. The hash is never included."""
        return {
            'id': self.id,
            'username': self.username,
            'display_name': self.display_name,
            'role': self.role,
            'is_approver': self.is_approver,
        }


class RequestStatus(Enum):
    PENDING = "Pending"
    APPROVED = "Approved"
    REJECTED = "Rejected"

    @classmethod
    def values(cls):
        return [member.value for member in cls]


class ItemMaster(db.Model):
    __tablename__ = 'item_master'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(MAX_NAME_LENGTH), nullable=False, unique=True)
    rate = db.Column(db.Float, nullable=False)
    description = db.Column(db.String(MAX_DESCRIPTION_LENGTH))
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'rate': round(self.rate, 2),
            'description': self.description,
            'is_active': bool(self.is_active),
        }


class PurchaseRequest(db.Model):
    __tablename__ = 'purchase_request'

    id = db.Column(db.Integer, primary_key=True)
    # The account that raised it.
    employee_id = db.Column(db.Integer, db.ForeignKey('user.id'), index=True)
    # Display snapshot of the raiser's name, taken from the session at submission.
    employee_name = db.Column(db.String(MAX_NAME_LENGTH), nullable=False)
    request_date = db.Column(db.DateTime, default=utcnow, index=True)
    status = db.Column(db.String(20), default=RequestStatus.PENDING.value,
                       nullable=False, index=True)
    total_amount = db.Column(db.Float, default=0.0, nullable=False)
    # The employee's justification, written once at submission.
    remarks = db.Column(db.String(MAX_REMARKS_LENGTH))
    approved_by_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    approved_by = db.Column(db.String(MAX_NAME_LENGTH))
    approved_date = db.Column(db.DateTime)
    # The approver's note, attached when the request is approved or rejected.
    decision_remarks = db.Column(db.String(MAX_REMARKS_LENGTH))

    items = db.relationship('PurchaseRequestItem', backref='purchase_request',
                            lazy='selectin', cascade='all, delete-orphan')

    employee = db.relationship('User', foreign_keys=[employee_id])
    approver = db.relationship('User', foreign_keys=[approved_by_id])

    @property
    def is_pending(self):
        return self.status == RequestStatus.PENDING.value

    def calculate_total(self):
        """Derive the request total from its line items."""
        self.total_amount = sum(item.total_price for item in self.items)
        return self.total_amount

    def to_dict(self, include_items=True):
        result = {
            'id': self.id,
            'employee_id': self.employee_id,
            'employee_name': self.employee_name,
            'request_date': to_iso_utc(self.request_date),
            'status': self.status,
            'total_amount': round(self.total_amount or 0.0, 2),
            'remarks': self.remarks,
            'approved_by': self.approved_by,
            'approved_date': to_iso_utc(self.approved_date),
            'decision_remarks': self.decision_remarks,
            'item_count': len(self.items),
        }

        if include_items:
            result['items'] = [item.to_dict() for item in self.items]

        return result


class PurchaseRequestItem(db.Model):
    __tablename__ = 'purchase_request_item'

    id = db.Column(db.Integer, primary_key=True)
    purchase_request_id = db.Column(db.Integer,
                                    db.ForeignKey('purchase_request.id'),
                                    nullable=False)
    item_id = db.Column(db.Integer,
                        db.ForeignKey('item_master.id'),
                        nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    rate = db.Column(db.Float, nullable=False)
    total_price = db.Column(db.Float, nullable=False)

    # eager-loaded because to_dict() always resolves the item name
    item = db.relationship('ItemMaster', backref='purchase_items',
                           lazy='joined')

    def calculate_total_price(self):
        self.total_price = self.quantity * self.rate
        return self.total_price

    def to_dict(self):
        return {
            'id': self.id,
            'item_id': self.item_id,
            'item_name': self.item.name if self.item else None,
            'quantity': self.quantity,
            'rate': round(self.rate, 2),
            'total_price': round(self.total_price, 2),
        }
