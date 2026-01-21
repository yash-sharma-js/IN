"""
Admin routes: campaigns, uploads, dashboards, user management
"""
from flask import Blueprint, request, jsonify, render_template, redirect, url_for, session, flash, send_file
from database.db import get_db_connection
from utils.helpers import log_audit
from email_service.mailer import send_confirmation_email
from auth.routes import login_required
from datetime import datetime
from urllib.parse import unquote
import pandas as pd
import base64
import os
import json

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')

# =========================================================
# ADMIN DASHBOARD
# =========================================================
@admin_bp.route('/dashboard')
@login_required
def admin_dashboard():
    """Admin dashboard - accessible by Super Admin and Admin"""

    if session.get('role') not in ['Super Admin', 'Admin', 'User']:
        flash("Access denied. Authorized access required.", "error")
        return redirect(url_for('login'))

    user_email = session.get('email')

    conn = get_db_connection()
    cursor = conn.cursor()

    # =====================================================
    # DASHBOARD STATISTICS (FILTERED BY users_email)
    # =====================================================
    try:
        cursor.execute("""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN email_sent = 1 THEN 1 ELSE 0 END) AS sent,
                SUM(CASE WHEN replied = 1 THEN 1 ELSE 0 END) AS replied,
                SUM(CASE WHEN replied = 0 THEN 1 ELSE 0 END) AS pending,
                ISNULL(SUM(amount), 0) AS total_amount,
                ISNULL(SUM(CASE WHEN replied = 1 THEN amount ELSE 0 END), 0) AS replied_amount,
                ISNULL(SUM(CASE WHEN replied = 0 THEN amount ELSE 0 END), 0) AS pending_amount
            FROM email_confirmations
            WHERE users_email = ?
        """, (user_email,))

        row = cursor.fetchone()

        total = row[0] or 0
        sent = row[1] or 0
        replied = row[2] or 0
        pending = row[3] or 0
        total_amount = float(row[4] or 0)
        replied_amount = float(row[5] or 0)
        pending_amount = float(row[6] or 0)

    except Exception as e:
        print("Stats Error:", e)
        total = sent = replied = pending = 0
        total_amount = replied_amount = pending_amount = 0

    response_rate = round((replied / sent) * 100, 2) if sent > 0 else 0
    replied_amount_pct = round((replied_amount / total_amount) * 100, 2) if total_amount > 0 else 0
    pending_amount_pct = round((pending_amount / total_amount) * 100, 2) if total_amount > 0 else 0

    stats = {
        "total": total,
        "sent": sent,
        "replied": replied,
        "pending": pending,
        "response_rate": response_rate,
        "total_amount": total_amount,
        "replied_amount": replied_amount,
        "pending_amount": pending_amount,
        "replied_amount_pct": replied_amount_pct,
        "pending_amount_pct": pending_amount_pct
    }

    # =====================================================
    # ACTIVE BATCHES (ONLY USER'S DATA) - GROUPED BY BATCH
    # =====================================================
    campaigns = []
    try:
        cursor.execute("""
            SELECT
                COALESCE(ec.batch, 'Batch-' + CAST(ec.campaign_id AS NVARCHAR)) AS batch_name,
                MIN(ec.campaign_id) AS campaign_id,
                COUNT(*) AS total,
                SUM(CASE WHEN ec.email_sent = 1 THEN 1 ELSE 0 END) AS sent,
                SUM(CASE WHEN ec.replied = 1 THEN 1 ELSE 0 END) AS replied,
                MAX(ec.created_at) AS created_at
            FROM email_confirmations ec
            WHERE ec.users_email = ?
            GROUP BY COALESCE(ec.batch, 'Batch-' + CAST(ec.campaign_id AS NVARCHAR))
            ORDER BY created_at DESC
        """, (user_email,))

        for row in cursor.fetchall():
            batch_name = row[0] if row[0] else f"Batch-{row[1]}"
            campaigns.append({
                "id": row[1],  # campaign_id for forward emails functionality
                "batch_name": batch_name,  # batch name (e.g., "Batch-1")
                "name": batch_name,  # batch name displayed (e.g., "Batch-1")
                "total": row[2],
                "sent": row[3],
                "replied": row[4],
                "pending": row[2] - row[4],
                "date": row[5].strftime("%d-%b-%Y") if row[5] else "",
                "status": "Active"
            })

    except Exception as e:
        print("Batch Error:", e)

    # =====================================================
    # RECENT EMAIL LOGS (ONLY USER'S DATA)
    # =====================================================
    recent_logs = []
    try:
        cursor.execute("""
            SELECT TOP 10
                el.id,
                el.email_type,
                el.recipient_email,
                el.sent_at,
                el.delivery_status,
                ec.entity_name
            FROM email_logs el
            INNER JOIN email_confirmations ec 
                ON el.confirmation_id = ec.id
            WHERE ec.users_email = ?
            ORDER BY el.sent_at DESC
        """, (user_email,))

        for row in cursor.fetchall():
            recent_logs.append({
                "id": row[0],
                "type": row[1],
                "email": row[2],
                "sent_at": row[3].strftime("%d-%b-%Y %H:%M") if row[3] else "",
                "status": row[4],
                "entity": row[5]
            })

    except Exception as e:
        print("Email Logs Error:", e)

    conn.close()

    log_audit(user_email, 'Viewed Admin Dashboard', 'Dashboard')

    return render_template(
        "admin_dashboard.html",
        stats=stats,
        campaigns=campaigns,
        recent_logs=recent_logs
    )


