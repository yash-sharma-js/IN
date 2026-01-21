-- =====================================================
-- Email Confirmation System - Database Setup Script
-- =====================================================
-- This script creates all necessary tables for the email confirmation system
-- Database: email_confimation
-- SQL Server (MSSQL) Compatible
-- =====================================================

USE email_confimation;
GO

-- =====================================================
-- 1. USERS TABLE
-- =====================================================
-- Stores user accounts (Super Admin, Admin, User roles)
IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[users]') AND type in (N'U'))
BEGIN
    CREATE TABLE users (
        id INT IDENTITY(1,1) PRIMARY KEY,
        name NVARCHAR(255) NOT NULL,
        email NVARCHAR(255) NOT NULL UNIQUE,
        password NVARCHAR(255) NOT NULL,
        designation NVARCHAR(255),
        role NVARCHAR(50) NOT NULL CHECK (role IN ('Super Admin', 'Admin', 'User')),
        status NVARCHAR(50) NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Inactive')),
        
        -- AWS SES Configuration
        aws_access_key_id NVARCHAR(255),
        aws_secret_access_key NVARCHAR(255),
        aws_region NVARCHAR(50),
        ses_source_name NVARCHAR(255),
        ses_source_domain NVARCHAR(255),
        
        -- User Management
        created_by NVARCHAR(255),
        created_at DATETIME DEFAULT GETDATE(),
        
        -- Security Features
        failed_attempts INT DEFAULT 0,
        last_failed_attempt DATETIME NULL
    );
    
    PRINT 'Table [users] created successfully.';
END
ELSE
BEGIN
    PRINT 'Table [users] already exists.';
END
GO

-- =====================================================
-- 2. REGISTRATIONS TABLE
-- =====================================================
-- Stores user registration requests before approval
IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[registrations]') AND type in (N'U'))
BEGIN
    CREATE TABLE registrations (
        id INT IDENTITY(1,1) PRIMARY KEY,
        name NVARCHAR(255) NOT NULL,
        company_name NVARCHAR(255) NOT NULL,
        email NVARCHAR(255) NOT NULL UNIQUE,
        phone NVARCHAR(50) NOT NULL,
        password_hash NVARCHAR(255) NOT NULL,
        created_at DATETIME DEFAULT GETDATE()
    );
    
    PRINT 'Table [registrations] created successfully.';
END
ELSE
BEGIN
    PRINT 'Table [registrations] already exists.';
END
GO

-- =====================================================
-- 3. EMAIL CAMPAIGNS TABLE
-- =====================================================
-- Stores email campaign information
IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[email_campaigns]') AND type in (N'U'))
BEGIN
    CREATE TABLE email_campaigns (
        id INT IDENTITY(1,1) PRIMARY KEY,
        campaign_name NVARCHAR(255) NOT NULL,
        batch NVARCHAR(255),
        total_emails INT DEFAULT 0,
        sent_count INT DEFAULT 0,
        replied_count INT DEFAULT 0,
        pending_count INT DEFAULT 0,
        status NVARCHAR(50) DEFAULT 'Active' CHECK (status IN ('Active', 'Completed', 'Paused')),
        created_by NVARCHAR(255),
        created_at DATETIME DEFAULT GETDATE(),
        updated_at DATETIME DEFAULT GETDATE()
    );
    
    PRINT 'Table [email_campaigns] created successfully.';
END
ELSE
BEGIN
    PRINT 'Table [email_campaigns] already exists.';
END
GO

-- =====================================================
-- 4. EMAIL CONFIRMATIONS TABLE
-- =====================================================
-- Main table storing email confirmation requests
IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[email_confirmations]') AND type in (N'U'))
BEGIN
    CREATE TABLE email_confirmations (
        id INT IDENTITY(1,1) PRIMARY KEY,
        campaign_id INT,
        batch NVARCHAR(255),
        
        -- Entity Information
        entity_name NVARCHAR(255) NOT NULL,
        entity_pan NVARCHAR(50),
        
        -- Party Information
        party_name NVARCHAR(255) NOT NULL,
        party_pan NVARCHAR(50),
        
        -- Contact Information
        email NVARCHAR(255) NOT NULL,
        users_email NVARCHAR(255),  -- Reference to the user who created this confirmation
        
        -- Financial Information
        amount DECIMAL(18, 2),
        total_amount DECIMAL(18, 2),
        updated_amount DECIMAL(18, 2),
        cr_dr NVARCHAR(10),  -- Credit/Debit indicator
        
        -- Date Range
        start_date DATE,
        end_date DATE,
        
        -- Additional Details
        confirmation_type NVARCHAR(100),
        branch_details NVARCHAR(255),
        remarks NVARCHAR(MAX),
        
        -- Email Status
        email_sent BIT DEFAULT 0,
        replied BIT DEFAULT 0,
        reply_date DATETIME,
        reply_status NVARCHAR(50) DEFAULT 'Pending',
        bounce_status BIT DEFAULT 0,
        
        -- Reminder Tracking
        reminder_count INT DEFAULT 0,
        last_reminder_sent DATETIME,
        
        -- File Attachments
        file_path NVARCHAR(500),
        file_name NVARCHAR(255),
        
        -- Timestamps
        created_at DATETIME DEFAULT GETDATE(),
        updated_at DATETIME DEFAULT GETDATE(),
        date_stamp DATETIME DEFAULT GETDATE(),
        
        FOREIGN KEY (campaign_id) REFERENCES email_campaigns(id) ON DELETE SET NULL
    );
    
    PRINT 'Table [email_confirmations] created successfully.';
