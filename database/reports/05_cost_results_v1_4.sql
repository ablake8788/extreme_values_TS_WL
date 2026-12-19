/* ============================================================================
   05_cost_results_v1_4.sql
   Cost and savings of every saved run, in the history database (PBI_Projects),
   for reporting ("total savings per site per month"):

     ta.CostResult              one row per saved run (PeriodType 'Run') and one per
                                month of the run (PeriodType 'Month'): incidents, leak
                                minutes, gallons (WL) or abnormal hours, kWh (TS), the
                                cost, cost per year, savings and the rates used.
                                Filled by the app when a run is saved to history
                                (services/cost_results.py); older runs: the
                                "Update cost results" button on the Analytics TS & WL
                                Summary tab, or python tools\backfill_cost_results.py
     ta.vw_CostResult           the rows with customer, site, sensor and run details
     ta.vw_CostBySiteMonth      totals per customer, site, kind (TS / WL) and month,
                                newest saved run per sensor and month (re-saving the
                                same data does not count twice)

   Each step is its own batch and PRINTs what it did. Safe to run again.
   Needs the history schema first (titanium_analytics_history.sql or
   database\reports\00_full_database_build.sql).
   Run in the database tool (connected to the database server of [history] in config.local.ini): F5
   ============================================================================ */
USE PBI_Projects;
GO
PRINT CONCAT('Database: ', DB_NAME(), '   login: ', SUSER_SNAME());
GO
IF OBJECT_ID(N'ta.AnalysisRun', N'U') IS NULL
    RAISERROR('ta.AnalysisRun is missing - run the history schema script first.', 16, 1);
GO

IF OBJECT_ID(N'ta.CostResult', N'U') IS NULL
BEGIN
    CREATE TABLE ta.CostResult (
        CostResultId     BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_CostResult PRIMARY KEY,
        AnalysisRunId    INT             NOT NULL CONSTRAINT FK_CostResult_Run REFERENCES ta.AnalysisRun (AnalysisRunId),
        PeriodType       VARCHAR(10)     NOT NULL,             -- 'Run' (the whole run) | 'Month'
        PeriodStart      DATE            NOT NULL,             -- first day with data (Month: in that month)
        PeriodEnd        DATE            NOT NULL,             -- last day with data
        MonthStart       DATE            NULL,                 -- Month rows: the 1st of the month (for reporting)
        Kind             CHAR(2)         NOT NULL,             -- 'TS' (time series) | 'WL' (water leak)
        Days             DECIMAL(9,2)    NULL,                 -- days covered by the data (Run rows)
        Sensors          INT             NULL,
        -- water leak
        Incidents        INT             NULL,
        LeakMinutes      DECIMAL(18,2)   NULL,
        Gallons          DECIMAL(18,2)   NULL,
        WaterCost        DECIMAL(18,2)   NULL,
        IncidentCost     DECIMAL(18,2)   NULL,
        -- time series
        AbnormalHours    DECIMAL(18,2)   NULL,
        AbnormalShare    DECIMAL(9,6)    NULL,                 -- 0..1
        Kwh              DECIMAL(18,2)   NULL,
        -- money ($)
        TotalCost        DECIMAL(18,2)   NOT NULL,             -- cost in the period
        CostPerYear      DECIMAL(18,2)   NULL,                 -- Run rows: total x 365 / days
        Savings          DECIMAL(18,2)   NULL,                 -- savings in the period if the causes are fixed
        SavingsPerYear   DECIMAL(18,2)   NULL,                 -- Run rows
        RatesJson        NVARCHAR(MAX)   NULL,                 -- the [costs] rates used
        CalculatedAtUtc  DATETIME2(0)    NOT NULL CONSTRAINT DF_CostResult_At DEFAULT SYSUTCDATETIME(),
        AppBuild         INT             NULL,
        CONSTRAINT UQ_CostResult UNIQUE (AnalysisRunId, PeriodType, PeriodStart),
        CONSTRAINT CK_CostResult_Type CHECK (PeriodType IN ('Run', 'Month')),
        CONSTRAINT CK_CostResult_Kind CHECK (Kind IN ('TS', 'WL')),
        CONSTRAINT CK_CostResult_Rates CHECK (RatesJson IS NULL OR ISJSON(RatesJson) = 1),
        CONSTRAINT CK_CostResult_Period CHECK (PeriodStart <= PeriodEnd)
    );
    PRINT 'Created ta.CostResult';
