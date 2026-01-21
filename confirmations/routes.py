"""
Email confirmations routes: confirm link, verify email, customer dashboard, confirm action, file operations
"""
from flask import Blueprint, request, jsonify, render_template, redirect, url_for, session, flash, send_file, send_from_directory
from database.db import get_db_connection
from utils.helpers import log_audit, log_activity
from auth.routes import login_required, token_required
import base64
import os
from datetime import datetime
from werkzeug.utils import secure_filename
import json

confirmations_bp = Blueprint('confirmations', __name__)

# =========================================================
# CUSTOMER PORTAL - EMAIL CONFIRMATION LINK (DIRECT ACCESS)
# =========================================================
@confirmations_bp.route('/confirm/<token>')
def confirm_link(token):
    """Handle confirmation link - Show email verification page"""
    try:
        # Decode token to get confirmation ID
        try:
            conf_id = int(base64.b64decode(token).decode('utf-8'))
        except Exception as decode_error:
            print(f"Token decode error: {decode_error}")
            return """
                <html>
                <head><title>Invalid Link</title></head>
                <body style="font-family: Arial; text-align: center; padding: 50px;">
                    <h2>Invalid or Expired Confirmation Link</h2>
                    <p>The confirmation link you clicked is invalid or has expired.</p>
                    <p>Please contact support for assistance.</p>
                </body>
                </html>
            """, 400
        
        # Connect to database
        conn = get_db_connection()
        if not conn:
            return """
                <html>
                <head><title>Database Error</title></head>
                <body style="font-family: Arial; text-align: center; padding: 50px;">
                    <h2>Database Connection Error</h2>
                    <p>Unable to connect to the database. Please try again later.</p>
                </body>
                </html>
            """, 500
        
        cursor = conn.cursor()
        
        # Get confirmation details using confirmation ID
        cursor.execute("""
            SELECT id, email, entity_name, party_name, amount, 
                   campaign_id, replied, users_email, entity_pan,
                   confirmation_type, branch_details, remarks, created_at
            FROM email_confirmations
            WHERE id = ?
        """, (conf_id,))
        
        result = cursor.fetchone()
        
        if not result:
            conn.close()
            return """
                <html>
                <head><title>Not Found</title></head>
                <body style="font-family: Arial; text-align: center; padding: 50px;">
                    <h2>Confirmation Record Not Found</h2>
                    <p>We could not find your confirmation details in our system.</p>
                    <p>Please contact support for assistance.</p>
                </body>
                </html>
            """, 404
        
        # Extract confirmation details
        (conf_id, db_email, entity_name, party_name, amount, campaign_id, 
         replied, users_email, entity_pan, confirmation_type, 
         branch_details, remarks, created_at) = result
        
        conn.close()
        
        # Store token in session temporarily for verification
        session['pending_token'] = token
        session['pending_conf_id'] = conf_id
        
        # Show email verification page instead of direct access
        return render_template('confirm_email.html', 
                             token=token,
                             decoded_email='')  # Don't pre-fill email for security
        
    except Exception as e:
        print(f"Error processing confirmation link: {e}")
        import traceback
        traceback.print_exc()
        return """
            <html>
            <head><title>Error</title></head>
            <body style="font-family: Arial; text-align: center; padding: 50px;">
                <h2>Error Processing Confirmation</h2>
                <p>An error occurred while processing your confirmation link.</p>
                <p>Please try again or contact support for assistance.</p>
            </body>
            </html>
        """, 500


