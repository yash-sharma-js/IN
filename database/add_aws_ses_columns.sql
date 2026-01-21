-- Add AWS SES configuration columns to users table
-- Run this script in SQL Server to add the new columns

ALTER TABLE users
ADD 
    aws_access_key_id NVARCHAR(255) NULL,
    aws_secret_access_key NVARCHAR(500) NULL,
    aws_region NVARCHAR(50) NULL,
    ses_source_name NVARCHAR(255) NULL,
    ses_source_domain NVARCHAR(255) NULL;

-- Example: After adding these columns, for a user with:
-- ses_source_name = 'noreply'
-- ses_source_domain = 'falconx.in'
-- The SES_SOURCE_EMAIL would be: noreply@falconx.in

-- If you want to set default values from .env (optional):
-- UPDATE users 
-- SET aws_access_key_id = 'YOUR_AWS_ACCESS_KEY_ID',
--     aws_secret_access_key = 'YOUR_AWS_SECRET_ACCESS_KEY',
--     aws_region = 'ap-south-1',
--     ses_source_name = 'confirmation',
--     ses_source_domain = 'yourdomain.com'
-- WHERE id = 1;
