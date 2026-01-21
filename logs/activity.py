# Activity logging and audit logs
from database.db import db
from datetime import datetime

class ConfirmationLog(db.Model):
    """Confirmation activity log"""
    __tablename__ = 'confirmation_logs'
    
    id = db.Column(db.Integer, primary_key=True)
    confirmation_id = db.Column(db.Integer, nullable=False)
    action = db.Column(db.String(100), nullable=False)
    details = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class AuditLog(db.Model):
    """Audit log for system actions"""
    __tablename__ = 'audit_logs'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=True)
    action = db.Column(db.String(100), nullable=False)
    resource_type = db.Column(db.String(100), nullable=False)
    resource_id = db.Column(db.Integer, nullable=True)
    changes = db.Column(db.Text)
    ip_address = db.Column(db.String(50))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

def log_confirmation_activity(confirmation_id, action, details=None):
    """Log confirmation activity"""
    log = ConfirmationLog(
        confirmation_id=confirmation_id,
        action=action,
        details=details
    )
    db.session.add(log)
    db.session.commit()

def log_audit_activity(user_id, action, resource_type, resource_id=None, changes=None, ip_address=None):
    """Log audit activity"""
    log = AuditLog(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        changes=changes,
        ip_address=ip_address
    )
    db.session.add(log)
    db.session.commit()