END
ELSE
BEGIN
    PRINT 'Table [email_confirmations] already exists.';
END
GO

-- =====================================================
-- 5. CONFIRMATION RESPONSES TABLE
-- =====================================================
-- Stores customer responses to confirmation requests
IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[confirmation_responses]') AND type in (N'U'))
BEGIN
    CREATE TABLE confirmation_responses (
        id INT IDENTITY(1,1) PRIMARY KEY,
        request_id INT NOT NULL,
        response_type NVARCHAR(10) CHECK (response_type IN ('A', 'B')),  -- A = Confirmed, B = Disputed
        confirmed_amount DECIMAL(18, 2),
        response_remarks NVARCHAR(MAX),
        responded_by NVARCHAR(255),
        responded_at DATETIME DEFAULT GETDATE(),
        
        FOREIGN KEY (request_id) REFERENCES email_confirmations(id) ON DELETE CASCADE
    );
    
    PRINT 'Table [confirmation_responses] created successfully.';
END
ELSE
BEGIN
    PRINT 'Table [confirmation_responses] already exists.';
END
GO

-- =====================================================
-- 6. RECONCILIATION DATA TABLE
-- =====================================================
-- Stores reconciliation details when amounts are disputed
IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[reconciliation_data]') AND type in (N'U'))
BEGIN
    CREATE TABLE reconciliation_data (
        id INT IDENTITY(1,1) PRIMARY KEY,
        confirmation_id INT NOT NULL,
        email NVARCHAR(255),
        
        -- Reconciliation Items (stored as JSON)
        add_items NVARCHAR(MAX),  -- JSON array of items to add
        less_items NVARCHAR(MAX),  -- JSON array of items to subtract
        general_remark NVARCHAR(MAX),
        
        -- Balance Information
        confirmer_balance DECIMAL(18, 2),
        auditee_balance DECIMAL(18, 2),
        reconciled_balance DECIMAL(18, 2),
        unreconciled_difference DECIMAL(18, 2),
        
        -- Totals
        total_additions DECIMAL(18, 2),
        total_subtractions DECIMAL(18, 2),
        
        submitted_at DATETIME DEFAULT GETDATE(),
        
        FOREIGN KEY (confirmation_id) REFERENCES email_confirmations(id) ON DELETE CASCADE
    );
    
    PRINT 'Table [reconciliation_data] created successfully.';
END
ELSE
BEGIN
    PRINT 'Table [reconciliation_data] already exists.';
END
GO

-- =====================================================
-- 7. EMAIL LOGS TABLE
-- =====================================================
-- Tracks all emails sent (confirmations, reminders, etc.)
IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[email_logs]') AND type in (N'U'))
BEGIN
    CREATE TABLE email_logs (
        id INT IDENTITY(1,1) PRIMARY KEY,
        confirmation_id INT,
        campaign_id INT,
        email_type NVARCHAR(50) CHECK (email_type IN ('Confirmation', 'Reminder', 'Follow-up')),
        recipient_email NVARCHAR(255) NOT NULL,
        subject NVARCHAR(500),
        sent_at DATETIME DEFAULT GETDATE(),
        delivery_status NVARCHAR(50) DEFAULT 'Sent' CHECK (delivery_status IN ('Sent', 'Failed', 'Bounced', 'Scheduled')),
        message_id NVARCHAR(255),  -- AWS SES Message ID
        error_message NVARCHAR(MAX),
        
        FOREIGN KEY (confirmation_id) REFERENCES email_confirmations(id) ON DELETE CASCADE,
        FOREIGN KEY (campaign_id) REFERENCES email_campaigns(id) ON DELETE SET NULL
    );
    
    PRINT 'Table [email_logs] created successfully.';
END
ELSE
BEGIN
    PRINT 'Table [email_logs] already exists.';
END
GO

-- =====================================================
-- 8. AUDIT LOGS TABLE
-- =====================================================
-- Tracks all system actions for audit trail
IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[audit_logs]') AND type in (N'U'))
BEGIN
    CREATE TABLE audit_logs (
        id INT IDENTITY(1,1) PRIMARY KEY,
        user_email NVARCHAR(255),
        action NVARCHAR(255) NOT NULL,
        category NVARCHAR(100),
        reference_id INT,
        extra1 NVARCHAR(500),
        extra2 NVARCHAR(500),
        created_at DATETIME DEFAULT GETDATE()
    );
    
    PRINT 'Table [audit_logs] created successfully.';
END
ELSE
BEGIN
    PRINT 'Table [audit_logs] already exists.';
END
GO

