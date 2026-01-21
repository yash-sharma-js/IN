"""
Reminder settings and scheduler logic for sending scheduled emails
"""
from flask import Blueprint, request, jsonify, session, current_app
from database.db import get_db_connection
from email_service.mailer import send_confirmation_email
from utils.helpers import log_audit
from auth.routes import login_required
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger
from datetime import datetime
import base64
from flask import url_for
from urllib.parse import unquote

reminders_bp = Blueprint('reminders', __name__, url_prefix='/reminders')

# Global scheduler reference
scheduler = None

def init_scheduler(app):
    """
    Initialize the scheduler with the Flask app
    This makes the scheduler instance available throughout the application
    """
    global scheduler
    if not hasattr(app, 'scheduler'):
        raise RuntimeError('Scheduler not initialized in app')
    scheduler = app.scheduler
    return scheduler

# =========================================================
# SEND BULK REMINDER (Legacy - kept for backward compatibility)
# =========================================================
@reminders_bp.route('/send-bulk-reminder')
@login_required
def send_bulk_reminder():
    """Send reminder emails to all pending confirmations (Legacy)"""
    if session.get('role') not in ['Admin', 'Super Admin', 'User']:
        return jsonify({"success": False, "message": "Unauthorized"}), 403

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # Get pending confirmations with users_email
        cursor.execute("""
            SELECT 
                ec.id,
                ec.email,
                ec.entity_name,
                ec.party_name,
                ec.amount,
                ec.campaign_id,
                ec.reminder_count,
                ec.users_email
            FROM email_confirmations ec
            WHERE ec.replied = 0 
            AND ec.bounce_status = 0
            AND ec.reminder_count < 5
            AND ec.users_email = ?
        """, (session.get('email'),))

        pending = cursor.fetchall()
        reminder_count = 0
        failed_count = 0

        for row in pending:
            confirmation_id = row[0]
            email = row[1]
            entity_name = row[2]
            party_name = row[3]
            amount = row[4]
            campaign_id = row[5]
            users_email = row[7]

            try:
                # Generate reminder link
                token = base64.b64encode(str(confirmation_id).encode('utf-8')).decode('utf-8')
                reminder_link = url_for('confirmations.confirm_link', token=token, _external=True)
                
                # Send reminder email via SES using user's credentials from database
                subject = f"Reminder: Confirmation Request - {entity_name}"
                success, message_id = send_confirmation_email(
                    email, entity_name, party_name, amount, reminder_link,
                    user_email=users_email
                )
                
                if success:
                    # Log email
                    try:
                        cursor.execute("""
                            INSERT INTO email_logs
                            (confirmation_id, campaign_id, email_type, recipient_email,
                             subject, sent_at, delivery_status, message_id)
                            VALUES (?, ?, 'Reminder', ?, ?, GETDATE(), 'Sent', ?)
                        """, (confirmation_id, campaign_id, email, subject, message_id))
                    except:
                        pass

                    # Update reminder count
                    cursor.execute("""
                        UPDATE email_confirmations
                        SET reminder_count = reminder_count + 1,
                            email_sent = 1,
                            last_reminder_sent = GETDATE(),
                            updated_at = GETDATE()
                        WHERE id = ?
                    """, (confirmation_id,))

                    reminder_count += 1
                else:
                    failed_count += 1

            except Exception as e:
                print(f"Failed to send reminder to {email}: {e}")
                failed_count += 1

        conn.commit()
        conn.close()

        log_audit(session.get('email'), 'Sent Bulk Reminders', 'Reminder', 
                  None, None, f"{reminder_count} sent, {failed_count} failed")

        return jsonify({
            "success": True,
            "message": f"Reminders sent: {reminder_count} successful, {failed_count} failed",
            "sent_count": reminder_count,
            "failed_count": failed_count
        })
    except Exception as e:
        if conn:
            conn.close()
        return jsonify({"success": False, "message": str(e)}), 500

