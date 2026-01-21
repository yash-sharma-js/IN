"""
Common helper functions and utilities
"""
import re
from functools import wraps
from flask import request, redirect, url_for, flash, jsonify
from datetime import datetime
from database.db import get_db_connection

def get_ip_address():
    """Get user's IP address"""
    ip_address = request.remote_addr
    if request.headers.get('X-Forwarded-For'):
        ip_address = request.headers.get('X-Forwarded-For').split(',')[0].strip()
    return ip_address

def log_audit(user_email, action, category, reference_id=None, extra1=None, extra2=None):
    """Log audit trail to audit_logs table"""
    conn = get_db_connection()
    if not conn:
        return False
    
    try:
        cursor = conn.cursor()
        cursor.execute("""
            IF OBJECT_ID('audit_logs', 'U') IS NOT NULL
            BEGIN
                INSERT INTO audit_logs 
                (user_email, action, category, reference_id, extra1, extra2, created_at)
                VALUES (?, ?, ?, ?, ?, ?, GETDATE())
            END
        """, (user_email, action, category, reference_id, extra1, extra2))
        conn.commit()
        cursor.close()
        conn.close()
        return True
    except Exception as e:
        print(f"Error logging audit: {e}")
        if conn:
            conn.close()
        return False

def log_activity(user_email, activity, entity_role, name, role='Customer', email=None):
    """Log user activities to confirmation_log table"""
    conn = get_db_connection()
    if not conn:
        return False
    
    try:
        cursor = conn.cursor()
        ip_address = get_ip_address()
        
        cursor.execute("""
            INSERT INTO confirmation_log 
            (activity, entity_role, name, role, email, ip_address, date_time, date_stamp, created_at)
            VALUES (?, ?, ?, ?, ?, ?, GETDATE(), GETDATE(), GETDATE())
        """, (activity, entity_role, name, role, email or user_email, ip_address))
        conn.commit()
        cursor.close()
        conn.close()
        return True
    except Exception as e:
        print(f"Error logging activity: {e}")
        if conn:
            conn.close()
        return False

def verify_email_in_database(email):
    """Verify if email exists in email_confirmations table"""
    conn = get_db_connection()
    if not conn:
        return None
    
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM email_confirmations WHERE email = ? ORDER BY date_stamp DESC",
            (email,)
        )
        columns = [column[0] for column in cursor.description]
        row = cursor.fetchone()
        
        if row:
            email_confirmations = dict(zip(columns, row))
            cursor.close()
            conn.close()
            return email_confirmations
        
        cursor.close()
        conn.close()
        return None
    except Exception as e:
        print(f"Error verifying email: {e}")
        if conn:
            conn.close()
        return None

def validate_email(email):
    """Validate email format"""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None

def validate_phone(phone):
    """Validate phone number format"""
    pattern = r'^[\d\s\-\+\(\)]{10,}$'
    return re.match(pattern, phone) is not None

def error_response(message, status_code=400):
    """Return standardized error response"""
    return jsonify({'error': message}), status_code

def success_response(data, status_code=200):
    """Return standardized success response"""
    return jsonify(data), status_code

def format_datetime(dt, format='%Y-%m-%d %H:%M:%S'):
    """Format datetime object"""
    if isinstance(dt, datetime):
        return dt.strftime(format)
    return str(dt)
