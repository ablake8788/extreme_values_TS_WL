/* ============================================================================
   10_must_change_password_v1_9.sql
   Temporary passwords: a user whose password was set by an admin (new user, or a password reset
   on the Security tab) must choose their own password at the next sign-in.

     ta.AppUser.MustChangePassword   1 = the password is temporary: after signing in, the user sees
                                     only "Choose your own password" until they change it
                                     0 = the user chose it (set back to 0 by that change)
     ta.vw_AppUser                   now with MustChangePassword

   Users that exist before this upgrade keep 0. Safe to run again.
   The app runs it itself: python -m app.services.db_upgrade (version 1.9).
   ============================================================================ */
USE PBI_Projects;
GO
PRINT CONCAT('Database: ', DB_NAME(), '   login: ', SUSER_SNAME());
GO
IF OBJECT_ID(N'ta.AppUser', N'U') IS NULL
    RAISERROR('ta.AppUser is missing - run 06_security_users_v1_5.sql first.', 16, 1);
GO

IF COL_LENGTH(N'ta.AppUser', N'MustChangePassword') IS NULL
BEGIN
    ALTER TABLE ta.AppUser ADD MustChangePassword BIT NOT NULL
        CONSTRAINT DF_AppUser_MustChangePassword DEFAULT (0);
    PRINT 'Added ta.AppUser.MustChangePassword';
END
ELSE PRINT 'ta.AppUser.MustChangePassword already there';
GO

CREATE OR ALTER VIEW ta.vw_AppUser AS
SELECT u.AppUserId, u.UserName, u.DisplayName, u.Email, u.RoleName, u.IsActive, u.AllowedTabs, u.MustChangePassword,
       u.LastLoginAt, u.CreatedAt, u.CreatedBy, u.UpdatedAt, u.UpdatedBy
FROM ta.AppUser AS u;
GO
PRINT 'Created / updated ta.vw_AppUser (with MustChangePassword)';
GO