# =========================================================
# API: SEND REMINDERS WITH BATCH SELECTION
# =========================================================
@reminders_bp.route('/api/send-reminders', methods=['POST'])
@login_required
def api_send_reminders():
    """Send reminder emails with batch selection and scheduling"""
    if session.get('role') not in ['Admin', 'Super Admin', 'User']:
        return jsonify({"success": False, "message": "Unauthorized"}), 403

    user_email = session.get('email')
    data = request.get_json()
    
    batch_name = data.get('batch', 'all')
    if batch_name:
        batch_name = batch_name.strip()
    send_option = data.get('send_option', 'pending')  # 'all' or 'pending'
    send_now = data.get('send_now', True)
    schedule_date = data.get('schedule_date')
    schedule_time = data.get('schedule_time')

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # Build query based on batch and send option (include users_email)
        base_query = """
            SELECT 
                ec.id,
                ec.email,
                ec.entity_name,
                ec.party_name,
                ec.amount,
                ec.campaign_id,
                ec.reminder_count,
                ec.batch,
                ec.users_email
            FROM email_confirmations ec
            WHERE 1=1
        """
        
        params = []
        
        # Add batch filter
        if batch_name and batch_name != 'all':
            base_query += " AND ec.batch = ?"
            params.append(batch_name)
        
        # Add send option filter
        if send_option == 'pending':
            base_query += " AND ec.replied = 0 AND ec.bounce_status = 0 AND (ec.reminder_count IS NULL OR ec.reminder_count < 5)"
        # If 'all', no additional filter needed
        
        base_query += " AND ec.users_email = ?"
        params.append(user_email)
        
        cursor.execute(base_query, params)
        recipients = cursor.fetchall()

        if not recipients:
            conn.close()
            return jsonify({
                "success": False,
                "message": "No recipients found matching the criteria"
            })

        # Determine if we should schedule or send immediately
        schedule_datetime = None
        if not send_now and schedule_date and schedule_time:
            try:
                schedule_datetime = datetime.strptime(f"{schedule_date} {schedule_time}", "%Y-%m-%d %H:%M")
                if schedule_datetime <= datetime.now():
                    # If scheduled time is in the past, send immediately
                    send_now = True
                    schedule_datetime = None
            except Exception as e:
                print(f"Error parsing schedule datetime: {e}")
                send_now = True

        if send_now or schedule_datetime is None:
            # Send immediately
            sent_count = 0
            failed_count = 0
            sent_reminders = []

            for row in recipients:
                confirmation_id = row[0]
                email = row[1]
                entity_name = row[2]
                party_name = row[3]
                amount = row[4]
                campaign_id = row[5]
                batch = row[7] or 'Unknown'
                users_email = row[8]

                try:
                    # Generate reminder link using confirmation ID
                    token = base64.b64encode(str(confirmation_id).encode('utf-8')).decode('utf-8')
                    reminder_link = url_for('confirmations.confirm_link', token=token, _external=True)
                    
                    # Send reminder email via SES using user's credentials from database
                    subject = f"Reminder: Confirmation Request - {entity_name}"
                    success, message_id = send_confirmation_email(
                        email, entity_name, party_name, amount, reminder_link,
                        user_email=users_email
                    )
                    
                    if success:
                        # Log email
                        try:
                            cursor.execute("""
                                INSERT INTO email_logs
                                (confirmation_id, campaign_id, email_type, recipient_email,
                                 subject, sent_at, delivery_status, message_id)
                                VALUES (?, ?, 'Reminder', ?, ?, GETDATE(), 'Sent', ?)
                            """, (confirmation_id, campaign_id, email, subject, message_id))
                        except Exception as e:
                            print(f"Error logging email: {e}")

                        # Update reminder count
                        cursor.execute("""
                            UPDATE email_confirmations
                            SET reminder_count = reminder_count + 1,
                                email_sent = 1,
                                last_reminder_sent = GETDATE(),
                                updated_at = GETDATE()
                            WHERE id = ?
                        """, (confirmation_id,))

                        sent_count += 1
                        sent_reminders.append({
                            'batch': batch,
                            'recipient_email': email,
                            'entity_name': entity_name,
                            'party_name': party_name,
                            'sent_at': datetime.now().strftime('%d-%b-%Y %H:%M:%S')
                        })
                    else:
                        failed_count += 1

                except Exception as e:
                    print(f"Failed to send reminder to {email}: {e}")
                    failed_count += 1

            conn.commit()
            conn.close()

            log_audit(user_email, 'Sent Reminders via API', 'Reminder', 
                      None, batch_name, f"{sent_count} sent, {failed_count} failed")

            return jsonify({
                "success": True,
                "message": f"Reminders sent successfully",
                "sent_count": sent_count,
                "failed_count": failed_count,
                "reminders": sent_reminders
            })
        else:
            # Schedule reminders
            scheduled_count = 0
            
            # Store scheduled reminders in database and schedule jobs
            for row in recipients:
                confirmation_id = row[0]
                email = row[1]
                entity_name = row[2]
                party_name = row[3]
                amount = row[4]
                campaign_id = row[5]
                batch = row[7] or 'Unknown'

                try:
                    # Store scheduled reminder in database
                    cursor.execute("""
                        INSERT INTO email_logs
                        (confirmation_id, campaign_id, email_type, recipient_email,
                         subject, sent_at, delivery_status, message_id)
                        VALUES (?, ?, 'Reminder', ?, ?, ?, 'Scheduled', ?)
                    """, (confirmation_id, campaign_id, email, 
                          f"Reminder: Confirmation Request - {entity_name}",
                          schedule_datetime, f"scheduled_{confirmation_id}_{schedule_datetime.timestamp()}"))

                    # Schedule the reminder job
                    if scheduler:
                        from flask import current_app
                        scheduler.add_job(
                            send_scheduled_reminder,
                            trigger=DateTrigger(run_date=schedule_datetime),
                            args=[current_app._get_current_object(), confirmation_id, email, entity_name, party_name, amount, campaign_id, batch],
                            id=f"reminder_{confirmation_id}_{schedule_datetime.timestamp()}",
                            replace_existing=True
                        )
                    
                    scheduled_count += 1
                except Exception as e:
                    print(f"Failed to schedule reminder for {email}: {e}")

            conn.commit()
            conn.close()

            log_audit(user_email, 'Scheduled Reminders', 'Reminder', 
                      None, batch_name, f"{scheduled_count} scheduled for {schedule_datetime.strftime('%Y-%m-%d %H:%M')}")

            return jsonify({
                "success": True,
                "message": f"{scheduled_count} reminders scheduled for {schedule_datetime.strftime('%d-%b-%Y %H:%M')}",
                "scheduled_count": scheduled_count,
                "scheduled_time": schedule_datetime.strftime('%d-%b-%Y %H:%M')
            })

    except Exception as e:
        if conn:
            conn.close()
        return jsonify({
            "success": False,
            "message": f"Error processing reminders: {str(e)}"
        })