# =========================================================
# UPLOAD EXCEL FILE
# =========================================================
@admin_bp.route('/upload-excel', methods=['POST'])
@login_required
def upload_excel():
    """Upload Excel file and create email campaign"""

    if session.get('role') not in ['Admin', 'Super Admin', 'User']:
        flash("Unauthorized access", "error")
        return redirect(url_for('admin.admin_dashboard'))

    file = request.files.get('excel_file')

    if not file:
        flash("Excel file is required", "error")
        return redirect(url_for('admin_dashboard'))

    try:
        # Read Excel File
        df = pd.read_excel(file)

        # Required Columns
        required_columns = [
            'batch',  # Batch column is required
            'entity_name',
            'entity_pan',
            'party_name',
            'party_pan',
            'email',
            'amount',
            'start_date',
            'end_date'
        ]

        missing_columns = [col for col in required_columns if col not in df.columns]
        if missing_columns:
            flash(f"Missing required columns: {', '.join(missing_columns)}", "error")
            return redirect(url_for('admin_dashboard'))

        # Logged-in User
        users_email = session.get('email')

        conn = get_db_connection()
        cursor = conn.cursor()

        # Get unique batches from Excel
        unique_batches = df['batch'].dropna().unique()
        
        if len(unique_batches) == 0:
            flash("No batch information found in Excel file. Please ensure 'batch' column has values.", "error")
            return redirect(url_for('admin_dashboard'))

        # Process each batch separately
        total_skipped = 0
        for batch_name in unique_batches:
            batch_name = str(batch_name).strip()
            if not batch_name:
                continue
                
            # Filter rows for this batch
            batch_df = df[df['batch'] == batch_name]
            total_emails = len(batch_df)
            
            if total_emails == 0:
                continue

            # Create campaign for this batch
            campaign_name = f"Campaign_{batch_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

            cursor.execute("""
                INSERT INTO email_campaigns
                (campaign_name, batch, total_emails, sent_count, replied_count, pending_count,
                 status, created_by, created_at)
                OUTPUT INSERTED.id
                VALUES (?, ?, ?, 0, 0, ?, 'Active', ?, GETDATE())
            """, (
                campaign_name,
                batch_name,
                total_emails,
                total_emails,
                users_email
            ))

            campaign_id = cursor.fetchone()[0]

            # Insert Excel Records for this batch
            batch_skipped = 0
            for _, row in batch_df.iterrows():
                entity_name = str(row['entity_name']).strip()
                entity_pan  = str(row['entity_pan']).strip()
                party_name  = str(row['party_name']).strip()
                party_pan   = str(row['party_pan']).strip()
                email       = str(row['email']).strip()
                amount      = float(row['amount'] or 0)

                start_date = pd.to_datetime(row['start_date'], errors='coerce')
                end_date   = pd.to_datetime(row['end_date'], errors='coerce')

                confirmation_type = str(row.get('confirmation_type', '')).strip()
                branch_details    = str(row.get('branch_details', '')).strip()
                remarks           = str(row.get('remarks', '')).strip()

                # Check if duplicate exists: same email, same batch, same amount
                cursor.execute("""
                    SELECT COUNT(*) 
                    FROM email_confirmations 
                    WHERE email = ? AND batch = ? AND amount = ? AND users_email = ?
                """, (email, batch_name, amount, users_email))
                
                duplicate_exists = cursor.fetchone()[0] > 0
                
                # Skip if duplicate exists
                if duplicate_exists:
                    batch_skipped += 1
                    total_skipped += 1
                    continue

                # Insert only if not a duplicate
                cursor.execute("""
                    INSERT INTO email_confirmations
                    (campaign_id, batch, entity_name, entity_pan, party_name, party_pan, email, users_email,
                     amount, start_date, end_date, confirmation_type, branch_details, remarks,
                     email_sent, replied, reply_status, bounce_status, reminder_count,
                     created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 
                            0, 0, 'Pending', 0, 0, GETDATE(), GETDATE())
                """, (
                    campaign_id,
                    batch_name,  # Use batch name from Excel
                    entity_name,
                    entity_pan,
                    party_name,
                    party_pan,
                    email,
                    users_email,
                    amount,
                    start_date,
                    end_date,
                    confirmation_type,
                    branch_details,
                    remarks,
                ))
            
            # Log audit for this batch
            log_audit(
                users_email,
                'Created Campaign',
                'Campaign',
                campaign_id,
                None,
                campaign_name
            )
            
            if batch_skipped > 0:
                print(f"Batch {batch_name}: Skipped {batch_skipped} duplicate record(s)")

        conn.commit()
        conn.close()

        total_records = len(df)
        total_inserted = total_records - total_skipped
        
        if total_skipped > 0:
            flash(
                f"Excel uploaded successfully! {len(unique_batches)} batch(es) processed. {total_inserted} records inserted, {total_skipped} duplicate(s) skipped (same email, batch, and amount).",
                "success"
            )
        else:
            flash(
                f"Excel uploaded successfully! {len(unique_batches)} batch(es) with {total_records} total records created.",
                "success"
            )
        return redirect(url_for('admin.admin_dashboard'))

    except Exception as e:
        flash(f"Error uploading file: {str(e)}", "error")
        return redirect(url_for('admin.admin_dashboard'))