END
ELSE PRINT 'ta.CostResult already there';
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_CostResult_Month')
BEGIN
    CREATE INDEX IX_CostResult_Month ON ta.CostResult (PeriodType, MonthStart) INCLUDE (AnalysisRunId, TotalCost, Savings);
    PRINT 'Created IX_CostResult_Month';
END
GO

CREATE OR ALTER VIEW ta.vw_CostResult AS
SELECT c.CostResultId, c.AnalysisRunId, ar.RunAtUtc, ar.RunBy, c.PeriodType, c.PeriodStart, c.PeriodEnd, c.MonthStart,
       c.Kind, se.Customer, si.SiteName, se.SensorCategory, se.ChannelName, se.SensorExternalId, se.NetworkId,
       ar.ValueColumn, sf.FileName, c.Days, c.Sensors, c.Incidents, c.LeakMinutes, c.Gallons, c.WaterCost, c.IncidentCost,
       c.AbnormalHours, c.AbnormalShare, c.Kwh, c.TotalCost, c.CostPerYear, c.Savings, c.SavingsPerYear,
       c.RatesJson, c.CalculatedAtUtc, c.AppBuild, ar.SensorId
FROM ta.CostResult AS c
JOIN ta.AnalysisRun AS ar ON ar.AnalysisRunId = c.AnalysisRunId
JOIN ta.Sensor      AS se ON se.SensorId = ar.SensorId
JOIN ta.Site        AS si ON si.SiteId = se.SiteId
JOIN ta.SourceFile  AS sf ON sf.SourceFileId = ar.SourceFileId;
GO
PRINT 'View ta.vw_CostResult ready';
GO

CREATE OR ALTER VIEW ta.vw_CostBySiteMonth AS
WITH m AS (
    SELECT v.*, ROW_NUMBER() OVER (PARTITION BY v.SensorId, v.ValueColumn, v.MonthStart
                                   ORDER BY v.RunAtUtc DESC, v.AnalysisRunId DESC) AS Newest
    FROM ta.vw_CostResult AS v
    WHERE v.PeriodType = 'Month'
)
SELECT Customer, SiteName, Kind, MonthStart,
       COUNT(DISTINCT SensorId)        AS Sensors,
       COUNT(DISTINCT AnalysisRunId)   AS Runs,
       SUM(Incidents)                  AS Incidents,
       SUM(LeakMinutes)                AS LeakMinutes,
       SUM(Gallons)                    AS Gallons,
       SUM(AbnormalHours)              AS AbnormalHours,
       SUM(Kwh)                        AS Kwh,
       SUM(TotalCost)                  AS TotalCost,
       SUM(Savings)                    AS Savings
FROM m
WHERE Newest = 1
GROUP BY Customer, SiteName, Kind, MonthStart;
GO
PRINT 'View ta.vw_CostBySiteMonth ready';
GO

/* Checks
     SELECT TOP (50) * FROM ta.vw_CostBySiteMonth ORDER BY MonthStart DESC, SiteName;
     SELECT TOP (50) * FROM ta.vw_CostResult WHERE PeriodType = 'Run' ORDER BY RunAtUtc DESC;
     -- total savings per site per year
     SELECT SiteName, YEAR(MonthStart) AS [Year], SUM(Savings) AS Savings, SUM(TotalCost) AS Cost
     FROM ta.vw_CostBySiteMonth GROUP BY SiteName, YEAR(MonthStart) ORDER BY 1, 2;
*/
