/* ============================================================================
   06_security_users_v1_5.sql
   Sign-ins of the app, kept in the history database (PBI_Projects):

     ta.AppUser         one row per person: user name, name, email, role, password
                        hash (never the password), active or not, last sign-in.
                        Roles:  admin   everything, including the Security tab
                                client  the analytics and all its reports, without
                                        the admin and maintenance parts
     ta.AppUserAudit    who signed in, and who added / changed / disabled whom
     ta.vw_AppUser      the users without the password hash (for reporting)

   Managed in the app: Security tab (admins only). The admin password in
   config.local.ini keeps working, so you can always get in to add the first users.

   Each step is its own batch and PRINTs what it did. Safe to run again.
   The app runs it itself: python -m app.services.db_upgrade (version 1.5).
   ============================================================================ */
USE PBI_Projects;
GO
PRINT CONCAT('Database: ', DB_NAME(), '   login: ', SUSER_SNAME());
GO
IF SCHEMA_ID(N'ta') IS NULL
    RAISERROR('Schema ta is missing - run the history schema script first.', 16, 1);
GO

IF OBJECT_ID(N'ta.AppUser', N'U') IS NULL
BEGIN
    CREATE TABLE ta.AppUser (
        AppUserId     INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_AppUser PRIMARY KEY,
        UserName      NVARCHAR(80)   NOT NULL CONSTRAINT UQ_AppUser_UserName UNIQUE,
        DisplayName   NVARCHAR(120)  NULL,
        Email         NVARCHAR(254)  NULL,
        RoleName      VARCHAR(20)    NOT NULL CONSTRAINT CK_AppUser_Role CHECK (RoleName IN ('admin', 'client')),
        PasswordHash  NVARCHAR(255)  NOT NULL,                -- werkzeug scrypt / pbkdf2 hash
        IsActive      BIT            NOT NULL CONSTRAINT DF_AppUser_IsActive DEFAULT (1),
        LastLoginAt   DATETIME2(0)   NULL,                    -- UTC
        CreatedAt     DATETIME2(0)   NOT NULL CONSTRAINT DF_AppUser_CreatedAt DEFAULT (SYSUTCDATETIME()),
        CreatedBy     NVARCHAR(80)   NULL,
        UpdatedAt     DATETIME2(0)   NULL,
        UpdatedBy     NVARCHAR(80)   NULL
    );
    PRINT 'Created ta.AppUser';
END
ELSE PRINT 'ta.AppUser already there';
GO

IF OBJECT_ID(N'ta.AppUserAudit', N'U') IS NULL
BEGIN
    CREATE TABLE ta.AppUserAudit (
        AppUserAuditId BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_AppUserAudit PRIMARY KEY,
        AppUserId      INT            NULL CONSTRAINT FK_AppUserAudit_User REFERENCES ta.AppUser (AppUserId),
        UserName       NVARCHAR(80)   NOT NULL,
        Action         VARCHAR(30)    NOT NULL,              -- login | create | update | password
        Detail         NVARCHAR(400)  NULL,
        DoneBy         NVARCHAR(80)   NULL,
        DoneAt         DATETIME2(0)   NOT NULL CONSTRAINT DF_AppUserAudit_DoneAt DEFAULT (SYSUTCDATETIME())
    );
    CREATE INDEX IX_AppUserAudit_User ON ta.AppUserAudit (AppUserId, DoneAt);
    PRINT 'Created ta.AppUserAudit';
END
ELSE PRINT 'ta.AppUserAudit already there';
GO

CREATE OR ALTER VIEW ta.vw_AppUser AS
SELECT u.AppUserId, u.UserName, u.DisplayName, u.Email, u.RoleName, u.IsActive,
       u.LastLoginAt, u.CreatedAt, u.CreatedBy, u.UpdatedAt, u.UpdatedBy
FROM ta.AppUser AS u;
GO
PRINT 'Created / updated ta.vw_AppUser';
GO
