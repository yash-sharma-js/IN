"""
AWS SES email service and email logging
Supports both .env and database-stored AWS/SES configuration per user
"""
from flask import Blueprint
import boto3
from botocore.exceptions import ClientError
import os
from dotenv import load_dotenv

load_dotenv()

# =========================================================
# AWS SES CONFIGURATION (DEFAULT FROM .ENV)
# =========================================================
# These are fallback values from .env - user-specific configs will override these
DEFAULT_AWS_ACCESS_KEY_ID = os.getenv('AWS_ACCESS_KEY_ID')
DEFAULT_AWS_SECRET_ACCESS_KEY = os.getenv('AWS_SECRET_ACCESS_KEY')
DEFAULT_AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')
DEFAULT_SES_SOURCE_EMAIL = os.getenv('SES_SOURCE_EMAIL')

# Initialize default SES client (for backwards compatibility)
try:
    ses_client = boto3.client(
        'ses',
        region_name=DEFAULT_AWS_REGION,
        aws_access_key_id=DEFAULT_AWS_ACCESS_KEY_ID,
        aws_secret_access_key=DEFAULT_AWS_SECRET_ACCESS_KEY
    )
    print("[OK] AWS SES client initialized successfully (default from .env)")
except Exception as e:
    print(f"[ERROR] AWS SES initialization failed: {e}")
    ses_client = None

email_bp = Blueprint('email', __name__, url_prefix='/email')

# =========================================================
# AWS SES CONFIGURATION FUNCTIONS
# =========================================================
def get_ses_client_for_user(user_id=None, user_email=None, use_custom_config=None):
    """
    Get SES client for a specific user
    Priority: custom_config > database config > default (.env) config
    
    Args:
        user_id: User ID from database
        user_email: User email address
        use_custom_config: Custom config dict with keys: aws_access_key_id, aws_secret_access_key, aws_region
    
    Returns:
        tuple: (ses_client, ses_source_email, aws_region)
    """
    if use_custom_config:
        # Use provided custom config
        try:
            custom_client = boto3.client(
                'ses',
                region_name=use_custom_config.get('aws_region', 'us-east-1'),
                aws_access_key_id=use_custom_config.get('aws_access_key_id'),
                aws_secret_access_key=use_custom_config.get('aws_secret_access_key')
            )
            return custom_client, use_custom_config.get('ses_source_email'), use_custom_config.get('aws_region', 'us-east-1')
        except Exception as e:
            print(f"[ERROR] Custom SES client initialization failed: {e}")
            return None, None, None
    
    # Try to get config from database if user_id or user_email provided
    if user_id or user_email:
        try:
            from database.db import get_user_aws_ses_config, get_user_aws_ses_config_by_email
            
            user_config = None
            if user_id:
                user_config = get_user_aws_ses_config(user_id)
            elif user_email:
                user_config = get_user_aws_ses_config_by_email(user_email)
            
            if user_config and user_config.get('aws_access_key_id'):
                # Create client with user-specific config
                try:
                    user_client = boto3.client(
                        'ses',
                        region_name=user_config.get('aws_region', 'us-east-1'),
                        aws_access_key_id=user_config.get('aws_access_key_id'),
                        aws_secret_access_key=user_config.get('aws_secret_access_key')
                    )
                    print(f"\n[AWS-DEBUG] Using DATABASE credentials for: {user_email or user_id}")
                    print(f"[AWS-DEBUG] Source Email: {user_config.get('ses_source_email')}")
                    return user_client, user_config.get('ses_source_email'), user_config.get('aws_region', 'us-east-1')
                except Exception as e:
                    print(f"[AWS-ERROR] User-specific SES client failed: {e}. Falling back to .env")
            else:
                print(f"[AWS-DEBUG] No specific credentials found in database for user: {user_email or user_id}")
        except Exception as e:
            print(f"[AWS-ERROR] Database config fetch failed: {e}")
    
    # Fallback to default .env config
    print("[AWS-DEBUG] Using fallback credentials from .env")
    return ses_client, DEFAULT_SES_SOURCE_EMAIL, DEFAULT_AWS_REGION