# =========================================================
# EMAIL VERIFICATION - SECURE ACCESS
# =========================================================
@confirmations_bp.route('/verify-email', methods=['POST'])
def verify_email_access():
    """Verify email address matches the confirmation record"""
    try:
        token = request.form.get('token')
        entered_email = request.form.get('email', '').strip().lower()
        
        if not token or not entered_email:
            flash('Please provide both token and email address.', 'error')
            return redirect(url_for('confirmations.confirm_link', token=token))
        
        # Decode token to get confirmation ID
        try:
            conf_id = int(base64.b64decode(token).decode('utf-8'))
        except Exception as decode_error:
            print(f"Token decode error: {decode_error}")
            flash('Invalid or expired confirmation link.', 'error')
            return redirect(url_for('confirmations.confirm_link', token=token))
        
        # Connect to database
        conn = get_db_connection()
        if not conn:
            flash('Database connection error. Please try again later.', 'error')
            return redirect(url_for('confirmations.confirm_link', token=token))
        
        cursor = conn.cursor()
        
        # Get confirmation details and verify email matches
        cursor.execute("""
            SELECT id, email, entity_name, party_name, amount, 
                   campaign_id, replied, users_email, entity_pan, party_pan,
                   confirmation_type, branch_details, remarks, created_at
            FROM email_confirmations
            WHERE id = ? AND LOWER(email) = ?
        """, (conf_id, entered_email))
        
        result = cursor.fetchone()
        
        if not result:
            conn.close()
            flash('Email address does not match the confirmation record. Please enter the email address where you received the confirmation link.', 'error')
            return redirect(url_for('confirmations.confirm_link', token=token))
        
        # Extract confirmation details
        (conf_id, db_email, entity_name, party_name, amount, campaign_id, 
         replied, users_email, entity_pan, party_pan, confirmation_type, 
         branch_details, remarks, created_at) = result
        
        # Store in session - only after email verification
        email_confirmations = {
            'id': conf_id,
            'email': db_email,
            'users_email': users_email,
            'name': entity_name,
            'entity_name': entity_name,
            'entity_pan': entity_pan,
            'pan': entity_pan,
            'party_name': party_name,
            'party_pan': party_pan,
            'receivers_name': party_name,
            'amount': amount,
            'campaign_id': campaign_id,
            'replied': replied,
            'confirmation_type': confirmation_type,
            'branch_details': branch_details,
            'remarks': remarks,
            'created_at': created_at,
            'date': created_at
        }
        
        session['user_email'] = db_email
        session['token'] = token
        session['email_confirmations'] = email_confirmations
        
        # Clear pending session data
        session.pop('pending_token', None)
        session.pop('pending_conf_id', None)
        
        # Log access
        try:
            log_activity(
                db_email,
                'Portal Accessed via Confirmation Link (Email Verified)',
                'Customer',
                entity_name,
                'Customer',
                db_email
            )
            
            log_audit(db_email, 'Direct Portal Access (Email Verified)', 'Access', conf_id)
        except Exception as log_error:
            print(f"Logging error: {log_error}")
        
        conn.close()
        
        # Redirect to customer dashboard after successful verification
        return redirect(url_for('confirmations.customer_dashboard'))
        
    except Exception as e:
        print(f"Error verifying email: {e}")
        import traceback
        traceback.print_exc()
        flash('An error occurred during email verification. Please try again.', 'error')
        token = request.form.get('token', '')
        if token:
            return redirect(url_for('confirmations.confirm_link', token=token))
        else:
            return """
                <html>
                <head><title>Error</title></head>
                <body style="font-family: Arial; text-align: center; padding: 50px;">
                    <h2>Error Processing Verification</h2>
                    <p>An error occurred while verifying your email address.</p>
                    <p>Please try again or contact support for assistance.</p>
                </body>
                </html>
            """, 500


