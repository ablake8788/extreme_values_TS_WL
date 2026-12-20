/* ============================================================================
   09_activity_log_v1_8.sql
   Activity log: who did what, when, on which site / file / run / report.

     ta.ActivityLog       one row per action in the app: sign-in (and failed sign-in), sign-out,
                          upload, run analysis, reports (Word / Excel / AI / cost / trends / summary),
                          downloads, email, save to history, history and summary views, Security tab
                          changes ... with user name, role, IP address, result and duration.
                          Written by app/services/activity_log.py (also to logs\activity_YYYY-MM.log).
     ta.vw_ActivityLog    the log with the run's site, sensor and customer (when a run is involved)

   Shown to admins on the Security tab (Activity log). Safe to run again.
   The app runs it itself: python -m app.services.db_upgrade (version 1.8).
   ============================================================================ */
USE PBI_Projects;
GO
PRINT CONCAT('Database: ', DB_NAME(), '   login: ', SUSER_SNAME());
GO

IF OBJECT_ID(N'ta.ActivityLog', N'U') IS NULL
BEGIN
    CREATE TABLE ta.ActivityLog (
        ActivityLogId  BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_ActivityLog PRIMARY KEY,
        AtUtc          DATETIME2(3)   NOT NULL CONSTRAINT DF_ActivityLog_At DEFAULT (SYSUTCDATETIME()),
        UserName       NVARCHAR(80)   NULL,       -- signed-in user (or the name typed at a failed sign-in)
        RoleName       VARCHAR(20)    NULL,       -- admin | client | local
        AppUserId      INT            NULL,       -- ta.AppUser id for database users
        Action         VARCHAR(60)    NOT NULL,   -- e.g. Sign in, Upload file, Run analysis, Word report
        Area           VARCHAR(20)    NULL,       -- TS | WL | Summary | History | Security | Sign-in | Utility
        Method         VARCHAR(10)    NULL,
        Path           NVARCHAR(300)  NULL,
        StatusCode     INT            NULL,       -- 200 ok, 4xx refused, 5xx error
        DurationMs     INT            NULL,
        SiteName       NVARCHAR(200)  NULL,       -- site / location given with the action
        Customer       NVARCHAR(200)  NULL,
        FileName       NVARCHAR(260)  NULL,       -- uploaded or source file
        AnalysisRunId  INT            NULL,       -- history run (see ta.vw_ActivityLog for its site)
        ReportName     NVARCHAR(260)  NULL,       -- generated / downloaded / emailed report
        Detail         NVARCHAR(1000) NULL,
        IpAddress      VARCHAR(45)    NULL,
        UserAgent      NVARCHAR(300)  NULL
    );
    CREATE INDEX IX_ActivityLog_At ON ta.ActivityLog (AtUtc DESC);
    CREATE INDEX IX_ActivityLog_User ON ta.ActivityLog (UserName, AtUtc DESC);
    PRINT 'Created ta.ActivityLog';
END
ELSE PRINT 'ta.ActivityLog already there';
GO

CREATE OR ALTER VIEW ta.vw_ActivityLog AS
SELECT a.ActivityLogId, a.AtUtc, a.UserName, a.RoleName, a.Action, a.Area, a.StatusCode, a.DurationMs,
       COALESCE(a.SiteName, si.SiteName) AS SiteName,
       COALESCE(a.Customer, se.Customer) AS Customer,
       se.ChannelName AS SensorName,
       a.FileName, a.AnalysisRunId, a.ReportName, a.Detail, a.IpAddress, a.Method, a.Path
FROM ta.ActivityLog AS a
LEFT JOIN ta.AnalysisRun AS ar ON ar.AnalysisRunId = a.AnalysisRunId
LEFT JOIN ta.Sensor AS se ON se.SensorId = ar.SensorId
LEFT JOIN ta.Site AS si ON si.SiteId = se.SiteId;
GO
PRINT 'Created / updated ta.vw_ActivityLog';
GO