# =========================================================
# FUNCTION TO SEND SCHEDULED REMINDER
# =========================================================
def send_scheduled_reminder(app, confirmation_id, email, entity_name, party_name, amount, campaign_id, batch):
    """Function called by scheduler to send a scheduled reminder"""
    with app.app_context():
        from flask import url_for
        from email_service.mailer import send_confirmation_email
        from database.db import get_db_connection
        from datetime import datetime
        import base64
        import traceback
        
        conn = get_db_connection()
        if not conn:
            print(f"Failed to connect to database for scheduled reminder to {email}")
            return

        cursor = conn.cursor()
        
        try:
            # Get users_email from confirmation record
            cursor.execute("SELECT users_email FROM email_confirmations WHERE id = ?", (confirmation_id,))
            result = cursor.fetchone()
            users_email = result[0] if result else None
            
            # Generate reminder link using confirmation ID
            token = base64.b64encode(str(confirmation_id).encode('utf-8')).decode('utf-8')
            
            # Use application context to generate URL
            with app.app_context():
                reminder_link = url_for('confirmations.confirm_link', token=token, _external=True)
                
                # If running in development, ensure the URL uses the correct port
                if 'localhost' in reminder_link and '5000' not in reminder_link:
                    reminder_link = reminder_link.replace('://localhost/', '://localhost:5000/')
            
            # Send reminder email via SES using user's credentials from database
            subject = f"Reminder: Confirmation Request - {entity_name}"
            success, message_id = send_confirmation_email(
                email, entity_name, party_name, amount, reminder_link,
                user_email=users_email
            )
            
            if success:
                # Update email log from Scheduled to Sent
                cursor.execute("""
                    UPDATE email_logs
                    SET delivery_status = 'Sent',
                        sent_at = GETDATE(),
                        message_id = ?
                    WHERE confirmation_id = ? 
                    AND email_type = 'Reminder'
                    AND delivery_status = 'Scheduled'
                """, (message_id, confirmation_id))

                # Update reminder count
                cursor.execute("""
                    UPDATE email_confirmations
                    SET reminder_count = reminder_count + 1,
                        email_sent = 1,
                        last_reminder_sent = GETDATE(),
                        updated_at = GETDATE()
                    WHERE id = ?
                """, (confirmation_id,))

                conn.commit()
                print(f"✅ Scheduled reminder sent to {email} at {datetime.now()}")
            else:
                # Update status to Failed (use message_id field to store error message)
                cursor.execute("""
                    UPDATE email_logs
                    SET delivery_status = 'Failed',
                        message_id = ?
                    WHERE confirmation_id = ? 
                    AND email_type = 'Reminder'
                    AND delivery_status = 'Scheduled'
                """, (str(message_id)[:255], confirmation_id))
                conn.commit()
                print(f"❌ Failed to send scheduled reminder to {email}: {message_id}")

        except Exception as e:
            print(f"Error sending scheduled reminder to {email}: {e}")
            traceback.print_exc()
            if conn:
                conn.rollback()
        finally:
            if conn:
                conn.close()

