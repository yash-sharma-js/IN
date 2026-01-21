"""
Database connection and initialization
Handles MSSQL connection using pyodbc
"""
import pyodbc
import os
from dotenv import load_dotenv

load_dotenv()

# =========================================================
# DATABASE CONFIGURATION
# =========================================================
DB_CONFIG = {
    'server': os.getenv('DB_SERVER', 'localhost'),
    'port': os.getenv('DB_PORT', '1433'),
    'database': os.getenv('DB_NAME', 'email_confimation'),
    'username': os.getenv('DB_USERNAME', 'sa'),
    'password': os.getenv('DB_PASSWORD', ''),
    'driver': os.getenv('DB_DRIVER', 'ODBC Driver 18 for SQL Server'),
}

def get_db_connection():
    """Create and return database connection"""
    try:
        conn_str = (
            f"DRIVER={{{DB_CONFIG['driver']}}};"
            f"SERVER={DB_CONFIG['server']},{DB_CONFIG['port']};"
            f"DATABASE={DB_CONFIG['database']};"
            f"UID={DB_CONFIG['username']};"
            f"PWD={DB_CONFIG['password']};"
            f"TrustServerCertificate=yes;"
            f"Encrypt=yes;"
        )
        conn = pyodbc.connect(conn_str)
        # Schema Migration: Add created_by column if it doesn't exist
        # Schema Migration: Add created_by, failed_attempts, and last_failed_attempt columns if they don't exist
        cursor = conn.cursor()
        
        # Get existing columns for the 'users' table
        cursor.execute("""
            SELECT COLUMN_NAME
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_NAME = 'users'
        """)
        existing_columns = [row[0] for row in cursor.fetchall()]

        # Add 'created_by' if it doesn't exist
        if 'created_by' not in existing_columns:
            cursor.execute("ALTER TABLE users ADD created_by NVARCHAR(255) NULL")
        
        # Add 'failed_attempts' if it doesn't exist
        if 'failed_attempts' not in existing_columns:
            cursor.execute("ALTER TABLE users ADD failed_attempts INT DEFAULT 0")
        
        # Add 'last_failed_attempt' if it doesn't exist
        if 'last_failed_attempt' not in existing_columns:
            cursor.execute("ALTER TABLE users ADD last_failed_attempt DATETIME NULL")
        
        conn.commit()
        cursor.close()
        
        return conn
    except Exception as e:
        print(f"Database connection error: {e}")
        return None

def execute_query(query, params=None):
    """Execute a query and return results safely"""
    conn = None
    try:
        conn = get_db_connection()
        if not conn:
            return None
        
        cursor = conn.cursor()
        if params:
            cursor.execute(query, params)
        else:
            cursor.execute(query)
        
        results = cursor.fetchall()
        cursor.close()
        conn.close()
        return results
    except Exception as e:
        print(f"Query execution error: {e}")
        if conn:
            conn.close()
        return None

def execute_query_single(query, params=None):
    """Execute a query and return first result only"""
    conn = None
    try:
        conn = get_db_connection()
        if not conn:
            return None
        
        cursor = conn.cursor()
        if params:
            cursor.execute(query, params)
        else:
            cursor.execute(query)
        
        result = cursor.fetchone()
        cursor.close()
        conn.close()
        return result
    except Exception as e:
        print(f"Query execution error: {e}")
        if conn:
            conn.close()
        return None

def get_user_aws_ses_config(user_id):
    """
    Fetch AWS and SES configuration for a specific user from database
    Returns a dictionary with aws_access_key_id, aws_secret_access_key, aws_region,
    ses_source_name, ses_source_domain, and the constructed ses_source_email
    """
    try:
        conn = get_db_connection()
        if not conn:
            return None
        
        cursor = conn.cursor()
        cursor.execute("""
            SELECT aws_access_key_id, aws_secret_access_key, aws_region,
                   ses_source_name, ses_source_domain
            FROM users
            WHERE id = ?
        """, (user_id,))
        
        result = cursor.fetchone()
        cursor.close()
        conn.close()
        
        if not result:
            return None
        
        aws_access_key_id, aws_secret_access_key, aws_region, ses_source_name, ses_source_domain = result
        
        # Construct SES source email by concatenating name and domain
        ses_source_email = None
        if ses_source_name and ses_source_domain:
            ses_source_email = f"{ses_source_name}@{ses_source_domain}"
        
        return {
            "aws_access_key_id": aws_access_key_id,
            "aws_secret_access_key": aws_secret_access_key,
            "aws_region": aws_region,
            "ses_source_name": ses_source_name,
            "ses_source_domain": ses_source_domain,
            "ses_source_email": ses_source_email
        }
    except Exception as e:
        print(f"Error fetching user AWS/SES config: {e}")
        return None

def get_user_aws_ses_config_by_email(user_email):
    """
    Fetch AWS and SES configuration for a user by email address
    Returns same dictionary as get_user_aws_ses_config
    """
    try:
        conn = get_db_connection()
        if not conn:
            return None
        
        cursor = conn.cursor()
        cursor.execute("""
            SELECT aws_access_key_id, aws_secret_access_key, aws_region,
                   ses_source_name, ses_source_domain
            FROM users
            WHERE email = ?
        """, (user_email,))
        
        result = cursor.fetchone()
        cursor.close()
        conn.close()
        
        if not result:
            return None
        
        aws_access_key_id, aws_secret_access_key, aws_region, ses_source_name, ses_source_domain = result
        
        # Construct SES source email by concatenating name and domain
        ses_source_email = None
        if ses_source_name and ses_source_domain:
            ses_source_email = f"{ses_source_name}@{ses_source_domain}"
        
        return {
            "aws_access_key_id": aws_access_key_id,
            "aws_secret_access_key": aws_secret_access_key,
            "aws_region": aws_region,
            "ses_source_name": ses_source_name,
            "ses_source_domain": ses_source_domain,
            "ses_source_email": ses_source_email
        }
    except Exception as e:
        print(f"Error fetching user AWS/SES config by email: {e}")
        return None
