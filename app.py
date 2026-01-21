"""
Flask application factory and entry point
Loads config, initializes extensions, and registers blueprints
"""
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from dotenv import load_dotenv
import os
import atexit
from apscheduler.schedulers.background import BackgroundScheduler
from auth.routes import login_required
from database.db import get_db_connection
from utils.helpers import log_audit
from urllib.parse import unquote
from datetime import datetime

load_dotenv()




# =========================================================
# APPLICATION FACTORY
# =========================================================
def create_app(config_class=None):
    """Application factory function"""
    app = Flask(__name__)
    app.secret_key = os.getenv('SECRET_KEY', 'your-secure-secret-key-change-this')
    
    # Configuration for URL generation and session security
    server_name = os.getenv('SERVER_NAME', None)
    if server_name and server_name not in ['0.0.0.0:5000', '0.0.0.0']:
        app.config['SERVER_NAME'] = server_name
    
    app.config.update(
        PREFERRED_URL_SCHEME=os.getenv('PREFERRED_URL_SCHEME', 'http'),
        APPLICATION_ROOT=os.getenv('APPLICATION_ROOT', '/'),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=False,  # Set to True in production with HTTPS
        SESSION_COOKIE_SAMESITE='Lax',
        PERMANENT_SESSION_LIFETIME=1800  # 30 minute session timeout
    )
    
    # Make sessions permanent to respect PERMANENT_SESSION_LIFETIME
    @app.before_request
    def make_session_permanent():
        session.permanent = True
    
    # =========================================================
    # SCHEDULER CONFIGURATION
    # =========================================================
    from apscheduler.schedulers.background import BackgroundScheduler
    import atexit
    
    # Initialize and start the scheduler
    scheduler = BackgroundScheduler()
    scheduler.start()
    app.scheduler = scheduler  # Make scheduler available as app.scheduler
    
    # Store app instance for scheduler
    app.scheduler_app = app
    
    # Shut down the scheduler when exiting the app
    atexit.register(lambda: scheduler.shutdown())
    
    # Import and initialize the scheduler
    from reminders.scheduler import init_scheduler
    init_scheduler(app)
    
    # =========================================================
    # REGISTER BLUEPRINTS
    # =========================================================
    from auth.routes import auth_bp
    from admin.routes import admin_bp
    from confirmations.routes import confirmations_bp
    from responses.routes import responses_bp
    from reminders.scheduler import reminders_bp
    
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(confirmations_bp)
    app.register_blueprint(responses_bp)
    app.register_blueprint(reminders_bp)
    
    # =========================================================
    # MAIN APP ROUTES (NOT IN BLUEPRINTS)
    # =========================================================
    
    # Register the app-level routes from auth blueprint
    from auth.routes import login, register, logout
    
    app.add_url_rule('/', 'index', login, methods=['GET', 'POST'])
    app.add_url_rule('/login', 'login', login, methods=['GET', 'POST'])
    app.add_url_rule('/register', 'register', register, methods=['GET', 'POST'])
    app.add_url_rule('/logout', 'logout', logout, methods=['GET'])
    
    # =========================================================
    # SUPER ADMIN ROUTES
    # =========================================================
    @app.route('/super-admin/dashboard')
    @login_required
    def super_admin():
        """Super admin dashboard"""
        if session.get('role') != 'Super Admin':
            flash("Unauthorized access", "error")
            return redirect(url_for('login'))

        conn = get_db_connection()
        cursor = conn.cursor()

        # User Stats
        cursor.execute("""
            SELECT
                SUM(CASE WHEN role = 'Super Admin' THEN 1 ELSE 0 END) AS super_admin,
                SUM(CASE WHEN role = 'Admin' THEN 1 ELSE 0 END) AS admin,
                SUM(CASE WHEN role = 'User' THEN 1 ELSE 0 END) AS user_count,
                COUNT(*) AS total
            FROM users
            WHERE status = 'Active'
        """)

        row = cursor.fetchone()
        stats = {
            "super_admin": row[0] or 0,
            "admin": row[1] or 0,
            "user": row[2] or 0,
            "total": row[3] or 0
        }

        # Get list of all users for the filter dropdown
        cursor.execute("SELECT id, name, email FROM users ORDER BY name")
        all_users = [{"id": u[0], "name": u[1], "email": u[2]} for u in cursor.fetchall()]

        # Get the selected user ID from the request
        selected_user_id = request.args.get('user_id')
        
        # Get batches for the selected user if a user is selected
        batches = []
        if selected_user_id and selected_user_id != 'all':
            cursor.execute("SELECT email FROM users WHERE id = ?", (selected_user_id,))
            user_email = cursor.fetchone()
            if user_email:
                cursor.execute("""
                    SELECT DISTINCT batch 
                    FROM email_confirmations 
                    WHERE users_email = ? AND batch IS NOT NULL
                    ORDER BY batch
                """, (user_email[0],))
                batches = [row[0] for row in cursor.fetchall() if row[0]]

        # First, get the user's email if a user is selected
        user_email_filter = ""
        batch_filter = ""
        params = []

        if selected_user_id and selected_user_id != 'all':
            cursor.execute("SELECT email FROM users WHERE id = ?", (selected_user_id,))
            user_email = cursor.fetchone()
            if user_email:
                user_email_filter = " AND users_email = ?"
                params.append(user_email[0])
                
                # Get batch filter if provided
                batch_filter_val = request.args.get('batch')
                if batch_filter_val and batch_filter_val != 'all':
                    batch_filter = " AND batch = ?"
                    params.append(batch_filter_val)

        # Build the email stats query
        email_stats_query = f"""
            WITH email_stats AS (
                SELECT 
                    email,
                    COUNT(*) as email_count,
                    MAX(CASE WHEN replied = 1 THEN 1 ELSE 0 END) as has_replied
                FROM email_confirmations
                WHERE 1=1
                {user_email_filter}
                {batch_filter}
                GROUP BY email
            )
            SELECT 
                SUM(email_count) AS total_emails,
                COUNT(*) AS emails_sent,
                SUM(has_replied) AS replies_received,
                SUM(CASE WHEN has_replied = 0 THEN 1 ELSE 0 END) AS pending_replies
            FROM email_stats
        """
        
        cursor.execute(email_stats_query, params)
        email_row = cursor.fetchone()
        
        stats.update({
            "total_emails": email_row[0] or 0,
            "emails_sent": email_row[1] or 0,
            "replies_received": email_row[2] or 0,
            "pending_replies": email_row[3] or 0,
            "selected_user_id": selected_user_id or 'all'
        })

        # All Users
        cursor.execute("""
            SELECT id, name, email, designation, role, status, created_at
            FROM users
            ORDER BY created_at DESC
        """)

        users = []
        for u in cursor.fetchall():
            users.append({
                "id": u[0],
                "name": u[1],
                "email": u[2],
                "designation": u[3],
                "role": u[4],
                "status": u[5],
                "created_at": u[6].strftime("%d-%b-%Y") if u[6] else ""
            })

        conn.close()

        return render_template("super_admin.html", 
                           stats=stats, 
                           users=users, 
                           all_users=all_users, 
                           selected_user_id=selected_user_id or 'all',
                           batches=batches,
                           selected_batch=request.args.get('batch', 'all'))
    

    @app.route('/get_user_batches')
    @login_required
    def get_user_batches():
        """Get batches for a specific user"""
        if session.get('role') not in ['Super Admin', 'Admin']:
            return jsonify({"error": "Unauthorized"}), 403
            
        user_id = request.args.get('user_id')
        if not user_id:
            return jsonify({"error": "User ID is required"}), 400
            
        conn = get_db_connection()
        cursor = conn.cursor()
        
        try:
            # Get user email
            cursor.execute("SELECT email FROM users WHERE id = ?", (user_id,))
            user_email = cursor.fetchone()
            
            if not user_email:
                return jsonify({"error": "User not found"}), 404
                
            # Get batches for this user
            cursor.execute("""
                SELECT DISTINCT batch 
                FROM email_confirmations 
                WHERE users_email = ? AND batch IS NOT NULL
                ORDER BY batch
            """, (user_email[0],))
            
            batches = [row[0] for row in cursor.fetchall() if row[0]]
            return jsonify({"batches": batches})
            
        except Exception as e:
            print(f"Error getting batches: {e}")
            return jsonify({"error": str(e)}), 500
        finally:
            conn.close()
    
    # =========================================================
    # ADMIN USER MANAGEMENT ROUTE
    # =========================================================
    @app.route('/admin-user-management')
    @login_required
    def admin_user_management():
        """Admin user management page - can only create/manage Users"""
        if session.get('role') != 'Admin':
            flash("Unauthorized access", "error")
            return redirect(url_for('login'))

        conn = get_db_connection()
        cursor = conn.cursor()

        # Get current admin's email and role
        admin_email = session.get('email')
        admin_role = session.get('role')

        # Base where clause for isolation
        user_where = "WHERE role = 'User'"
        user_params = []
        
        if admin_role == 'Admin':
            user_where += " AND created_by = ?"
            user_params.append(admin_email)

        # Get list of all users for the email statistics filter dropdown (with isolation)
        cursor.execute(f"SELECT id, name, email FROM users {user_where} ORDER BY name", user_params)
        all_users = [{"id": u[0], "name": u[1], "email": u[2]} for u in cursor.fetchall()]

        # Get the selected user ID from the request
        selected_user_id = request.args.get('user_id')
        
        # Get batches for the selected user if a user is selected
        batches = []
        if selected_user_id and selected_user_id != 'all':
            cursor.execute("SELECT email FROM users WHERE id = ?", (selected_user_id,))
            user_email = cursor.fetchone()
            if user_email:
                cursor.execute("""
                    SELECT DISTINCT batch 
                    FROM email_confirmations 
                    WHERE users_email = ? AND batch IS NOT NULL
                    ORDER BY batch
                """, (user_email[0],))
                batches = [row[0] for row in cursor.fetchall() if row[0]]

        # First, get the user's email if a user is selected
        user_email_filter = ""
        batch_filter = ""
        params = []

        if selected_user_id and selected_user_id != 'all':
            cursor.execute("SELECT email FROM users WHERE id = ?", (selected_user_id,))
            user_email = cursor.fetchone()
            if user_email:
                user_email_filter = " AND users_email = ?"
                params.append(user_email[0])
                
                # Get batch filter if provided
                batch_filter_val = request.args.get('batch')
                if batch_filter_val and batch_filter_val != 'all':
                    batch_filter = " AND batch = ?"
                    params.append(batch_filter_val)

        # Build the email stats query
        email_stats_query = f"""
            WITH email_stats AS (
                SELECT 
                    email,
                    COUNT(*) as email_count,
                    MAX(CASE WHEN replied = 1 THEN 1 ELSE 0 END) as has_replied
                FROM email_confirmations
                WHERE 1=1
                {user_email_filter}
                {batch_filter}
                GROUP BY email
            )
            SELECT 
                SUM(email_count) AS total_emails,
                COUNT(*) AS emails_sent,
                SUM(has_replied) AS replies_received,
                SUM(CASE WHEN has_replied = 0 THEN 1 ELSE 0 END) AS pending_replies
            FROM email_stats
        """
        
        cursor.execute(email_stats_query, params)
        email_row = cursor.fetchone()
        
        stats = {
            "total_emails": email_row[0] or 0,
            "emails_sent": email_row[1] or 0,
            "replies_received": email_row[2] or 0,
            "pending_replies": email_row[3] or 0,
            "selected_user_id": selected_user_id or 'all',
            "super_admin": 0,  # Not relevant for admin
            "admin": 0,  # Not relevant for admin
            "user": 0,  # Will be calculated below
            "total": 0  # Will be calculated below
        }

        # Get filtered Users based on isolation
        cursor.execute(f"""
            SELECT id, name, email, designation, role, status, created_at
            FROM users
            {user_where}
            ORDER BY created_at DESC
        """, user_params)

        users = []
        for u in cursor.fetchall():
            users.append({
                "id": u[0],
                "name": u[1],
                "email": u[2],
                "designation": u[3],
                "role": u[4],
                "status": u[5],
                "created_at": u[6].strftime("%d-%b-%Y") if u[6] else ""
            })

        stats["user"] = len(users)
        stats["total"] = len(users)

        conn.close()

        return render_template("admin_user_creating_page.html", 
                           stats=stats, 
                           users=users, 
                           all_users=all_users, 
                           selected_user_id=selected_user_id or 'all',
                           batches=batches,
                           selected_batch=request.args.get('batch', 'all'))
    
    # =========================================================
    # USER MANAGEMENT ROUTES (FOR SUPER ADMIN)
    # =========================================================
    @app.route('/add-user', methods=['POST'])
    @login_required
    def add_user():
        """Add new user - Super Admin and Admin"""
        user_role = session.get('role')
        
        if user_role not in ['Super Admin', 'Admin']:
            flash("Unauthorized", "error")
            return redirect(url_for('login'))

        name = request.form.get('name')
        email = request.form.get('email')
        password = request.form.get('password')
        designation = request.form.get('designation')
        role = request.form.get('role')
        status = request.form.get('status')
        
        # Role-based validation
        if user_role == 'Admin':
            # Admin can only create Users
            if role != 'User':
                flash("Admins can only create User accounts", "error")
                return redirect(url_for('admin_user_management'))
            
            # Get Admin's AWS credentials from database to inherit
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("""
                SELECT aws_access_key_id, aws_secret_access_key, aws_region, ses_source_domain
                FROM users
                WHERE email = ?
            """, (session.get('email'),))
            admin_creds = cursor.fetchone()
            conn.close()
            
            if not admin_creds:
                flash("Admin credentials not found", "error")
                return redirect(url_for('admin_user_management'))
            
            # Inherit AWS credentials from Admin
            aws_access_key_id = admin_creds[0]
            aws_secret_access_key = admin_creds[1]
            aws_region = admin_creds[2]
            ses_source_domain = admin_creds[3]
            
            # Only SES source name can be customized
            ses_source_name = request.form.get('ses_source_name')
        else:
            # Super Admin can set custom AWS credentials
            aws_access_key_id = request.form.get('aws_access_key_id')
            aws_secret_access_key = request.form.get('aws_secret_access_key')
            aws_region = request.form.get('aws_region')
            ses_source_name = request.form.get('ses_source_name')
            ses_source_domain = request.form.get('ses_source_domain')

        try:
            conn = get_db_connection()
            cursor = conn.cursor()

            # Check if email already exists
            cursor.execute("SELECT id FROM users WHERE email = ?", (email,))
            existing = cursor.fetchone()
            
            if existing:
                flash("Email already exists!", "error")
                conn.close()
                redirect_url = url_for('admin_user_management') if user_role == 'Admin' else url_for('super_admin')
                return redirect(redirect_url)

            cursor.execute("""
                INSERT INTO users 
                (name, email, password, designation, role, status, 
                 aws_access_key_id, aws_secret_access_key, aws_region, 
                 ses_source_name, ses_source_domain, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, GETDATE())
            """, (name, email, password, designation, role, status,
                  aws_access_key_id, aws_secret_access_key, aws_region,
                  ses_source_name, ses_source_domain, session.get('email')))

            conn.commit()
            conn.close()

            log_audit(session.get('email'), 'Added New User', 'User Management', None, email, name)

            flash("User added successfully", "success")
            redirect_url = url_for('admin_user_management') if user_role == 'Admin' else url_for('super_admin')
            return redirect(redirect_url)
        
        except Exception as e:
            flash(f"Error adding user: {str(e)}", "error")
            redirect_url = url_for('admin_user_management') if user_role == 'Admin' else url_for('super_admin')
            return redirect(redirect_url)

    @app.route('/get_user/<int:user_id>')
    @login_required
    def get_user(user_id):
        """Get user details by ID - For edit modal"""
        user_role = session.get('role')
        
        if user_role not in ['Super Admin', 'Admin']:
            return jsonify({"error": "Unauthorized"}), 403

        try:
            conn = get_db_connection()
            cursor = conn.cursor()

            cursor.execute("""
                SELECT id, name, email, designation, role, status,
                       aws_access_key_id, aws_secret_access_key, aws_region,
                       ses_source_name, ses_source_domain
                FROM users
                WHERE id = ?
            """, (user_id,))

            u = cursor.fetchone()
            conn.close()

            if not u:
                return jsonify({"error": "User not found"}), 404
            
            # Admin can only view User details
            if user_role == 'Admin' and u[4] != 'User':
                return jsonify({"error": "Unauthorized to view this user"}), 403

            return jsonify({
                "id": u[0],
                "name": u[1],
                "email": u[2],
                "designation": u[3],
                "role": u[4],
                "status": u[5],
                "aws_access_key_id": u[6] or "",
                "aws_secret_access_key": u[7] or "",
                "aws_region": u[8] or "",
                "ses_source_name": u[9] or "",
                "ses_source_domain": u[10] or ""
            })
        
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route('/edit_user', methods=['POST'])
    @login_required
    def edit_user():
        """Edit existing user - Super Admin and Admin"""
        user_role = session.get('role')
        
        if user_role not in ['Super Admin', 'Admin']:
            flash("Unauthorized", "error")
            return redirect(url_for('login'))

        user_id = request.form.get('user_id')
        name = request.form.get('name')
        email = request.form.get('email')
        designation = request.form.get('designation')
        role = request.form.get('role')
        status = request.form.get('status')
        password = request.form.get('password')
        
        # Role-based validation
        if user_role == 'Admin':
            # Admin can only edit Users
            if role != 'User':
                flash("Admins can only edit User accounts", "error")
                return redirect(url_for('admin_user_management'))
            
            # Get Admin's AWS credentials to maintain inheritance
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("""
                SELECT aws_access_key_id, aws_secret_access_key, aws_region, ses_source_domain
                FROM users
                WHERE email = ?
            """, (session.get('email'),))
            admin_creds = cursor.fetchone()
            conn.close()
            
            if not admin_creds:
                flash("Admin credentials not found", "error")
                return redirect(url_for('admin_user_management'))
            
            # Inherit AWS credentials from Admin (cannot be changed)
            aws_access_key_id = admin_creds[0]
            aws_secret_access_key = admin_creds[1]
            aws_region = admin_creds[2]
            ses_source_domain = admin_creds[3]
            
            # Only SES source name can be updated
            ses_source_name = request.form.get('ses_source_name')
        else:
            # Super Admin can update AWS credentials
            aws_access_key_id = request.form.get('aws_access_key_id')
            aws_secret_access_key = request.form.get('aws_secret_access_key')
            aws_region = request.form.get('aws_region')
            ses_source_name = request.form.get('ses_source_name')
            ses_source_domain = request.form.get('ses_source_domain')

        try:
            conn = get_db_connection()
            cursor = conn.cursor()

            if password:
                # Update with new password
                cursor.execute("""
                    UPDATE users
                    SET name=?, email=?, designation=?, role=?, status=?, password=?,
                        aws_access_key_id=?, aws_secret_access_key=?, aws_region=?,
                        ses_source_name=?, ses_source_domain=?
                    WHERE id=?
                """, (name, email, designation, role, status, password,
                       aws_access_key_id, aws_secret_access_key, aws_region,
                       ses_source_name, ses_source_domain, user_id))
            else:
                # Update without changing password
                cursor.execute("""
                    UPDATE users
                    SET name=?, email=?, designation=?, role=?, status=?,
                        aws_access_key_id=?, aws_secret_access_key=?, aws_region=?,
                        ses_source_name=?, ses_source_domain=?
                    WHERE id=?
                """, (name, email, designation, role, status,
                       aws_access_key_id, aws_secret_access_key, aws_region,
                       ses_source_name, ses_source_domain, user_id))

            conn.commit()
            conn.close()

            log_audit(session.get('email'), 'Updated User', 'User Management', user_id, email, name)

            flash("User updated successfully", "success")
            redirect_url = url_for('admin_user_management') if user_role == 'Admin' else url_for('super_admin')
            return redirect(redirect_url)
        
        except Exception as e:
            flash(f"Error updating user: {str(e)}", "error")
            redirect_url = url_for('admin_user_management') if user_role == 'Admin' else url_for('super_admin')
            return redirect(redirect_url)

    @app.route('/delete_user/<int:user_id>')
    @login_required
    def delete_user(user_id):
        """Delete user - Super Admin can delete anyone, Admin can only delete their created users"""
        user_role = session.get('role')
        user_email = session.get('email')
        
        if user_role not in ['Super Admin', 'Admin']:
            flash("Unauthorized", "error")
            return redirect(url_for('login'))

        try:
            conn = get_db_connection()
            cursor = conn.cursor()

            # Get user info and check ownership if Admin
            cursor.execute("SELECT name, email, role, created_by FROM users WHERE id = ?", (user_id,))
            target_user = cursor.fetchone()
            
            if not target_user:
                flash("User not found", "error")
                conn.close()
                redirect_url = url_for('admin_user_management') if user_role == 'Admin' else url_for('super_admin')
                return redirect(redirect_url)

            target_name, target_email, target_role, created_by = target_user
            
            # Admin can only delete 'User' role accounts they created
            if user_role == 'Admin':
                if target_role != 'User' or created_by != user_email:
                    flash("Unauthorized to delete this user", "error")
                    conn.close()
                    return redirect(url_for('admin_user_management'))
                
            # Perform cascading deletion of user-associated data
            # 1. Delete reminder logs / email logs linked to this user's confirmations
            cursor.execute("""
                DELETE FROM email_logs 
                WHERE confirmation_id IN (SELECT id FROM email_confirmations WHERE users_email = ?)
            """, (target_email,))

            # 2. Delete confirmation responses linked to this user's confirmations
            cursor.execute("""
                DELETE FROM confirmation_responses 
                WHERE request_id IN (SELECT id FROM email_confirmations WHERE users_email = ?)
            """, (target_email,))

            # 3. Delete individual email confirmations
            cursor.execute("DELETE FROM email_confirmations WHERE users_email = ?", (target_email,))

            # 4. Delete email campaigns created by this user
            cursor.execute("DELETE FROM email_campaigns WHERE created_by = ?", (target_email,))

            # 5. Delete audit logs for this user (optional, but keeps DB clean)
            cursor.execute("DELETE FROM audit_logs WHERE user_email = ?", (target_email,))

            # 6. Finally, delete the user account
            cursor.execute("DELETE FROM users WHERE id = ?", (user_id,))
            
            conn.commit()
            
            log_audit(user_email, 'Deleted User and All Data', 'User Management', user_id, target_email, target_name)
            
            flash("User and all associated data deleted successfully", "success")
            conn.close()
            
            redirect_url = url_for('admin_user_management') if user_role == 'Admin' else url_for('super_admin')
            return redirect(redirect_url)
        
        except Exception as e:
            flash(f"Error deleting user: {str(e)}", "error")
            redirect_url = url_for('admin_user_management') if user_role == 'Admin' else url_for('super_admin')
            return redirect(redirect_url)
    
    # =========================================================
    # CONFIRMATION FLOW PAGES
    # =========================================================
    @app.route('/confirmation-instructions')
    def confirmation_instructions():
        """Confirmation flow - instructions page"""
        return render_template('confirmation_instructions.html')
    
    @app.route('/confirmer-info')
    def confirmer_info():
        """Confirmation flow - confirmer info page"""
        return render_template('confirmer_info.html')
    
    @app.route('/confirmation-decision')
    def confirmation_decision():
        """Confirmation flow - decision page"""
        return render_template('confirmation_decision.html')
    
    # =========================================================
    # ACCESS DENIED PAGE
    # =========================================================
    @app.route('/access-denied')
    def access_denied():
        return render_template('access_denied.html'), 403
    
    # =========================================================
    # API: TEST SES CONNECTION
    # =========================================================
    @app.route('/api/test-ses', methods=['GET'])
    @login_required
    def test_ses():
        """Test AWS SES configuration"""
        from email_service.mailer import ses_client
        
        if session.get('role') not in ['Admin', 'Super Admin']:
            return jsonify({"success": False, "message": "Unauthorized"}), 403
        
        if not ses_client:
            return jsonify({
                "success": False,
                "message": "SES client not initialized. Check AWS credentials."
            })
        
        try:
            # Try to get SES send quota
            response = ses_client.get_send_quota()
            
            return jsonify({
                "success": True,
                "message": "AWS SES connection successful",
                "quota": {
                    "max_24_hour_send": response['Max24HourSend'],
                    "max_send_rate": response['MaxSendRate'],
                    "sent_last_24_hours": response['SentLast24Hours']
                }
            })
        except Exception as e:
            return jsonify({
                "success": False,
                "message": f"SES connection failed: {str(e)}"
            })
    
    # =========================================================
    # API: GET FILTERED RECORDS (Total, Sent, Replied, Pending)
    # =========================================================
    @app.route('/api/records/<filter_type>')
    @login_required
    def get_filtered_records(filter_type):
        """Get filtered records based on type: total, sent, replied, pending"""
        if session.get('role') not in ['Admin', 'Super Admin', 'User']:
            return jsonify({"error": "Unauthorized"}), 403

        user_email = session.get('email')
        batch_name = request.args.get('batch', 'all')  # Get batch filter from query parameter
        
        conn = get_db_connection()
        cursor = conn.cursor()

        try:
            # Decode batch name if provided
            batch_name_decoded = None
            if batch_name and batch_name != 'all':
                batch_name_decoded = unquote(batch_name)
            
            # Build query based on filter type and batch
            base_where = "WHERE users_email = ?"
            if batch_name_decoded:
                base_where += " AND batch = ?"
            
            if filter_type == "total":
                where_clause = base_where
                params = (user_email, batch_name_decoded) if batch_name_decoded else (user_email,)
            elif filter_type == "sent":
                where_clause = base_where + " AND email_sent = 1"
                params = (user_email, batch_name_decoded) if batch_name_decoded else (user_email,)
            elif filter_type == "replied":
                where_clause = base_where + " AND replied = 1"
                params = (user_email, batch_name_decoded) if batch_name_decoded else (user_email,)
            elif filter_type == "pending":
                where_clause = base_where + " AND replied = 0"
                params = (user_email, batch_name_decoded) if batch_name_decoded else (user_email,)
            else:
                conn.close()
                return jsonify({"success": False, "error": "Invalid filter type"}), 400

            cursor.execute(f"""
                SELECT
                    ec.id,
                    ec.entity_name,
                    ec.entity_pan,
                    ec.party_name,
                    ec.email,
                    ec.amount,
                    ec.start_date,
                    ec.end_date,
                    ec.confirmation_type,
                    ec.branch_details,
                    ec.remarks,
                    ec.email_sent,
                    ec.replied,
                    ec.reply_status,
                    ec.created_at,
                    ec.batch,
                    ec.total_amount,
                    ec.updated_amount,
                    ec.cr_dr,
                    ISNULL(rd.total_additions, 0) as total_additions,
                    ISNULL(rd.total_subtractions, 0) as total_subtractions
                FROM email_confirmations ec
                LEFT JOIN reconciliation_data rd ON ec.id = rd.confirmation_id
                {where_clause.replace('users_email', 'ec.users_email').replace('batch', 'ec.batch').replace('email_sent', 'ec.email_sent').replace('replied', 'ec.replied')}
                ORDER BY ec.created_at DESC
            """, params)

            records = []
            for row in cursor.fetchall():
                records.append({
                    "id": row[0],
                    "entity_name": row[1] or "",
                    "entity_pan": row[2] or "",
                    "party_name": row[3] or "",
                    "email": row[4] or "",
                    "amount": float(row[5]) if row[5] else 0,
                    "start_date": row[6].strftime("%d-%b-%Y") if row[6] else "",
                    "end_date": row[7].strftime("%d-%b-%Y") if row[7] else "",
                    "confirmation_type": row[8] or "",
                    "branch_details": row[9] or "",
                    "remarks": row[10] or "",
                    "email_sent": bool(row[11]),
                    "replied": bool(row[12]),
                    "reply_status": row[13] or "",
                    "created_at": row[14].strftime("%d-%b-%Y %H:%M") if row[14] else "",
                    "batch": row[15] or "",
                    "total_amount": float(row[16]) if row[16] else 0,
                    "updated_amount": float(row[17]) if row[17] else 0,
                    "cr_dr": row[18] or "",
                    "total_additions": float(row[19]) if row[19] else 0,
                    "total_subtractions": float(row[20]) if row[20] else 0
                })

            conn.close()
            return jsonify({"success": True, "records": records, "filter_type": filter_type})

        except Exception as e:
            if conn:
                conn.close()
            return jsonify({"success": False, "error": str(e)}), 500

    # =========================================================
    # API: DOWNLOAD FILTERED RECORDS AS CSV
    # =========================================================
    @app.route('/api/download-records/<filter_type>')
    @login_required
    def download_filtered_records(filter_type):
        """Download filtered records as CSV"""
        from flask import Response
        import io
        import csv
        
        if session.get('role') not in ['Admin', 'Super Admin']:
            return jsonify({"error": "Unauthorized"}), 403

        user_email = session.get('email')
        batch_name = request.args.get('batch', 'all')  # Get batch filter from query parameter
        
        conn = get_db_connection()
        cursor = conn.cursor()

        try:
            # Decode batch name if provided
            batch_name_decoded = None
            if batch_name and batch_name != 'all':
                batch_name_decoded = unquote(batch_name)
            
            # Build query based on filter type and batch
            base_where = "WHERE users_email = ?"
            if batch_name_decoded:
                base_where += " AND batch = ?"
            
            if filter_type == "total":
                where_clause = base_where
                params = (user_email, batch_name_decoded) if batch_name_decoded else (user_email,)
                filename = "all_records"
            elif filter_type == "sent":
                where_clause = base_where + " AND email_sent = 1"
                params = (user_email, batch_name_decoded) if batch_name_decoded else (user_email,)
                filename = "sent_records"
            elif filter_type == "replied":
                where_clause = base_where + " AND replied = 1"
                params = (user_email, batch_name_decoded) if batch_name_decoded else (user_email,)
                filename = "replied_records"
            elif filter_type == "pending":
                where_clause = base_where + " AND replied = 0"
                params = (user_email, batch_name_decoded) if batch_name_decoded else (user_email,)
                filename = "pending_records"
            else:
                conn.close()
                return jsonify({"success": False, "error": "Invalid filter type"}), 400

            cursor.execute(f"""
                SELECT
                    ec.batch,
                    ec.entity_name,
                    ec.entity_pan,
                    ec.party_name,
                    ec.email,
                    ec.amount,
                    ec.start_date,
                    ec.end_date,
                    ec.confirmation_type,
                    ec.branch_details,
                    ec.remarks,
                    CASE WHEN ec.email_sent = 1 THEN 'Yes' ELSE 'No' END AS email_sent,
                    CASE WHEN ec.replied = 1 THEN 'Yes' ELSE 'No' END AS replied,
                    ec.reply_status,
                    ec.created_at,
                    ec.total_amount,
                    ec.updated_amount,
                    ec.cr_dr,
                    ISNULL(rd.total_additions, 0) as total_additions,
                    ISNULL(rd.total_subtractions, 0) as total_subtractions
                FROM email_confirmations ec
                LEFT JOIN reconciliation_data rd ON ec.id = rd.confirmation_id
                {where_clause.replace('users_email', 'ec.users_email').replace('batch', 'ec.batch').replace('email_sent', 'ec.email_sent').replace('replied', 'ec.replied')}
                ORDER BY ec.created_at DESC
            """, params)

            # Create CSV content
            output = io.StringIO()
            writer = csv.writer(output)
            
            # Write header
            writer.writerow([
                'Batch', 'Entity Name', 'PAN', 'Party Name', 'Email', 'Amount as per book',
                'Start Date', 'End Date', 'Type', 'Branch', 'Remarks',
                'Email Sent', 'Replied', 'Reply Status', 'Created At',
                'Actual Difference', 'Updated Amount', 'Difference Explain'
            ])
            
            # Write data
            for row in cursor.fetchall():
                # Actual Difference = Books Amount - Updated Amount (Total Reconciled Amount)
                # Updated Amount column should show row[15] (final_total_amount)
                amount = float(row[5]) if row[5] else 0
                total_reconciled_amount = float(row[15]) if row[15] else amount
                actual_diff = amount - total_reconciled_amount
                
                writer.writerow([
                    row[0] or "",
                    row[1] or "",
                    row[2] or "",
                    row[3] or "",
                    row[4] or "",
                    row[5] or 0,
                    row[6].strftime("%d-%b-%Y") if row[6] else "",
                    row[7].strftime("%d-%b-%Y") if row[7] else "",
                    row[8] or "",
                    row[9] or "",
                    row[10] or "",
                    row[11] or "",
                    row[12] or "",
                    row[13] or "",
                    row[14].strftime("%d-%b-%Y %H:%M") if row[14] else "",
                    actual_diff, # Actual Difference
                    total_reconciled_amount, # Updated Amount (The final amount)
                    (float(row[18]) - float(row[19])) if (row[18] is not None and row[19] is not None) else 0 # Difference Explain
                ])
            
            conn.close()
            
            # Create response
            output.seek(0)
            return Response(
                output.getvalue(),
                mimetype='text/csv',
                headers={
                    'Content-Disposition': f'attachment; filename={filename}_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
                }
            )

        except Exception as e:
            if conn:
                conn.close()
            return jsonify({"success": False, "error": str(e)}), 500
    
    return app