# =========================================================
# FORWARD EMAILS (Send confirmation links) - UPDATED WITH SES
# =========================================================
@admin_bp.route('/forward-emails/<int:campaign_id>', methods=['POST'])
@login_required
def forward_emails(campaign_id):
    """Forward confirmation emails to all recipients in a campaign using AWS SES"""
    print(f"\n[DEBUG] forward_emails called with campaign_id: {campaign_id}")
    if session.get('role') not in ['Admin', 'Super Admin', 'User']:
        print(f"[DEBUG] Unauthorized access attempt - role: {session.get('role')}")
        return jsonify({"success": False, "message": "Unauthorized"}), 403

    try:
        print(f"[DEBUG] Getting database connection...")
        conn = get_db_connection()
        cursor = conn.cursor()
        print(f"[DEBUG] Database connection successful")

        # Get all email confirmations for this campaign that haven't been sent
        print(f"[DEBUG] Querying confirmations for campaign_id: {campaign_id}")
        cursor.execute("""
            SELECT id, email, entity_name, party_name, amount
            FROM email_confirmations
            WHERE campaign_id = ? AND email_sent = 0
        """, (campaign_id,))

        confirmations = cursor.fetchall()
        print(f"[DEBUG] Found {len(confirmations) if confirmations else 0} pending confirmations")
        
        if not confirmations:
            conn.close()
            print(f"[DEBUG] No pending emails found")
            return jsonify({
                "success": False,
                "message": "No pending emails found for this campaign"
            })

        sent_count = 0
        failed_count = 0
        failed_emails = []

        for conf in confirmations:
            conf_id, email, entity_name, party_name, amount = conf
            
            try:
                # Generate secure token for this confirmation ID (not just email)
                token = base64.b64encode(str(conf_id).encode('utf-8')).decode('utf-8')
                confirmation_link = url_for('confirmations.confirm_link', token=token, _external=True)
                
                # Send email via AWS SES using logged-in user's credentials
                success, message_id_or_error = send_confirmation_email(
                    email, entity_name, party_name, amount, confirmation_link,
                    user_email=session.get('email')
                )
                
                if success:
                    # Mark as sent in database
                    cursor.execute("""
                        UPDATE email_confirmations
                        SET email_sent = 1, updated_at = GETDATE()
                        WHERE id = ?
                    """, (conf_id,))
                    
                    # Log email in email_logs
                    try:
                        cursor.execute("""
                            INSERT INTO email_logs
                            (confirmation_id, campaign_id, email_type, recipient_email,
                             subject, sent_at, delivery_status, message_id)
                            VALUES (?, ?, 'Confirmation', ?, ?, GETDATE(), 'Sent', ?)
                        """, (conf_id, campaign_id, email, 
                              f"Confirmation Request - {entity_name}", message_id_or_error))
                    except:
                        pass
                    
                    sent_count += 1
                else:
                    failed_count += 1
                    failed_emails.append(f"{email} ({message_id_or_error})")
                    
                    # Log failed email
                    try:
                        cursor.execute("""
                            INSERT INTO email_logs
                            (confirmation_id, campaign_id, email_type, recipient_email,
                             subject, sent_at, delivery_status, error_message)
                            VALUES (?, ?, 'Confirmation', ?, ?, GETDATE(), 'Failed', ?)
                        """, (conf_id, campaign_id, email, 
                              f"Confirmation Request - {entity_name}", message_id_or_error))
                    except:
                        pass
                        
            except Exception as e:
                print(f"Error processing email {email}: {str(e)}")
                failed_count += 1
                failed_emails.append(f"{email} ({str(e)})")

        # Update campaign sent count
        cursor.execute("""
            UPDATE email_campaigns
            SET sent_count = sent_count + ?,
                pending_count = pending_count - ?
            WHERE id = ?
        """, (sent_count, sent_count, campaign_id))

        conn.commit()
        conn.close()

        log_audit(session.get('email'), 'Forwarded Emails', 'Campaign', 
                  campaign_id, None, f"{sent_count} sent, {failed_count} failed")

        response_message = f"Successfully sent {sent_count} emails"
        if failed_count > 0:
            response_message += f". Failed to send {failed_count} emails."
            if len(failed_emails) <= 5:
                response_message += f" Failed: {', '.join(failed_emails)}"

        return jsonify({
            "success": True,
            "message": response_message,
            "sent_count": sent_count,
            "failed_count": failed_count,
            "failed_emails": failed_emails if failed_count > 0 else []
        })

    except Exception as e:
        print(f"[ERROR] Exception in forward_emails: {str(e)}")
        import traceback
        traceback.print_exc()
        return jsonify({"success": False, "message": str(e)}), 500


