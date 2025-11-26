"""
Database models for Purchase Request & Approval System
Following SOLID principles with clear separation of concerns
"""
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
from enum import Enum

db = SQLAlchemy()


class RequestStatus(Enum):
    """Enum for request status - type-safe approach"""
    PENDING = "Pending"
    APPROVED = "Approved"
    REJECTED = "Rejected"


class ItemMaster(db.Model):
    """
    Item Master table storing available items with their rates
    Single Responsibility: Manages item catalog
    """
    __tablename__ = 'item_master'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False, unique=True)
    rate = db.Column(db.Float, nullable=False)
    description = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        """Convert model to dictionary for JSON serialization"""
        return {
            'id': self.id,
            'name': self.name,
            'rate': self.rate,
            'description': self.description
        }


class PurchaseRequest(db.Model):
    """
    Purchase Request table storing request header information
    Single Responsibility: Manages purchase request lifecycle
    """
    __tablename__ = 'purchase_request'

    id = db.Column(db.Integer, primary_key=True)
    employee_name = db.Column(db.String(200), nullable=False)
    request_date = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(20), default=RequestStatus.PENDING.value)
    total_amount = db.Column(db.Float, default=0.0)
    remarks = db.Column(db.String(500))
    approved_by = db.Column(db.String(200))
    approved_date = db.Column(db.DateTime)

    # Relationship with items
    items = db.relationship('PurchaseRequestItem', backref='purchase_request',
                           lazy=True, cascade='all, delete-orphan')

    def calculate_total(self):
        """Calculate total amount from all items"""
        self.total_amount = sum(item.total_price for item in self.items)
        return self.total_amount

    def to_dict(self, include_items=True):
        """Convert model to dictionary for JSON serialization"""
        result = {
            'id': self.id,
            'employee_name': self.employee_name,
            'request_date': self.request_date.isoformat() if self.request_date else None,
            'status': self.status,
            'total_amount': round(self.total_amount, 2),
            'remarks': self.remarks,
            'approved_by': self.approved_by,
            'approved_date': self.approved_date.isoformat() if self.approved_date else None
        }

        if include_items:
            result['items'] = [item.to_dict() for item in self.items]

        return result


class PurchaseRequestItem(db.Model):
    """
    Purchase Request Items table storing line items
    Single Responsibility: Manages individual items in a request
    """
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

    # Relationship to fetch item details
    item = db.relationship('ItemMaster', backref='purchase_items')

    def calculate_total_price(self):
        """Calculate total price for this line item"""
        self.total_price = self.quantity * self.rate
        return self.total_price

    def to_dict(self):
        """Convert model to dictionary for JSON serialization"""
        return {
            'id': self.id,
            'item_id': self.item_id,
            'item_name': self.item.name if self.item else None,
            'quantity': self.quantity,
            'rate': round(self.rate, 2),
            'total_price': round(self.total_price, 2)
        }
