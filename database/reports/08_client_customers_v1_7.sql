/* ============================================================================
   08_client_customers_v1_7.sql
   Which customers' data a client user may see (set by an admin on the Security tab):

     ta.AppUserCustomer   one row per client user and customer (ta.Sensor.Customer).
                          A client sees in TS History, WL History and the Summary tab only
                          the runs and summary reports of these customers, plus the runs
                          and summaries they saved themselves (RunBy / GeneratedBy).
                          No rows = only their own runs. Not used for admins.

   Safe to run again. The app runs it itself: python -m app.services.db_upgrade (version 1.7).
   Needs 06_security_users_v1_5.sql first.
   ============================================================================ */
USE PBI_Projects;
GO
PRINT CONCAT('Database: ', DB_NAME(), '   login: ', SUSER_SNAME());
GO
IF OBJECT_ID(N'ta.AppUser', N'U') IS NULL
    RAISERROR('ta.AppUser is missing - run 06_security_users_v1_5.sql first.', 16, 1);
GO

IF OBJECT_ID(N'ta.AppUserCustomer', N'U') IS NULL
BEGIN
    CREATE TABLE ta.AppUserCustomer (
        AppUserId   INT            NOT NULL CONSTRAINT FK_AppUserCustomer_User REFERENCES ta.AppUser (AppUserId),
        Customer    NVARCHAR(200)  NOT NULL,                 -- as in ta.Sensor.Customer
        AddedAt     DATETIME2(0)   NOT NULL CONSTRAINT DF_AppUserCustomer_AddedAt DEFAULT (SYSUTCDATETIME()),
        AddedBy     NVARCHAR(80)   NULL,
        CONSTRAINT PK_AppUserCustomer PRIMARY KEY (AppUserId, Customer)
    );
    PRINT 'Created ta.AppUserCustomer';
END
ELSE PRINT 'ta.AppUserCustomer already there';
GO

CREATE OR ALTER VIEW ta.vw_AppUserCustomer AS
SELECT u.AppUserId, u.UserName, u.DisplayName, u.RoleName, u.IsActive, c.Customer, c.AddedAt, c.AddedBy
FROM ta.AppUserCustomer AS c
JOIN ta.AppUser AS u ON u.AppUserId = c.AppUserId;
GO
PRINT 'Created / updated ta.vw_AppUserCustomer';
GO
