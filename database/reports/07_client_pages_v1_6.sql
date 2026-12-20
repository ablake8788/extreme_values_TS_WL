/* ============================================================================
   07_client_pages_v1_6.sql
   Which tab pages a client user may open (set by an admin on the Security tab):

     ta.AppUser.AllowedTabs   comma list of the client's pages, NULL = all client pages
                                analysis      TS Analysis
                                history       TS History
                                wl_analysis   WL Analysis
                                wl_history    WL History
                                summary       Analytics TS & WL Summary
                              e.g. 'analysis,history' = TS only, 'wl_analysis,wl_history' = WL only.
                              Not used for admins (they see everything).
     ta.vw_AppUser            now with AllowedTabs

   Safe to run again. The app runs it itself: python -m app.services.db_upgrade (version 1.6).
   Needs 06_security_users_v1_5.sql first.
   ============================================================================ */
USE PBI_Projects;
GO
PRINT CONCAT('Database: ', DB_NAME(), '   login: ', SUSER_SNAME());
GO
IF OBJECT_ID(N'ta.AppUser', N'U') IS NULL
    RAISERROR('ta.AppUser is missing - run 06_security_users_v1_5.sql first.', 16, 1);
GO

IF COL_LENGTH(N'ta.AppUser', N'AllowedTabs') IS NULL
BEGIN
    ALTER TABLE ta.AppUser ADD AllowedTabs VARCHAR(200) NULL;
    PRINT 'Added ta.AppUser.AllowedTabs';
END
ELSE PRINT 'ta.AppUser.AllowedTabs already there';
GO

IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = N'CK_AppUser_AllowedTabs')
BEGIN
    ALTER TABLE ta.AppUser ADD CONSTRAINT CK_AppUser_AllowedTabs CHECK
        (AllowedTabs IS NULL OR (LEN(AllowedTabs) > 0 AND AllowedTabs NOT LIKE '%[^a-z_,]%'));
    PRINT 'Added CK_AppUser_AllowedTabs';
END
GO

CREATE OR ALTER VIEW ta.vw_AppUser AS
SELECT u.AppUserId, u.UserName, u.DisplayName, u.Email, u.RoleName, u.IsActive, u.AllowedTabs,
       u.LastLoginAt, u.CreatedAt, u.CreatedBy, u.UpdatedAt, u.UpdatedBy
FROM ta.AppUser AS u;
GO
PRINT 'Created / updated ta.vw_AppUser (with AllowedTabs)';
GO