# =========================================================
# FORWARD SINGLE EMAIL (Send confirmation link to one person)
# =========================================================
@admin_bp.route('/forward-single-email/<int:confirmation_id>', methods=['POST'])
@login_required
def forward_single_email(confirmation_id):
    """Forward confirmation email to a single recipient using AWS SES"""
    if session.get('role') not in ['Admin', 'Super Admin', 'User']:
        return jsonify({"success": False, "message": "Unauthorized"}), 403

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        # Get the confirmation record
        cursor.execute("""
            SELECT id, email, entity_name, party_name, amount, campaign_id
            FROM email_confirmations
            WHERE id = ?
        """, (confirmation_id,))

        confirmation = cursor.fetchone()
        
        if not confirmation:
            conn.close()
            return jsonify({
                "success": False,
                "message": "Confirmation record not found"
            })

        conf_id, email, entity_name, party_name, amount, campaign_id = confirmation
        
        try:
            # Generate secure token for this confirmation ID
            token = base64.b64encode(str(conf_id).encode('utf-8')).decode('utf-8')
            confirmation_link = url_for('confirmations.confirm_link', token=token, _external=True)
            
            # Send email via AWS SES using logged-in user's credentials
            success, message_id_or_error = send_confirmation_email(
                email, entity_name, party_name, amount, confirmation_link,
                user_email=session.get('email')
            )
            
            if success:
                # Mark as sent in database
                cursor.execute("""
                    UPDATE email_confirmations
                    SET email_sent = 1, updated_at = GETDATE()
                    WHERE id = ?
                """, (conf_id,))
                
                # Log email in email_logs
                try:
                    cursor.execute("""
                        INSERT INTO email_logs
                        (confirmation_id, campaign_id, email_type, recipient_email,
                         subject, sent_at, delivery_status, message_id)
                        VALUES (?, ?, 'Confirmation', ?, ?, GETDATE(), 'Sent', ?)
                    """, (conf_id, campaign_id, email, 
                          f"Confirmation Request - {entity_name}", message_id_or_error))
                except:
                    pass
                
                conn.commit()
                conn.close()
                
                log_audit(session.get('email'), 'Forwarded Single Email', 'Email', 
                          conf_id, email, entity_name)
                
                return jsonify({
                    "success": True,
                    "message": f"Email sent successfully to {email}"
                })
            else:
                conn.close()
                return jsonify({
                    "success": False,
                    "message": f"Failed to send email: {message_id_or_error}"
                })
                
        except Exception as e:
            conn.close()
            print(f"Error processing email {email}: {str(e)}")
            return jsonify({
                "success": False,
                "message": f"Error: {str(e)}"
            })

    except Exception as e:
        if conn:
            conn.close()
        return jsonify({"success": False, "message": str(e)}), 500


