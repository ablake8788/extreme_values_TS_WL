/* ============================================================================
   04_summary_reports_v1_3.sql
   Adds the Analytics TS & WL Summary reports to the history database (PBI_Projects):

     ta.SummaryReport     one row per summary report saved from the
                          "Analytics TS & WL Summary" tab: who / when, customer, site,
                          Network Id, description, the summary text, what was tested,
                          the ratings and measured figures (JSON, to compare similar
                          reports) and the Word / Excel files byte for byte.
     ta.vw_SummaryReport  the list the tab shows (no file contents).

   Each step is its own batch and PRINTs what it did. Safe to run again.
   Needs the history schema (titanium_analytics_history.sql) first.
   Run in the database tool (connected to the database server of [history] in config.local.ini):
       File > Open > this file > Execute (F5)
   ============================================================================ */
USE PBI_Projects;
GO
PRINT CONCAT('Database: ', DB_NAME(), '   login: ', SUSER_SNAME());
GO
IF SCHEMA_ID(N'ta') IS NULL
    RAISERROR('Schema ta is missing - run database\tables\titanium_analytics_history.sql first.', 16, 1);
GO

IF OBJECT_ID(N'ta.SummaryReport', N'U') IS NULL
BEGIN
    CREATE TABLE ta.SummaryReport (
        SummaryReportId  INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_SummaryReport PRIMARY KEY,
        GeneratedAtUtc   DATETIME2(0)    NOT NULL CONSTRAINT DF_SummaryReport_At DEFAULT SYSUTCDATETIME(),
        GeneratedLocal   DATETIME2(0)    NULL,                 -- the time shown in the report (app's local time)
        GeneratedBy      NVARCHAR(128)   NOT NULL CONSTRAINT DF_SummaryReport_By DEFAULT SUSER_SNAME(),
        Customer         NVARCHAR(200)   NULL,                 -- 'Invesco'
        SiteName         NVARCHAR(200)   NULL,                 -- 'Ladd'
        NetworkId        NVARCHAR(200)   NULL,                 -- the files' Network Id
        Description      NVARCHAR(500)   NULL,                 -- typed on the tab: 'Q4 review for the owner'
        SummaryText      NVARCHAR(MAX)   NULL,                 -- section 1 lead
        TestedText       NVARCHAR(MAX)   NULL,                 -- section 2 in one paragraph
        OverallRating    VARCHAR(40)     NULL,                 -- 'Action needed' | 'On track, with improvements' | 'Meets industry standards'
        PeriodStart      DATE            NULL,                 -- data period of the report
        PeriodEnd        DATE            NULL,
        TsSources        INT             NULL,                 -- TS sources (current analysis or groups of saved runs)
        WlSources        INT             NULL,
        Readings         BIGINT          NULL,
        Sensors          INT             NULL,
        SavingsPerYear   DECIMAL(18,2)   NULL,
        RatingsJson      NVARCHAR(MAX)   NULL,                 -- {"Speed of the analyses": "Meets", ...}
        FactsJson        NVARCHAR(MAX)   NULL,                 -- measured figures, for comparing similar reports
        SourcesJson      NVARCHAR(MAX)   NULL,                 -- what it was built from (files, run ids)
        WordFileName     NVARCHAR(260)   NULL,
        WordContent      VARBINARY(MAX)  NULL,                 -- the .docx, byte for byte
        ExcelFileName    NVARCHAR(260)   NULL,
        ExcelContent     VARBINARY(MAX)  NULL,                 -- the .xlsx, byte for byte
        AppBuild         INT             NULL,
        AppVersion       VARCHAR(20)     NULL,
        CONSTRAINT CK_SummaryReport_Ratings CHECK (RatingsJson IS NULL OR ISJSON(RatingsJson) = 1),
        CONSTRAINT CK_SummaryReport_Facts   CHECK (FactsJson   IS NULL OR ISJSON(FactsJson) = 1),
        CONSTRAINT CK_SummaryReport_Sources CHECK (SourcesJson IS NULL OR ISJSON(SourcesJson) = 1),
        CONSTRAINT CK_SummaryReport_Period  CHECK (PeriodStart IS NULL OR PeriodEnd IS NULL OR PeriodStart <= PeriodEnd)
    );
    PRINT 'Created ta.SummaryReport';
END
ELSE PRINT 'ta.SummaryReport already there';
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_SummaryReport_Generated')
BEGIN
    CREATE INDEX IX_SummaryReport_Generated ON ta.SummaryReport (GeneratedAtUtc DESC);
    PRINT 'Created IX_SummaryReport_Generated';
END
GO
-- "Similar reports": same customer / site / Network Id
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_SummaryReport_Find')
BEGIN
    CREATE INDEX IX_SummaryReport_Find ON ta.SummaryReport (Customer, SiteName, NetworkId, GeneratedAtUtc DESC);
    PRINT 'Created IX_SummaryReport_Find';
END
GO

CREATE OR ALTER VIEW ta.vw_SummaryReport AS
SELECT SummaryReportId, GeneratedAtUtc, GeneratedLocal, GeneratedBy, Customer, SiteName, NetworkId, Description,
       SummaryText, TestedText, OverallRating, PeriodStart, PeriodEnd, TsSources, WlSources, Readings, Sensors,
       SavingsPerYear, WordFileName, ExcelFileName,
       DATALENGTH(WordContent) AS WordBytes, DATALENGTH(ExcelContent) AS ExcelBytes, AppBuild, AppVersion
FROM ta.SummaryReport;
GO
PRINT 'View ta.vw_SummaryReport ready';
GO

/* Checks
     SELECT TOP (20) * FROM ta.vw_SummaryReport ORDER BY GeneratedAtUtc DESC;
     SELECT OBJECT_ID('ta.SummaryReport') AS SummaryReportTable;
*/