# =========================================================
# ENTRY POINT
# =========================================================
if __name__ == '__main__':
    from database.db import get_db_connection, DB_CONFIG
    from email_service.mailer import ses_client, DEFAULT_SES_SOURCE_EMAIL, DEFAULT_AWS_REGION
    
    app = create_app()
    
    print("=" * 60)
    print("Email Confirmation System with AWS SES Integration")
    print("=" * 60)
    print(f"Database: {DB_CONFIG['database']}")
    print(f"Server: {DB_CONFIG['server']}")
    print(f"SES Region: {DEFAULT_AWS_REGION}")
    print(f"SES Source Email: {DEFAULT_SES_SOURCE_EMAIL}")
    print("=" * 60)
    
    # Test database connection
    conn = get_db_connection()
    if conn:
        print("[OK] Database connection successful!")
        conn.close()
    else:
        print("[ERROR] Database connection failed!")
    
    # Test SES connection
    if ses_client and DEFAULT_SES_SOURCE_EMAIL:
        try:
            quota = ses_client.get_send_quota()
            print(f"[OK] AWS SES connection successful!")
            print(f"  Max 24hr send: {quota['Max24HourSend']}")
            print(f"  Sent last 24hrs: {quota['SentLast24Hours']}")
        except Exception as e:
            print(f"[ERROR] AWS SES connection failed: {e}")
    else:
        print("[ERROR] AWS SES not configured")
    
    print("=" * 60)
    print("Starting Flask application on http://0.0.0.0:5000")
    print(f"[OK] Background scheduler started: {app.scheduler.running}")
    print("=" * 60)
    
    # Note: use_reloader=False is needed because the scheduler doesn't work well with Flask's reloader
    app.run(debug=True, host='0.0.0.0', port=5000, use_reloader=False)