# =========================================================
# DOWNLOAD TEMPLATE
# =========================================================
@admin_bp.route('/download-template')
@login_required
def download_template():
    """Download Excel template for bulk upload"""
    df = pd.DataFrame(columns=[
        "batch", "entity_name", "entity_pan", "party_name", "party_pan", "email", "amount",
        "start_date", "end_date", "confirmation_type", "branch_details", "remarks"
    ])

    df.loc[0] = [
        "Batch 1", "ABC Company Ltd", "ABCDE1234F", "Mr. John Doe", "PQRST5678U", "john.doe@example.com",
        50000.00, 
        "2024-01-01", "2024-12-31",
        "Balance Confirmation", "Mumbai Branch", "Q4 2024 Confirmation"
    ]

    file_path = "email_confirmation_template.xlsx"
    df.to_excel(file_path, index=False)

    log_audit(session.get('email', 'Anonymous'), 'Downloaded Template', 'Template')

    return send_file(file_path, as_attachment=True, download_name="email_confirmation_template.xlsx")


# =========================================================
# API: BATCH DETAILS (TOP 50 RECORDS)
# =========================================================
@admin_bp.route('/api/batch/<batch_name>')
@login_required
def get_batch_details(batch_name):
    """Get top 50 records for a specific batch"""
    if session.get('role') not in ['Admin', 'Super Admin', 'User']:
        return jsonify({"error": "Unauthorized"}), 403

    user_email = session.get('email')
    conn = None
    try:
        conn = get_db_connection()
        if not conn:
            return jsonify({"success": False, "error": "Database connection failed"}), 500
        
        cursor = conn.cursor()

        cursor.execute("""
            SELECT TOP 50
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
                ec.total_amount,
                ec.updated_amount,
                ec.cr_dr,
                ISNULL(rd.total_additions, 0) as total_additions,
                ISNULL(rd.total_subtractions, 0) as total_subtractions
            FROM email_confirmations ec
            LEFT JOIN reconciliation_data rd ON ec.id = rd.confirmation_id
            WHERE ec.batch = ? AND ec.users_email = ?
            ORDER BY ec.created_at DESC
        """, (batch_name, user_email))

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
                "total_amount": float(row[15]) if row[15] else 0,
                "updated_amount": float(row[16]) if row[16] else 0,
                "cr_dr": row[17] or "",
                "total_additions": float(row[18]) if row[18] else 0,
                "total_subtractions": float(row[19]) if row[19] else 0
            })

        cursor.close()
        return jsonify({"success": True, "records": records, "batch_name": batch_name})

    except Exception as e:
        print(f"Batch Details Error: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500
    
    finally:
        if conn:
            conn.close()


# =========================================================
# API: GET DASHBOARD STATISTICS
# =========================================================
@admin_bp.route('/api/stats')
@login_required
def get_stats():
    """API endpoint to get dashboard statistics for all records"""
    if session.get('role') not in ['Admin', 'Super Admin', 'User']:
        return jsonify({"error": "Unauthorized"}), 403

    user_email = session.get('email')
    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN email_sent = 1 THEN 1 ELSE 0 END) AS sent,
                SUM(CASE WHEN replied = 1 THEN 1 ELSE 0 END) AS replied,
                SUM(CASE WHEN replied = 0 THEN 1 ELSE 0 END) AS pending,
                ISNULL(SUM(amount), 0) AS total_amount,
                ISNULL(SUM(CASE WHEN replied = 1 THEN amount ELSE 0 END), 0) AS replied_amount,
                ISNULL(SUM(CASE WHEN replied = 0 THEN amount ELSE 0 END), 0) AS pending_amount
            FROM email_confirmations
            WHERE users_email = ?
        """, (user_email,))

        row = cursor.fetchone()
        
        total = row[0] or 0
        sent = row[1] or 0
        replied = row[2] or 0
        pending = row[3] or 0
        total_amount = float(row[4] or 0)
        replied_amount = float(row[5] or 0)
        pending_amount = float(row[6] or 0)

        response_rate = round((replied / sent) * 100, 2) if sent > 0 else 0
        
        # Calculate amount percentages
        replied_amount_pct = round((replied_amount / total_amount) * 100, 2) if total_amount > 0 else 0
        pending_amount_pct = round((pending_amount / total_amount) * 100, 2) if total_amount > 0 else 0

        conn.close()

        return jsonify({
            "total": total,
            "sent": sent,
            "replied": replied,
            "pending": pending,
            "response_rate": response_rate,
            "total_amount": total_amount,
            "replied_amount": replied_amount,
            "pending_amount": pending_amount,
            "replied_amount_pct": replied_amount_pct,
            "pending_amount_pct": pending_amount_pct
        })
    except Exception as e:
        conn.close()
        return jsonify({"error": str(e)}), 500


# =========================================================
# API: STATS BY BATCH NAME
# =========================================================        
@admin_bp.route('/api/stats/<batch_name>')
@login_required
def get_stats_by_batch(batch_name):
    """API endpoint to get dashboard statistics filtered by batch name"""
    if session.get('role') not in ['Admin', 'Super Admin', 'User']:
        return jsonify({"error": "Unauthorized"}), 403

    user_email = session.get('email')
    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # Handle "all" case - return all stats for the user
        if batch_name == "all":
            cursor.execute("""
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN email_sent = 1 THEN 1 ELSE 0 END) AS sent,
                    SUM(CASE WHEN replied = 1 THEN 1 ELSE 0 END) AS replied,
                    SUM(CASE WHEN replied = 0 THEN 1 ELSE 0 END) AS pending,
                    ISNULL(SUM(amount), 0) AS total_amount,
                    ISNULL(SUM(CASE WHEN replied = 1 THEN amount ELSE 0 END), 0) AS replied_amount,
                    ISNULL(SUM(CASE WHEN replied = 0 THEN amount ELSE 0 END), 0) AS pending_amount
                FROM email_confirmations
                WHERE users_email = ?
            """, (user_email,))
        else:
            # Filter by batch name (decode URL encoding)
            batch_name_decoded = unquote(batch_name)
            
            cursor.execute("""
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN email_sent = 1 THEN 1 ELSE 0 END) AS sent,
                    SUM(CASE WHEN replied = 1 THEN 1 ELSE 0 END) AS replied,
                    SUM(CASE WHEN replied = 0 THEN 1 ELSE 0 END) AS pending,
                    ISNULL(SUM(amount), 0) AS total_amount,
                    ISNULL(SUM(CASE WHEN replied = 1 THEN amount ELSE 0 END), 0) AS replied_amount,
                    ISNULL(SUM(CASE WHEN replied = 0 THEN amount ELSE 0 END), 0) AS pending_amount
                FROM email_confirmations
                WHERE batch = ? AND users_email = ?
            """, (batch_name_decoded, user_email))

        row = cursor.fetchone()
        
        if not row:
            conn.close()
            return jsonify({"error": "No data found"}), 404

        total = row[0] or 0
        sent = row[1] or 0
        replied = row[2] or 0
        pending = row[3] or 0
        total_amount = float(row[4] or 0)
        replied_amount = float(row[5] or 0)
        pending_amount = float(row[6] or 0)

        response_rate = round((replied / sent) * 100, 2) if sent > 0 else 0
        
        # Calculate amount percentages
        replied_amount_pct = round((replied_amount / total_amount) * 100, 2) if total_amount > 0 else 0
        pending_amount_pct = round((pending_amount / total_amount) * 100, 2) if total_amount > 0 else 0

        conn.close()

        return jsonify({
            "total": total,
            "sent": sent,
            "replied": replied,
            "pending": pending,
            "response_rate": response_rate,
            "total_amount": total_amount,
            "replied_amount": replied_amount,
            "pending_amount": pending_amount,
            "replied_amount_pct": replied_amount_pct,
            "pending_amount_pct": pending_amount_pct
        })
    except Exception as e:
        if conn:
            conn.close()
        return jsonify({"error": str(e)}), 500