# =========================================================
# EMAIL TEMPLATE GENERATION
# =========================================================
def generate_confirmation_email_html(entity_name, party_name, amount, confirmation_link):
    """Generate HTML email template for confirmation request"""
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <style>
            body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
            .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
            .header {{ background: #007bff; color: white; padding: 20px; text-align: center; border-radius: 8px 8px 0 0; }}
            .content {{ background: #f9f9f9; padding: 30px; border: 1px solid #ddd; }}
            .details {{ background: white; padding: 20px; margin: 20px 0; border-radius: 8px; border-left: 4px solid #007bff; }}
            .button {{ display: inline-block; padding: 15px 30px; background: #28a745; color: white; text-decoration: none; border-radius: 6px; font-weight: bold; margin: 20px 0; }}
            .footer {{ text-align: center; padding: 20px; color: #666; font-size: 12px; }}
            .amount {{ font-size: 24px; color: #007bff; font-weight: bold; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>📧 Confirmation Request</h1>
            </div>
            <div class="content">
                <p>Dear <strong>{party_name}</strong>,</p>
                
                <p>We are reaching out to confirm the following transaction details for <strong>{entity_name}</strong>:</p>
                
                <div class="details">
                    <p><strong>Entity Name:</strong> {entity_name}</p>
                    <p><strong>Party Name:</strong> {party_name}</p>
                    <p><strong>Amount:</strong> <span class="amount">₹{amount:,.2f}</span></p>
                </div>
                
                <p>Please click the button below to access your confirmation portal and review the details:</p>
                
                <center>
                    <a href="{confirmation_link}" class="button">🔗 Access Confirmation Portal</a>
                </center>
                
                <p><strong>Important:</strong></p>
                <ul>
                    <li>This link is unique and secure for your account</li>
                    <li>Please verify all details carefully</li>
                    <li>Contact us immediately if you notice any discrepancies</li>
                </ul>
                
                <p>Thank you for your prompt attention to this matter.</p>
                
                <p>Best regards,<br>
                <strong>Accounts Team</strong></p>
            </div>
            <div class="footer">
                <p>This is an automated email. Please do not reply directly to this message.</p>
                <p>If you have questions, please contact our support team.</p>
            </div>
        </div>
    </body>
    </html>
    """

# =========================================================
# EMAIL SENDING FUNCTIONS
# =========================================================
def send_email_via_ses(to_email, subject, html_body, text_body=None, user_id=None, user_email=None):
    """
    Send email using AWS SES
    
    Args:
        to_email: Recipient email address
        subject: Email subject
        html_body: HTML email body
        text_body: Plain text email body (optional)
        user_id: User ID to fetch user-specific AWS/SES config (optional)
        user_email: User email to fetch user-specific AWS/SES config (optional)
    
    Returns:
        tuple: (success: bool, message_id or error_message: str)
    """
    # Get appropriate SES client and email based on user
    ses_client_to_use, source_email, region = get_ses_client_for_user(user_id=user_id, user_email=user_email)
    
    if not ses_client_to_use:
        print("ERROR: SES client not initialized")
        return False, "SES client not initialized"
    
    if not source_email:
        print("ERROR: SES_SOURCE_EMAIL not configured")
        return False, "Source email not configured"
    
    try:
        # Prepare email
        message = {
            'Subject': {'Data': subject, 'Charset': 'UTF-8'},
            'Body': {
                'Html': {'Data': html_body, 'Charset': 'UTF-8'}
            }
        }
        
        if text_body:
            message['Body']['Text'] = {'Data': text_body, 'Charset': 'UTF-8'}
        
        # Send email using the appropriate SES client and source email
        response = ses_client_to_use.send_email(
            Source=source_email,
            Destination={'ToAddresses': [to_email]},
            Message=message
        )
        
        print(f"Email sent to {to_email} - MessageId: {response['MessageId']} - From: {source_email}")
        return True, response['MessageId']
        
    except ClientError as e:
        error_code = e.response['Error']['Code']
        error_msg = e.response['Error']['Message']
        print(f"Failed to send email to {to_email}: {error_msg}")
        
        # Check if email is not verified in SES sandbox
        if "not verified" in error_msg.lower() or error_code == "MessageRejected":
            print(f"   [INFO] Email '{to_email}' is not verified in AWS SES.")
            print(f"   [INFO] In Sandbox mode, only verified emails can receive messages.")
            print(f"   [SOLUTION] Add '{to_email}' to verified sender identities in AWS SES console for region {region}.")
        
        return False, error_msg
    except Exception as e:
        print(f"Unexpected error sending email to {to_email}: {str(e)}")
        return False, str(e)

def send_confirmation_email(email, entity_name, party_name, amount, confirmation_link, user_id=None, user_email=None):
    """
    Send confirmation request email
    
    Args:
        email: Recipient email
        entity_name: Entity name from confirmation
        party_name: Party name from confirmation
        amount: Amount to confirm
        confirmation_link: Link to confirmation portal
        user_id: User ID for custom AWS/SES config (optional)
        user_email: User email for custom AWS/SES config (optional)
    """
    subject = f"Confirmation Request - {entity_name}"
    
    html_body = generate_confirmation_email_html(
        entity_name, party_name, amount, confirmation_link
    )
    
    text_body = f"""
    Dear {party_name},
    
    We are reaching out to confirm transaction details for {entity_name}.
    
    Amount: ₹{amount:,.2f}
    
    Please access your confirmation portal using this link:
    {confirmation_link}
    
    Thank you,
    Accounts Team
    """
    
    return send_email_via_ses(email, subject, html_body, text_body, user_id=user_id, user_email=user_email)
