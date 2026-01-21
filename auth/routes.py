"""
Authentication routes: login, logout, register
"""
from flask import Blueprint, request, render_template, redirect, url_for, session, flash, jsonify
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from database.db import get_db_connection
from utils.helpers import log_audit

auth_bp = Blueprint('auth', __name__, url_prefix='/auth')

# =========================================================
# DECORATORS
# =========================================================
def login_required(f):
    """Decorator to check if user is logged in"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please login to access this page.', 'error')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

def token_required(f):
    """Decorator to check if valid token exists in session"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_email' not in session:
            flash('Please access this page through the confirmation link sent to your email.', 'error')
            return redirect(url_for('access_denied'))
        return f(*args, **kwargs)
    return decorated_function

# =========================================================
# USER REGISTRATION
# =========================================================
def register():
    if request.method == 'POST':
        name = request.form.get('name')
        company_name = request.form.get('company_name')
        email = request.form.get('email')
        phone = request.form.get('phone')
        password = request.form.get('password')

        # Basic validation
        if not all([name, company_name, email, phone, password]):
            flash('All fields are required.', 'error')
            return render_template('register.html')

        if len(password) < 6:
            flash('Password must be at least 6 characters long.', 'error')
            return render_template('register.html')

        # Hash the password
        password_hash = generate_password_hash(password)

        conn = get_db_connection()
        if not conn:
            flash('Database connection failed. Please try again later.', 'error')
            return render_template('register.html')

        try:
            cursor = conn.cursor()

            # Check if email already exists
            cursor.execute("SELECT id FROM registrations WHERE email = ?", (email,))
            if cursor.fetchone():
                flash('This email is already registered.', 'error')
                conn.close()
                return render_template('register.html')

            # Insert new registration
            cursor.execute("""
                INSERT INTO registrations 
                (name, company_name, email, phone, password_hash, created_at)
                VALUES (?, ?, ?, ?, ?, GETDATE())
            """, (name, company_name, email, phone, password_hash))

            conn.commit()
            conn.close()

            # Log the registration
            log_audit(email, 'User Registered', 'Registration')

            flash('Registration successful! You can now contact admin for approval or log in if auto-approved.', 'success')
            return redirect(url_for('login'))

        except Exception as e:
            print(f"Registration error: {e}")
            conn.close()
            flash('An error occurred during registration. Please try again.', 'error')
            return render_template('register.html')

    # GET request - show form
    return render_template('register.html')


# =========================================================
# ADMIN/SUPER ADMIN LOGIN
# =========================================================
def login():
    """Super Admin and Admin login with lockout logic"""
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        from utils.helpers import get_ip_address
        ip_address = get_ip_address()

        try:
            conn = get_db_connection()
            cursor = conn.cursor()

            # Query for user and lockout status
            cursor.execute("""
                SELECT id, name, email, role, status, password, 
                       failed_attempts, last_failed_attempt
                FROM users
                WHERE email = ?
            """, (email,))

            user = cursor.fetchone()

            if user:
                user_id, name, user_email, role, status, db_password, \
                failed_attempts, last_failed_attempt = user
                
                # Handle None values for existing users
                failed_attempts = failed_attempts or 0
                
                # Check for account lockout (15 minute lockout after 5 attempts)
                if failed_attempts >= 5 and last_failed_attempt:
                    from datetime import datetime, timedelta
                    lockout_time = last_failed_attempt + timedelta(minutes=15)
                    if datetime.now() < lockout_time:
                        conn.close()
                        log_audit(email, 'Login Blocked (Lockout)', 'Authentication', 
                                  None, ip_address, f"Attempts: {failed_attempts}")
                        flash("Account temporarily locked due to multiple failed attempts. Please try again in 15 minutes.", "error")
                        return render_template('login.html')

                # Check plain password
                if db_password == password:
                    if status != 'Active':
                        conn.close()
                        flash("Your account is inactive. Please contact system administrator.", "error")
                        return render_template('login.html')

                    # Success: Reset failed attempts
                    cursor.execute("UPDATE users SET failed_attempts = 0, last_failed_attempt = NULL WHERE id = ?", (user_id,))
                    conn.commit()
                    conn.close()

                    # Set session
                    session['user_id'] = user_id
                    session['user_name'] = name
                    session['email'] = user_email
                    session['role'] = role

                    log_audit(user_email, 'Logged in', 'Authentication', None, ip_address)
                    flash(f"Welcome {name}", "success")

                    # Redirect based on role
                    if role == 'Super Admin':
                        return redirect(url_for('super_admin'))
                    elif role == 'Admin':
                        return redirect(url_for('admin_user_management'))
                    elif role == 'User':
                        return redirect(url_for('admin.admin_dashboard'))
                else:
                    # Failure: Increment failed attempts
                    cursor.execute("""
                        UPDATE users 
                        SET failed_attempts = failed_attempts + 1, 
                            last_failed_attempt = GETDATE() 
                        WHERE id = ?
                    """, (user_id,))
                    conn.commit()
                    conn.close()
                    log_audit(email, 'Failed Login', 'Authentication', None, ip_address)
            else:
                # User not found (no update needed, just log)
                log_audit(email, 'Failed Login (User Not Found)', 'Authentication', None, ip_address)

            flash("Invalid credentials.", "error")
            return render_template('login.html')

        except Exception as e:
            print("Login error:", e)
            flash("A system error occurred. Please try again later.", "error")
            return render_template('login.html')

    return render_template('login.html')


# =========================================================
# LOGOUT
# =========================================================
def logout():
    """Clear session and logout"""
    user_email = session.get('email') or session.get('user_email')
    
    if user_email:
        log_audit(user_email, 'Logged out', 'Session')
    
    session.clear()
    flash('You have been logged out successfully.', 'info')
    return redirect(url_for('login'))


# Export decorators and functions for use in other modules
__all__ = ['auth_bp', 'login_required', 'token_required', 'login', 'register', 'logout']