-- =====================================================
-- 9. CONFIRMATION LOG TABLE
-- =====================================================
-- Tracks customer portal activities
IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[confirmation_log]') AND type in (N'U'))
BEGIN
    CREATE TABLE confirmation_log (
        id INT IDENTITY(1,1) PRIMARY KEY,
        activity NVARCHAR(255) NOT NULL,
        entity_role NVARCHAR(100),
        name NVARCHAR(255),
        role NVARCHAR(100),
        email NVARCHAR(255),
        ip_address NVARCHAR(50),
        date_time DATETIME DEFAULT GETDATE(),
        date_stamp DATETIME DEFAULT GETDATE(),
        created_at DATETIME DEFAULT GETDATE()
    );
    
    PRINT 'Table [confirmation_log] created successfully.';
END
ELSE
BEGIN
    PRINT 'Table [confirmation_log] already exists.';
END
GO

-- =====================================================
-- 10. REMINDER SETTINGS TABLE
-- =====================================================
-- Stores automated reminder configuration
IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[reminder_settings]') AND type in (N'U'))
BEGIN
    CREATE TABLE reminder_settings (
        id INT IDENTITY(1,1) PRIMARY KEY,
        reminder_type NVARCHAR(50) CHECK (reminder_type IN ('daily', 'weekly', 'custom')),
        is_enabled BIT DEFAULT 1,
        send_time TIME,
        days_wait INT,
        day_of_week NVARCHAR(20),
        created_by NVARCHAR(255),
        created_at DATETIME DEFAULT GETDATE(),
        updated_at DATETIME DEFAULT GETDATE()
    );
    
    PRINT 'Table [reminder_settings] created successfully.';
END
ELSE
BEGIN
    PRINT 'Table [reminder_settings] already exists.';
END
GO

-- =====================================================
-- CREATE INDEXES FOR PERFORMANCE
-- =====================================================
PRINT 'Creating indexes for performance optimization...';

-- Index on email_confirmations for faster lookups
IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'IX_email_confirmations_email' AND object_id = OBJECT_ID('email_confirmations'))
BEGIN
    CREATE INDEX IX_email_confirmations_email ON email_confirmations(email);
    PRINT 'Index [IX_email_confirmations_email] created.';
END

IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'IX_email_confirmations_users_email' AND object_id = OBJECT_ID('email_confirmations'))
BEGIN
    CREATE INDEX IX_email_confirmations_users_email ON email_confirmations(users_email);
    PRINT 'Index [IX_email_confirmations_users_email] created.';
END

IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'IX_email_confirmations_batch' AND object_id = OBJECT_ID('email_confirmations'))
BEGIN
    CREATE INDEX IX_email_confirmations_batch ON email_confirmations(batch);
    PRINT 'Index [IX_email_confirmations_batch] created.';
END

-- Index on users table
IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'IX_users_email' AND object_id = OBJECT_ID('users'))
BEGIN
    CREATE INDEX IX_users_email ON users(email);
    PRINT 'Index [IX_users_email] created.';
END

-- Index on email_logs for faster queries
IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'IX_email_logs_confirmation_id' AND object_id = OBJECT_ID('email_logs'))
BEGIN
    CREATE INDEX IX_email_logs_confirmation_id ON email_logs(confirmation_id);
    PRINT 'Index [IX_email_logs_confirmation_id] created.';
END

GO

-- =====================================================
-- SAMPLE DATA (OPTIONAL - UNCOMMENT TO INSERT)
-- =====================================================
/*
-- Insert a Super Admin user (default password: admin123)
IF NOT EXISTS (SELECT * FROM users WHERE email = 'admin@example.com')
BEGIN
    INSERT INTO users (name, email, password, designation, role, status, created_at)
    VALUES ('Super Admin', 'admin@example.com', 'admin123', 'System Administrator', 'Super Admin', 'Active', GETDATE());
    PRINT 'Default Super Admin user created (email: admin@example.com, password: admin123)';
END
*/

-- =====================================================
-- COMPLETION MESSAGE
-- =====================================================
PRINT '';
PRINT '=====================================================';
PRINT 'Database setup completed successfully!';
PRINT '=====================================================';
PRINT 'Database Name: email_confimation';
PRINT 'Total Tables Created: 10';
PRINT '';
PRINT 'Tables:';
PRINT '  1. users - User accounts and authentication';
PRINT '  2. registrations - User registration requests';
PRINT '  3. email_campaigns - Email campaign management';
PRINT '  4. email_confirmations - Main confirmation records';
PRINT '  5. confirmation_responses - Customer responses';
PRINT '  6. reconciliation_data - Reconciliation details';
PRINT '  7. email_logs - Email tracking';
PRINT '  8. audit_logs - System audit trail';
PRINT '  9. confirmation_log - Customer portal activities';
PRINT ' 10. reminder_settings - Automated reminder config';
PRINT '';
PRINT 'Next Steps:';
PRINT '  1. Update database connection in database/db.py';
PRINT '  2. Configure AWS SES credentials in .env file';
PRINT '  3. Create a Super Admin user account';
PRINT '  4. Run the Flask application: python app.py';
PRINT '=====================================================';
GO