# ========================================================= 
# CUSTOMER DASHBOARD
# =========================================================
@confirmations_bp.route('/customer_dashboard')
@token_required
def customer_dashboard():
    user_email = session.get('user_email')
    
    try:
        conn = get_db_connection()
        if not conn:
            return "Database connection error", 500
            
        cursor = conn.cursor()
        
        # Get user confirmation details - Use specific ID from session if available
        conf_id = session.get('email_confirmations', {}).get('id')
        
        query = """
            SELECT 
                ec.id,
                ec.entity_name,
                ec.entity_pan,
                ec.party_name,
                ec.party_pan,
                ec.email,
                ec.amount,
                ec.confirmation_type,
                ec.branch_details,
                ec.remarks,
                ec.created_at,
                ec.start_date,
                ec.end_date,
                ISNULL(cr.confirmed_amount, ec.amount) as confirmed_amount,
                cr.response_type,
                cr.response_remarks,
                ec.file_path,
                ec.file_name
            FROM email_confirmations ec
            LEFT JOIN confirmation_responses cr ON ec.id = cr.request_id
        """
        
        if conf_id:
            cursor.execute(query + " WHERE ec.id = ?", (conf_id,))
        else:
            cursor.execute(query + " WHERE ec.email = ? ORDER BY ec.created_at DESC", (user_email,))
        
        row = cursor.fetchone()
        
        if not row:
            conn.close()
            return "No confirmation request found", 404
        
        # Format dates for display
        # (Variables removed as they are now handled directly in the user dict)
        
        user = {
            'id': row[0],
            'entity_name': row[1],
            'entity_pan': row[2],
            'party_name': row[3],
            'party_pan': row[4],
            'email': row[5],
            'amount': float(row[6]) if row[6] else 0,
            'amount_formatted': f"{float(row[6]):,.2f}" if row[6] else "0.00",
            'confirmation_type': row[7],
            'branch_details': row[8],
            'remarks': row[9] or '',
            'created_at': row[10].strftime('%Y-%m-%d') if row[10] else 'N/A',
            'date': row[10].strftime('%Y-%m-%d') if row[10] else 'N/A',
            'receivers_name': row[3],
            'start_date': row[11].strftime('%d %b %Y') if row[11] else '31 Dec 2023',
            'end_date': row[12].strftime('%d %b %Y') if row[12] else '31 Dec 2023',
            'confirmed_amount': float(row[13]) if row[13] else (float(row[6]) if row[6] else 0),
            'file_path': row[16] or '',
            'file_name': row[17] or ''
        }
        
        # Get confirmation logs
        cursor.execute("""
            SELECT 
                activity,
                entity_role,
                name,
                email,
                ip_address,
                date_stamp
            FROM confirmation_log
            WHERE email = ?
            ORDER BY date_time DESC
        """, (user_email,))
        
        logs = []
        for log_row in cursor.fetchall():
            logs.append({
                'activity': log_row[0],
                'entity_role': log_row[1],
                'name': log_row[2],
                'email': log_row[3],
                'ip_address': log_row[4],
                'date_stamp': log_row[5].strftime('%Y-%m-%d %H:%M:%S') if log_row[5] else 'N/A'
            })
        
        conn.close()
        
        return render_template('customer_dashboard.html', 
                             user=user, 
                             user_email=user_email,
                             confirmation_logs=logs)
        
    except Exception as e:
        print(f"Error in customer_dashboard: {e}")
        import traceback
        traceback.print_exc()
        return f"Error loading dashboard: {str(e)}", 500
    