# =========================================================
# API: GET REMINDER HISTORY
# =========================================================
@reminders_bp.route('/api/reminder-history')
@login_required
def get_reminder_history():
    """Get reminder email history"""
    if session.get('role') not in ['Admin', 'Super Admin', 'User']:
        return jsonify({"success": False, "message": "Unauthorized"}), 403

    user_email = session.get('email')
    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # Get reminder emails from email_logs (including scheduled ones)
        cursor.execute("""
            SELECT TOP 50
                el.recipient_email,
                el.sent_at,
                ec.entity_name,
                ec.batch,
                el.delivery_status,
                ec.party_name
            FROM email_logs el
            INNER JOIN email_confirmations ec ON el.confirmation_id = ec.id
            WHERE el.email_type = 'Reminder'
            AND ec.users_email = ?
            ORDER BY el.sent_at DESC
        """, (user_email,))

        reminders = []
        for row in cursor.fetchall():
            sent_at = row[1]
            status = row[4] or 'Sent'
            
            # Format sent_at based on status
            if status == 'Scheduled' and sent_at:
                sent_at_str = f"Scheduled: {sent_at.strftime('%d-%b-%Y %H:%M:%S')}"
            elif sent_at:
                sent_at_str = sent_at.strftime('%d-%b-%Y %H:%M:%S')
            else:
                sent_at_str = 'N/A'
            
            reminders.append({
                'recipient_email': row[0] or '',
                'sent_at': sent_at_str,
                'entity_name': row[2] or '',
                'party_name': row[5] or '',
                'batch': row[3] or 'Unknown',
                'status': status
            })

        conn.close()
        return jsonify({
            "success": True,
            "reminders": reminders
        })

    except Exception as e:
        if conn:
            conn.close()
        return jsonify({
            "success": False,
            "message": str(e)
        }), 500

# =========================================================
# API: SAVE REMINDER SETTINGS
# =========================================================
@reminders_bp.route('/api/save-reminder-settings', methods=['POST'])
@login_required
def save_reminder_settings():
    """Save reminder settings (daily/weekly/custom)"""
    if session.get('role') not in ['Admin', 'Super Admin', 'User']:
        return jsonify({"success": False, "message": "Unauthorized"}), 403

    try:
        data = request.json
        reminder_type = data.get('reminder_type')
        is_enabled = data.get('is_enabled', True)
        send_time = data.get('send_time')
        days_wait = data.get('days_wait')
        day_of_week = data.get('day_of_week')

        conn = get_db_connection()
        cursor = conn.cursor()

        # Check if reminder_settings table exists
        cursor.execute("""
            SELECT COUNT(*)
            FROM INFORMATION_SCHEMA.TABLES 
            WHERE TABLE_NAME = 'reminder_settings'
        """)
        
        if cursor.fetchone()[0] == 0:
            conn.close()
            return jsonify({"success": False, "message": "Reminder settings table not found."}), 500

        # Check if setting exists
        cursor.execute("""
            SELECT id FROM reminder_settings 
            WHERE reminder_type = ? AND created_by = ?
        """, (reminder_type, session.get('email')))

        existing = cursor.fetchone()

        if existing:
            cursor.execute("""
                UPDATE reminder_settings
                SET is_enabled = ?,
                    send_time = ?,
                    days_wait = ?,
                    day_of_week = ?,
                    updated_at = GETDATE()
                WHERE id = ?
            """, (is_enabled, send_time, days_wait, day_of_week, existing[0]))
        else:
            cursor.execute("""
                INSERT INTO reminder_settings
                (reminder_type, is_enabled, send_time, days_wait, day_of_week, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, GETDATE())
            """, (reminder_type, is_enabled, send_time, days_wait, day_of_week, session.get('email')))

        conn.commit()
        conn.close()

        log_audit(session.get('email'), 'Updated Reminder Settings', 'Settings', None, None, reminder_type)

        return jsonify({"success": True, "message": "Settings saved successfully"})

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500