# ========================================================= 
# CONFIRM ACTION
# =========================================================
@confirmations_bp.route('/confirm', methods=['POST'])
@token_required
def confirm():
    user_email = session.get('user_email')
    data = request.get_json()
    
    option = data.get('option')  # 'A' or 'B'
    amount = data.get('amount')
    remarks = data.get('remarks', '')
    
    try:
        conn = get_db_connection()
        if not conn:
            return jsonify({'success': False, 'message': 'Database connection error'}), 500
            
        cursor = conn.cursor()
        
        # Get confirmation ID and original amount
        conf_id = session.get('email_confirmations', {}).get('id')
        
        if conf_id:
            cursor.execute("SELECT id, amount FROM email_confirmations WHERE id = ?", (conf_id,))
        else:
            cursor.execute("""
                SELECT id, amount FROM email_confirmations 
                WHERE email = ?
                ORDER BY created_at DESC
            """, (user_email,))
        
        row = cursor.fetchone()
        if not row:
            conn.close()
            return jsonify({'success': False, 'message': 'Confirmation not found'}), 404
        
        confirmation_id = row[0]
        original_amount = float(row[1]) if row[1] else 0
        
        # Check if response already exists
        cursor.execute("""
            SELECT id FROM confirmation_responses 
            WHERE request_id = ?
        """, (confirmation_id,))
        
        existing_response = cursor.fetchone()
        
        try:
            if existing_response:
                # Update existing response
                cursor.execute("""
                    UPDATE confirmation_responses
                    SET response_type = ?,
                        confirmed_amount = ?,
                        response_remarks = ?,
                        responded_by = ?,
                        responded_at = GETDATE()
                    WHERE request_id = ?
                """, (option, amount, remarks, user_email, confirmation_id))
            else:
                # Insert new response
                cursor.execute("""
                    INSERT INTO confirmation_responses 
                    (request_id, response_type, confirmed_amount, response_remarks, responded_by, responded_at)
                    VALUES (?, ?, ?, ?, ?, GETDATE())
                """, (confirmation_id, option, amount, remarks, user_email))
            
            # Calculate total_amount based on option
            # If option A: use original amount, If option B: use confirmed_amount
            if option == 'A':
                total_amount = original_amount
            else:
                total_amount = float(amount) if amount else original_amount
            
            # Update email_confirmations
            cursor.execute("""
                UPDATE email_confirmations
                SET replied = 1,
                    reply_date = GETDATE(),
                    reply_status = ?,
                    total_amount = ?,
                    updated_at = GETDATE()
                WHERE id = ?
            """, ('Confirmed' if option == 'A' else 'Disputed', total_amount, confirmation_id))
            
            # Log the confirmation activity
            log_activity(
                user_email,
                'Confirmation Submitted',
                'Confirmer',
                user_email,
                'Customer',
                user_email
            )
            
            # Log audit trail
            log_audit(
                user_email, 
                'Confirmation Submitted', 
                'Confirmation', 
                confirmation_id,
                json.dumps({'option': option, 'amount': str(amount)}), 
                remarks
            )
            
            conn.commit()
            conn.close()
            
            # If option B (disputed), redirect to reconciliation
            if option == 'B':
                return jsonify({
                    'success': True, 
                    'redirect': url_for('confirmations.reconciliation')
                })
            else:
                return jsonify({'success': True, 'message': 'Confirmation submitted successfully'})
                
        except Exception as db_error:
            conn.rollback()
            conn.close()
            print(f"Database error: {db_error}")
            import traceback
            traceback.print_exc()
            return jsonify({'success': False, 'message': f'Database error: {str(db_error)}'}), 500
        
    except Exception as e:
        print(f"Error in confirm: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'message': str(e)}), 500

# ========================================================= 
# FILE UPLOAD
# =========================================================
@confirmations_bp.route('/upload-file', methods=['POST'])
@token_required
def upload_file():
    """Upload supporting document file"""
    user_email = session.get('user_email')
    
    if 'file' not in request.files:
        return jsonify({'success': False, 'message': 'No file provided'}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({'success': False, 'message': 'No file selected'}), 400
    
    try:
        conn = get_db_connection()
        if not conn:
            return jsonify({'success': False, 'message': 'Database connection error'}), 500
        
        cursor = conn.cursor()
        
        # Get confirmation ID
        conf_id = session.get('email_confirmations', {}).get('id')
        
        if conf_id:
            cursor.execute("SELECT id FROM email_confirmations WHERE id = ?", (conf_id,))
        else:
            cursor.execute("""
                SELECT id FROM email_confirmations 
                WHERE email = ?
                ORDER BY created_at DESC
            """, (user_email,))
        
        row = cursor.fetchone()
        if not row:
            conn.close()
            return jsonify({'success': False, 'message': 'Confirmation not found'}), 404
        
        confirmation_id = row[0]
        
        # Create uploads directory if it doesn't exist
        upload_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'uploads')
        if not os.path.exists(upload_folder):
            os.makedirs(upload_folder)
        
        # Generate secure filename
        filename = secure_filename(file.filename)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        file_extension = os.path.splitext(filename)[1]
        safe_filename = f"{confirmation_id}_{timestamp}{file_extension}"
        file_path = os.path.join(upload_folder, safe_filename)
        
        # Save file
        file.save(file_path)
        
        # Update database
        cursor.execute("""
            UPDATE email_confirmations
            SET file_path = ?,
                file_name = ?,
                updated_at = GETDATE()
            WHERE id = ?
        """, (file_path, filename, confirmation_id))
        
        conn.commit()
        conn.close()
        
        # Log activity
        log_activity(
            user_email,
            'File Uploaded',
            'Confirmer',
            user_email,
            'Customer',
            user_email
        )
        
        log_audit(
            user_email,
            'File Uploaded',
            'File',
            confirmation_id,
            filename,
            None
        )
        
        return jsonify({
            'success': True,
            'message': 'File uploaded successfully',
            'file_name': filename,
            'download_url': url_for('confirmations.download_file', confirmation_id=confirmation_id)
        })
        
    except Exception as e:
        print(f"Error in upload_file: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'message': str(e)}), 500

@confirmations_bp.route('/reconciliation/upload', methods=['POST'])
@token_required
def reconciliation_upload():
    """Upload multiple files for reconciliation line items"""
    user_email = session.get('user_email')
    
    if 'file' not in request.files:
        return jsonify({'success': False, 'message': 'No file provided'}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({'success': False, 'message': 'No file selected'}), 400
        
    try:
        # Get confirmation ID
        conf_id = session.get('email_confirmations', {}).get('id')
        if not conf_id:
            return jsonify({'success': False, 'message': 'Session expired or invalid'}), 401

        # Create uploads/reconciliation directory
        base_upload_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'uploads')
        recon_upload_folder = os.path.join(base_upload_folder, 'reconciliation')
        
        if not os.path.exists(recon_upload_folder):
            os.makedirs(recon_upload_folder)
        
        # Generate secure filename
        original_filename = secure_filename(file.filename)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        file_extension = os.path.splitext(original_filename)[1]
        safe_filename = f"recon_{conf_id}_{timestamp}{file_extension}"
        file_path = os.path.join(recon_upload_folder, safe_filename)
        
        # Save file
        file.save(file_path)
        
        # We don't update email_confirmations table here.
        # The frontend will store this filename in the reconciliation JSON.
        
        return jsonify({
            'success': True,
            'file_name': original_filename,
            'stored_name': safe_filename,
            'download_url': url_for('confirmations.download_recon_file', filename=safe_filename)
        })
        
    except Exception as e:
        print(f"Error in reconciliation_upload: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

@confirmations_bp.route('/reconciliation/download/<filename>')
@token_required
def download_recon_file(filename):
    """Download a reconciliation attachment"""
    try:
        upload_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'uploads', 'reconciliation')
        return send_from_directory(upload_folder, filename)
    except Exception as e:
        return str(e), 404

# ========================================================= 
# FILE DOWNLOAD
# =========================================================
@confirmations_bp.route('/download-file/<int:confirmation_id>')
@token_required
def download_file(confirmation_id):
    """Download supporting document file"""
    user_email = session.get('user_email')
    
    try:
        conn = get_db_connection()
        if not conn:
            return "Database connection error", 500
        
        cursor = conn.cursor()
        
        # Get file information
        cursor.execute("""
            SELECT file_path, file_name
            FROM email_confirmations
            WHERE id = ? AND email = ?
        """, (confirmation_id, user_email))
        
        row = cursor.fetchone()
        conn.close()
        
        if not row or not row[0]:
            return "File not found", 404
        
        file_path = row[0]
        file_name = row[1] or 'document'
        
        if not os.path.exists(file_path):
            return "File not found on server", 404
        
        # Log download activity
        log_activity(
            user_email,
            'File Downloaded',
            'Confirmer',
            user_email,
            'Customer',
            user_email
        )
        
        return send_file(file_path, as_attachment=True, download_name=file_name)
        
    except Exception as e:
        print(f"Error in download_file: {e}")
        return f"Error downloading file: {str(e)}", 500

# ========================================================= 
# RECONCILIATION PAGE
# =========================================================
@confirmations_bp.route('/reconciliation')
@token_required
def reconciliation():
    user_email = session.get('user_email')
    
    try:
        conn = get_db_connection()
        if not conn:
            return "Database connection error", 500
            
        cursor = conn.cursor()
        
        # Get user details and amounts
        conf_id = session.get('email_confirmations', {}).get('id')
        
        query = """
            SELECT 
                ec.id,
                ec.entity_name,
                ec.amount as auditee_amount,
                ISNULL(cr.confirmed_amount, ec.amount) as confirmer_amount
            FROM email_confirmations ec
            LEFT JOIN confirmation_responses cr ON ec.id = cr.request_id
        """
        
        if conf_id:
            cursor.execute(query + " WHERE ec.id = ?", (conf_id,))
        else:
            cursor.execute(query + " WHERE ec.email = ? ORDER BY ec.created_at DESC", (user_email,))
        
        row = cursor.fetchone()
        
        if not row:
            conn.close()
            return "No confirmation found", 404
        
        confirmation_id = row[0]
        entity_name = row[1]
        auditee_amount = float(row[2]) if row[2] else 0
        confirmer_amount = float(row[3]) if row[3] else 0
        
        users = {
            'entity_name': entity_name
        }
        
        # Store confirmation_id in session for later use
        session['current_confirmation_id'] = confirmation_id
        
        conn.close()
        
        # Format amounts as strings with 2 decimal places
        auditee_amount_str = "{0:,.2f}".format(auditee_amount) if auditee_amount is not None else "0.00"
        confirmer_amount_str = "{0:,.2f}".format(confirmer_amount) if confirmer_amount is not None else "0.00"
        
        return render_template('reconciliation.html',
                             users=users,
                             auditee_amount=auditee_amount_str,
                             confirmer_amount=confirmer_amount_str)
        
    except Exception as e:
        print(f"Error in reconciliation: {e}")
        import traceback
        traceback.print_exc()
        return f"Error loading reconciliation: {str(e)}", 500

# ========================================================= 
# SUBMIT RECONCILIATION
# =========================================================
@confirmations_bp.route('/submit-reconciliation', methods=['POST'])
@token_required
def submit_reconciliation():
    user_email = session.get('user_email')
    data = request.get_json()
    
    add_rows = data.get('addRows', [])
    less_rows = data.get('lessRows', [])
    general_remark = data.get('generalRemark', '')
    
    try:
        conn = get_db_connection()
        if not conn:
            return jsonify({'success': False, 'message': 'Database connection error'}), 500
            
        cursor = conn.cursor()
        
        # Get confirmation details
        conf_id = session.get('email_confirmations', {}).get('id')
        
        query = """
            SELECT 
                ec.id,
                ec.amount as auditee_amount,
                ISNULL(cr.confirmed_amount, ec.amount) as confirmer_amount,
                ISNULL(ec.total_amount, ISNULL(cr.confirmed_amount, ec.amount)) as base_amount
            FROM email_confirmations ec
            LEFT JOIN confirmation_responses cr ON ec.id = cr.request_id
        """
        
        if conf_id:
            cursor.execute(query + " WHERE ec.id = ?", (conf_id,))
        else:
            cursor.execute(query + " WHERE ec.email = ? ORDER BY ec.created_at DESC", (user_email,))
        
        row = cursor.fetchone()
        if not row:
            conn.close()
            return jsonify({'success': False, 'message': 'Confirmation not found'}), 404
        
        confirmation_id = row[0]
        auditee_amount = float(row[1]) if row[1] else 0  # Original amount from database
        confirmer_amount = float(row[2]) if row[2] else 0
        
        # Calculate totals
        total_additions = sum(float(item.get('amount', 0)) for item in add_rows)
        total_subtractions = sum(float(item.get('amount', 0)) for item in less_rows)
        reconciled_balance = confirmer_amount + total_additions - total_subtractions
        unreconciled_difference = abs(auditee_amount - reconciled_balance)
        
        # Use the customer's stated amount from the database (which was stored in total_amount during first step)
        # We don't want to overwrite total_amount with reconciled_balance anymore
        # Fetch current total_amount to keep it consistent
        cursor.execute("SELECT total_amount FROM email_confirmations WHERE id = ?", (confirmation_id,))
        final_total_amount = cursor.fetchone()[0] or auditee_amount
        
        # Keep cr_dr for database consistency if needed, but we'll remove it from UI
        cr_dr = None
        if total_additions > total_subtractions:
            cr_dr = 'Cr'
        elif total_subtractions > total_additions:
            cr_dr = 'Dr'
        
        updated_amount = abs(total_additions - total_subtractions) # This was the old logic, we'll keep storing it but UI will use total_amount
        
        # Convert rows to JSON for storage
        add_items_json = json.dumps(add_rows)
        less_items_json = json.dumps(less_rows)
        
        try:
            # Check if reconciliation already exists for this confirmation
            cursor.execute("""
                SELECT id FROM reconciliation_data 
                WHERE confirmation_id = ? AND email = ?
            """, (confirmation_id, user_email))
            
            existing_recon = cursor.fetchone()
            
            if existing_recon:
                # Update existing reconciliation
                cursor.execute("""
                    UPDATE reconciliation_data
                    SET add_items = ?,
                        less_items = ?,
                        general_remark = ?,
                        confirmer_balance = ?,
                        auditee_balance = ?,
                        reconciled_balance = ?,
                        unreconciled_difference = ?,
                        total_additions = ?,
                        total_subtractions = ?,
                        submitted_at = GETDATE()
                    WHERE id = ?
                """, (add_items_json, less_items_json, general_remark,
                     confirmer_amount, auditee_amount, reconciled_balance,
                     unreconciled_difference, total_additions, total_subtractions,
                     existing_recon[0]))
            else:
                # Insert new reconciliation data
                cursor.execute("""
                    INSERT INTO reconciliation_data 
                    (confirmation_id, email, add_items, less_items, general_remark,
                     confirmer_balance, auditee_balance, reconciled_balance, 
                     unreconciled_difference, total_additions, total_subtractions, submitted_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, GETDATE())
                """, (confirmation_id, user_email, add_items_json, less_items_json,
                     general_remark, confirmer_amount, auditee_amount, reconciled_balance,
                     unreconciled_difference, total_additions, total_subtractions))
            
            # Log the activity
            log_activity(
                user_email,
                'Reconciliation Submitted',
                'Confirmer',
                user_email,
                'Customer',
                user_email
            )
            
            # Log audit trail
            log_audit(
                user_email, 
                'Reconciliation Submitted', 
                'Reconciliation', 
                confirmation_id,
                json.dumps({'add_count': len(add_rows), 'less_count': len(less_rows)}),
                general_remark
            )
            
            # Update email_confirmations with updated_amount, cr_dr, and total_amount
            cursor.execute("""
                UPDATE email_confirmations
                SET updated_amount = ?,
                    cr_dr = ?,
                    total_amount = ?,
                    updated_at = GETDATE()
                WHERE id = ?
            """, (updated_amount, cr_dr, final_total_amount, confirmation_id))
            
            conn.commit()
            conn.close()
            
            return jsonify({'success': True, 'message': 'Reconciliation submitted successfully'})
            
        except Exception as db_error:
            conn.rollback()
            conn.close()
            print(f"Database error: {db_error}")
            import traceback
            traceback.print_exc()
            return jsonify({'success': False, 'message': f'Database error: {str(db_error)}'}), 500
        
    except Exception as e:
        print(f"Error in submit_reconciliation: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'message': str(e)}), 500

# ========================================================= 
# DOWNLOAD GL RECORDS
# =========================================================
@confirmations_bp.route('/download_gl_records', methods=['GET'])
@token_required
def download_gl_records():
    try:
        user_email = session.get('user_email')
        if not user_email:
            return jsonify({'error': 'User not authenticated'}), 401

        conn = get_db_connection()
        cursor = conn.cursor()

        # Get ALL records for this email
        cursor.execute("""
            SELECT
                entity_name,
                entity_pan,
                party_name,
                party_pan,
                amount,
                confirmation_type,
                branch_details,
                remarks,
                created_at,
                start_date,
                end_date
            FROM email_confirmations
            WHERE email = ?
            ORDER BY created_at DESC
        """, (user_email,))

        columns = [column[0] for column in cursor.description]
        data = cursor.fetchall()

        if not data:
            conn.close()
            return jsonify({'error': 'No records found for your email'}), 404

        import pandas as pd
        from io import BytesIO

        df = pd.DataFrame.from_records(data, columns=columns)

        # Format dates
        for col in ['created_at', 'start_date', 'end_date']:
            if col in df.columns:
                df[col] = df[col].apply(lambda x: x.strftime('%Y-%m-%d %H:%M:%S') if x else '')

        output = BytesIO()
        with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
            df.to_excel(writer, index=False, sheet_name='Records')

            workbook = writer.book
            worksheet = writer.sheets['Records']

            header_format = workbook.add_format({
                'bold': True,
                'text_wrap': True,
                'valign': 'top',
                'fg_color': '#4472C4',
                'font_color': 'white',
                'border': 1
            })

            for col_num, value in enumerate(df.columns.values):
                worksheet.write(0, col_num, value, header_format)

        conn.close()

        output.seek(0)
        return send_file(
            output,
            as_attachment=True,
            download_name=f"Confirmation_Records_{user_email.split('@')[0]}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500
