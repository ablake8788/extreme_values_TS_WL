/* ============================================================================
   00_full_database_build.sql
   Extreme & Change Analytics Lab TS & WL (extreme_values_TS_WL) - history database

   ONE script that builds the FULL database image from nothing, step by step:
   the database PBI_Projects, schemas ta / stg, 14 tables, 8 indexes,
   2 load procedures, 7 views, starter data, app access (server) and a check.
   Version 1.4 image (2026-12-14): history 1.0-1.2 + Analytics TS & WL Summary (1.3)
   + cost results per run and month (1.4).

   HOW TO RUN
     Database tool > connect to the database server of [history] in config.local.ini
     (PC: localhost; server: .\SQLEXPRESS1) > File > Open > this file > F5.
     Each step is its own batch and PRINTs "STEP n/29". Safe to run again:
     objects are created only if missing; procedures / views are replaced.
     Another database name? Replace PBI_Projects in steps 1, 2 and 29.

   STEPS
      1. Create the database PBI_Projects
         database (compatibility level 130+ for the JSON functions)
      2. Switch to PBI_Projects and set the session options
         USE, ANSI_NULLS, QUOTED_IDENTIFIER
      3. Create the schemas ta (typed history) and stg (staging)
         schemas ta, stg
      4. Table ta.Site
         sites (one row per site name)
      5. Table ta.Sensor + unique index
         sensors (channel, units, SensorID, category, location, Network Id, customer, address)
      6. Table ta.SourceFile
         the original uploaded / Live file, byte for byte
      7. Table stg.RawReading
         file rows as text (staging)
      8. Table ta.RawReading + index
         typed readings (UTC + local time, Day/Night, value, outside temperature)
      9. Table ta.ReferenceDocument
         versions of Titanium_analytics.docx
     10. Table ta.AnalysisRun
         who / when / which file / all parameters / app build
     11. Table ta.ResultFile
         the results CSV, byte for byte
     12. Table stg.AnalysisResult
         results CSV rows as text (staging)
     13. Table ta.AnalysisResult + 2 indexes
         typed results, one row per reading
     14. Table ta.TimeGap
         readings removed by Max time gap
     15. Table ta.Report + index
         each Word / Excel report of a run + its facts
     16. Table ta.SummaryReport + 2 indexes
         Analytics TS & WL Summary reports (tab: Analytics TS & WL Summary)
     17. Table ta.CostResult + index
         cost and savings of each saved run: one row per run and per month (for reporting)
     18. Procedure ta.usp_LoadRawReadings
         ETL: stg.RawReading -> ta.RawReading
     19. Procedure ta.usp_LoadAnalysisResults
         ELT: stg.AnalysisResult -> ta.AnalysisResult
     20. View ta.vw_RawReading_SourceLayout
         raw readings in the original file layout
     21. View ta.vw_Reading
         one reading per sensor and time (newest upload wins)
     22. View ta.vw_AnalysisResult_CsvLayout
         results in the app's CSV column order
     23. View ta.vw_RunHistory
         one line per analysis run (TS History / WL History)
     24. View ta.vw_SummaryReport
         the saved summary reports list (no file contents)
     25. View ta.vw_CostResult
         cost rows with customer, site, sensor and run
     26. View ta.vw_CostBySiteMonth
         cost and savings per customer, site, kind and month (newest run per sensor)
     27. Starter data
         site Jensen Beach + sensor AHU 1 (channel 0)
     28. App access on the SERVER (optional - changes security)
         login + database user + read/write/execute for the account the app runs as. Only on the server 
     29. Verify the full image
         every table / view / procedure present, counts, version columns

   The statements are the same as in the step-by-step scripts:
     database\sql\00_create_database.sql, 01_create_schemas.sql,
     database\tables\titanium_analytics_history.sql (sections 1-8),
     database\reports\04_summary_reports_v1_3.sql,
     database\reports\05_cost_results_v1_4.sql,
     database\sql\04_history_utility.sql (section 5, app access).
   An EXISTING older database is upgraded instead with
     database\tables\02_upgrade_history_v1_1.sql (1.0 -> 1.1),
     database\tables\03_upgrade_history_v1_2.sql (1.1 -> 1.2),
     database\reports\04_summary_reports_v1_3.sql (1.2 -> 1.3),
     database\reports\05_cost_results_v1_4.sql (1.3 -> 1.4).
   List of every step and statement: database\reports\00_full_database_build_steps.md
   ============================================================================ */
SET NOCOUNT ON;
GO

/* ============================================================================
   STEP 1/29  Create the database PBI_Projects
   database (compatibility level 130+ for the JSON functions)
   ============================================================================ */
PRINT 'STEP 1/29  Create the database PBI_Projects';
GO

USE master;
GO

IF DB_ID(N'PBI_Projects') IS NULL
BEGIN
    CREATE DATABASE PBI_Projects;          -- files in the instance's default data / log folders
    PRINT '   created database PBI_Projects';
END
ELSE PRINT '   database PBI_Projects already there - not changed';
GO

IF (SELECT compatibility_level FROM sys.databases WHERE name = N'PBI_Projects') < 130
BEGIN
    ALTER DATABASE PBI_Projects SET COMPATIBILITY_LEVEL = 130;
    PRINT '   compatibility level raised to 130 (JSON functions)';
END
GO

/* ============================================================================
   STEP 2/29  Switch to PBI_Projects and set the session options
   USE, ANSI_NULLS, QUOTED_IDENTIFIER
   ============================================================================ */
PRINT 'STEP 2/29  Switch to PBI_Projects and set the session options';
GO

USE PBI_Projects;
GO

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

/* ============================================================================
   STEP 3/29  Create the schemas ta (typed history) and stg (staging)
   schemas ta, stg
   ============================================================================ */
PRINT 'STEP 3/29  Create the schemas ta (typed history) and stg (staging)';
GO

IF SCHEMA_ID(N'ta')  IS NULL EXEC (N'CREATE SCHEMA ta  AUTHORIZATION dbo');   -- core, typed history
GO

IF SCHEMA_ID(N'stg') IS NULL EXEC (N'CREATE SCHEMA stg AUTHORIZATION dbo');   -- staging, text as loaded
GO

/* ============================================================================
   STEP 4/29  Table ta.Site
   sites (one row per site name)
   ============================================================================ */
PRINT 'STEP 4/29  Table ta.Site';
GO

IF OBJECT_ID(N'ta.Site', N'U') IS NULL
CREATE TABLE ta.Site (
    SiteId          INT IDENTITY(1,1)  NOT NULL CONSTRAINT PK_Site PRIMARY KEY,
    SiteName        NVARCHAR(100)      NOT NULL,              -- 'Jensen Beach'
    Timezone        VARCHAR(64)        NOT NULL,              -- 'America/New_York'
    Notes           NVARCHAR(500)      NULL,
    CreatedAtUtc    DATETIME2(0)       NOT NULL CONSTRAINT DF_Site_Created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_Site_Name UNIQUE (SiteName)
);
GO

/* ============================================================================
   STEP 5/29  Table ta.Sensor + unique index
   sensors (channel, units, SensorID, category, location, Network Id, customer, address)
   ============================================================================ */
PRINT 'STEP 5/29  Table ta.Sensor + unique index';
GO

IF OBJECT_ID(N'ta.Sensor', N'U') IS NULL
CREATE TABLE ta.Sensor (
    SensorId        INT IDENTITY(1,1)  NOT NULL CONSTRAINT PK_Sensor PRIMARY KEY,
    SiteId          INT                NOT NULL CONSTRAINT FK_Sensor_Site REFERENCES ta.Site (SiteId),
    EquipmentName   NVARCHAR(100)      NOT NULL,              -- 'AHU 1'
    ChannelName     NVARCHAR(150)      NOT NULL,              -- 'AHU 1 (channel 0)'  (column header in the file)
    Measurement     NVARCHAR(50)       NOT NULL,              -- 'Temperature'
    UnitName        NVARCHAR(30)       NULL,                  -- 'Fahrenheit'         (units row in the file)
    UnitSymbol      NVARCHAR(10)       NULL,                  -- N'°F'
    SensorExternalId NVARCHAR(64)      NULL,                  -- the file's SensorID, e.g. '0D67DB89-EC85-...'
    SensorCategory  NVARCHAR(100)      NULL,                  -- 'AHU1 temperature'
    SensorLocation  NVARCHAR(300)      NULL,                  -- '1st Floor Lobby One Conference Room ...'
    NetworkId       NVARCHAR(64)       NULL,                  -- the file's Network Id
    Customer        NVARCHAR(150)      NULL,                  -- 'La-Z-Boy'
    Address         NVARCHAR(300)      NULL,
    IsActive        BIT                NOT NULL CONSTRAINT DF_Sensor_Active DEFAULT 1,
    CreatedAtUtc    DATETIME2(0)       NOT NULL CONSTRAINT DF_Sensor_Created DEFAULT SYSUTCDATETIME()
);
GO

-- one sensor per site + channel + SensorID (files without a SensorID: one per site + channel, as before)
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_Sensor_Channel_External')
   AND COL_LENGTH(N'ta.Sensor', N'SensorExternalId') IS NOT NULL
    CREATE UNIQUE INDEX UX_Sensor_Channel_External ON ta.Sensor (SiteId, ChannelName, SensorExternalId);
GO

/* ============================================================================
   STEP 6/29  Table ta.SourceFile
   the original uploaded / Live file, byte for byte
   ============================================================================ */
PRINT 'STEP 6/29  Table ta.SourceFile';
GO

IF OBJECT_ID(N'ta.SourceFile', N'U') IS NULL
CREATE TABLE ta.SourceFile (
    SourceFileId     INT IDENTITY(1,1)  NOT NULL CONSTRAINT PK_SourceFile PRIMARY KEY,
    SensorId         INT                NOT NULL CONSTRAINT FK_SourceFile_Sensor REFERENCES ta.Sensor (SensorId),
    FileName         NVARCHAR(260)      NOT NULL,             -- 'Jensen_Beach_AHU1_temperature.xlsx'
    FileExtension    VARCHAR(10)        NOT NULL,             -- '.xlsx' '.xlsm' '.csv'
    SheetName        NVARCHAR(128)      NULL,                 -- 'Sheet1'
    FileSizeBytes    BIGINT             NOT NULL,
    FileSha256       BINARY(32)         NOT NULL,             -- same file is stored once per sensor
    FileContent      VARBINARY(MAX)     NOT NULL,             -- the original file, byte for byte
    SourceType       VARCHAR(10)        NOT NULL CONSTRAINT DF_SourceFile_Type DEFAULT 'Upload',  -- Upload | Live
    SourceRef        NVARCHAR(MAX)      NULL,                 -- Live: site_id, point_id, date range (JSON)
    HeaderJson       NVARCHAR(MAX)      NULL,                 -- column headers + units row as read
    ReadingCount     INT                NULL,
    FirstReadingUtc  DATETIME2(0)       NULL,
    LastReadingUtc   DATETIME2(0)       NULL,
    LoadStatus       VARCHAR(20)        NOT NULL CONSTRAINT DF_SourceFile_Status DEFAULT 'Staged',
    LoadMessage      NVARCHAR(1000)     NULL,
    LoadedAtUtc      DATETIME2(0)       NOT NULL CONSTRAINT DF_SourceFile_Loaded DEFAULT SYSUTCDATETIME(),
    LoadedBy         NVARCHAR(128)      NOT NULL CONSTRAINT DF_SourceFile_By DEFAULT SUSER_SNAME(),
    CONSTRAINT UQ_SourceFile_Sha_Sensor UNIQUE (FileSha256, SensorId),
    CONSTRAINT CK_SourceFile_Status CHECK (LoadStatus IN ('Staged', 'Loaded', 'Failed')),
    CONSTRAINT CK_SourceFile_Header CHECK (HeaderJson IS NULL OR ISJSON(HeaderJson) = 1),
    CONSTRAINT CK_SourceFile_Type   CHECK (SourceType IN ('Upload', 'Live')),
    CONSTRAINT CK_SourceFile_Ref    CHECK (SourceRef IS NULL OR ISJSON(SourceRef) = 1)
);
GO

/* ============================================================================
   STEP 7/29  Table stg.RawReading
   file rows as text (staging)
   ============================================================================ */
PRINT 'STEP 7/29  Table stg.RawReading';
GO

-- Rows exactly as read from the file (all text). Filled by the app, then
-- ta.usp_LoadRawReadings types them into ta.RawReading.
IF OBJECT_ID(N'stg.RawReading', N'U') IS NULL
CREATE TABLE stg.RawReading (
    SourceFileId     INT                NOT NULL,
    SourceRowNumber  INT                NOT NULL,             -- line in the file (header = 1, as in the app's gap listing)
    DateText         NVARCHAR(30)       NULL,                 -- 'Date'            e.g. '08/01/2025' or '2025-08-01 00:00:00'
    TimeText         NVARCHAR(20)       NULL,                 -- 'Time'            e.g. '11:29:27'
    TimezoneText     NVARCHAR(64)       NULL,                 -- 'Timezone'        e.g. 'America/New_York'
    EpochText        NVARCHAR(20)       NULL,                 -- 'Timestamp (UTC)' e.g. '1754062167'
    DayNightText     NVARCHAR(10)       NULL,                 -- 'Day/Night'
    ValueText        NVARCHAR(40)       NULL,                 -- 'AHU 1 (channel 0)' e.g. '73.2236'
    OutsideTempText  NVARCHAR(40)       NULL,                 -- 'Outside Temperature' e.g. '84.2' (blank when not measured)
    StagedAtUtc      DATETIME2(0)       NOT NULL CONSTRAINT DF_stgRaw_Staged DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_stgRawReading PRIMARY KEY (SourceFileId, SourceRowNumber)
);
GO

/* ============================================================================
   STEP 8/29  Table ta.RawReading + index
   typed readings (UTC + local time, Day/Night, value, outside temperature)
   ============================================================================ */
PRINT 'STEP 8/29  Table ta.RawReading + index';
GO

IF OBJECT_ID(N'ta.RawReading', N'U') IS NULL
CREATE TABLE ta.RawReading (
    RawReadingId     BIGINT IDENTITY(1,1) NOT NULL,
    SourceFileId     INT                NOT NULL CONSTRAINT FK_RawReading_File REFERENCES ta.SourceFile (SourceFileId),
    SensorId         INT                NOT NULL CONSTRAINT FK_RawReading_Sensor REFERENCES ta.Sensor (SensorId),
    SourceRowNumber  INT                NOT NULL,
    EpochSeconds     BIGINT             NULL,                 -- 'Timestamp (UTC)' as in the file
    TimestampUtc     DATETIME2(0)       NULL,                 -- from EpochSeconds
    LocalDate        DATE               NOT NULL,             -- 'Date'
    LocalTime        TIME(0)            NOT NULL,             -- 'Time'
    LocalTimestamp   DATETIME2(0)       NOT NULL,             -- Date + Time (what the app calls DateTime)
    Timezone         VARCHAR(64)        NULL,
    DayNight         VARCHAR(10)        NULL,
    Value            DECIMAL(12,4)      NOT NULL,             -- 4 decimals, as in the file
    OutsideTemperature DECIMAL(12,4)    NULL,                 -- the file's outside temperature at this reading
    CONSTRAINT PK_RawReading PRIMARY KEY CLUSTERED (SourceFileId, SourceRowNumber),
    CONSTRAINT UQ_RawReading_Id UNIQUE NONCLUSTERED (RawReadingId),
    CONSTRAINT CK_RawReading_DayNight CHECK (DayNight IS NULL OR DayNight IN ('Day', 'Night'))
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_RawReading_Sensor_Utc')
    CREATE INDEX IX_RawReading_Sensor_Utc ON ta.RawReading (SensorId, TimestampUtc) INCLUDE (Value, DayNight, LocalTimestamp);
GO

/* ============================================================================
   STEP 9/29  Table ta.ReferenceDocument
   versions of Titanium_analytics.docx
   ============================================================================ */
PRINT 'STEP 9/29  Table ta.ReferenceDocument';
GO

IF OBJECT_ID(N'ta.ReferenceDocument', N'U') IS NULL
CREATE TABLE ta.ReferenceDocument (
    ReferenceDocumentId INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_ReferenceDocument PRIMARY KEY,
    FileName         NVARCHAR(260)      NOT NULL,
    FileSha256       BINARY(32)         NOT NULL,
    FileContent      VARBINARY(MAX)     NOT NULL,
    ExtractedText    NVARCHAR(MAX)      NULL,                 -- the text the AI was given
    AddedAtUtc       DATETIME2(0)       NOT NULL CONSTRAINT DF_RefDoc_Added DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_ReferenceDocument_Sha UNIQUE (FileSha256)
);
GO

/* ============================================================================
   STEP 10/29  Table ta.AnalysisRun
   who / when / which file / all parameters / app build
   ============================================================================ */
PRINT 'STEP 10/29  Table ta.AnalysisRun';
GO

IF OBJECT_ID(N'ta.AnalysisRun', N'U') IS NULL
CREATE TABLE ta.AnalysisRun (
    AnalysisRunId       INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_AnalysisRun PRIMARY KEY,
    SourceFileId        INT            NOT NULL CONSTRAINT FK_Run_SourceFile REFERENCES ta.SourceFile (SourceFileId),
    SensorId            INT            NOT NULL CONSTRAINT FK_Run_Sensor REFERENCES ta.Sensor (SensorId),
    SheetName           NVARCHAR(128)  NULL,
    TimestampColumn     NVARCHAR(150)  NULL,                  -- 'DateTime'
    ValueColumn         NVARCHAR(150)  NOT NULL,              -- 'AHU 1 (channel 0) [Fahrenheit]'
    DateFrom            DATETIME2(0)   NULL,                  -- From / To time period (local time)
    DateTo              DATETIME2(0)   NULL,
    -- Extreme channel
    BaselineMethod      VARCHAR(20)    NOT NULL,              -- bollinger, ewma, percentile, iqr, mad
    WindowSize          INT            NOT NULL,              -- e.g. 96
    EwmaAlpha           DECIMAL(9,4)   NULL,
    K_E                 DECIMAL(9,4)   NULL,
    K_P                 DECIMAL(9,4)   NULL,
    N_P                 INT            NULL,
    N_M                 INT            NULL,
    K_M                 DECIMAL(9,4)   NULL,
    N_Exit              INT            NULL,
    PercentileP         DECIMAL(9,4)   NULL,
    K_IQR               DECIMAL(9,4)   NULL,
    -- Change channel
    RocWindow           INT            NULL,
    RocBaselineWindow   INT            NULL,
    RocK                DECIMAL(9,4)   NULL,
    FrequencyWindow     INT            NULL,
    FrequencyMinCount   INT            NULL,
    -- Materiality weights
    W_Magnitude         DECIMAL(9,4)   NULL,
    W_Duration          DECIMAL(9,4)   NULL,
    W_Frequency         DECIMAL(9,4)   NULL,
    -- Max time gap: readings after a longer gap are removed from the analysis (0 = off)
    MaxGapMinutes       DECIMAL(9,2)   NULL,
    SkippedReadings     INT            NULL,                  -- removed by Max time gap (see ta.TimeGap)
    ReadingsInFile      INT            NULL,                  -- readings in the period before removal
    ParametersJson      NVARCHAR(MAX)  NULL,                  -- everything the app sent, for exact re-runs
    FiltersJson         NVARCHAR(MAX)  NULL,                  -- step 2 choices: {"Site": ..., "SensorID": ...}
    OutsideColumn       NVARCHAR(150)  NULL,                  -- 'Outside Temperature [Fahrenheit]' (when the file has one)
    SummaryJson         NVARCHAR(MAX)  NULL,                  -- the app's result summary
    ResultRowCount      INT            NULL,
    AppBuild            INT            NULL,                  -- build number from the badge
    AppVersion          VARCHAR(20)    NULL,                  -- '1.0.12'
    GitCommit           VARCHAR(40)    NULL,
    RunAtUtc            DATETIME2(0)   NOT NULL CONSTRAINT DF_Run_At DEFAULT SYSUTCDATETIME(),
    RunBy               NVARCHAR(128)  NOT NULL CONSTRAINT DF_Run_By DEFAULT SUSER_SNAME(),
    Status              VARCHAR(20)    NOT NULL CONSTRAINT DF_Run_Status DEFAULT 'Created',
    CONSTRAINT CK_Run_Status CHECK (Status IN ('Created', 'ResultsLoaded', 'Failed')),
    CONSTRAINT CK_Run_Params  CHECK (ParametersJson IS NULL OR ISJSON(ParametersJson) = 1),
    CONSTRAINT CK_Run_Summary CHECK (SummaryJson IS NULL OR ISJSON(SummaryJson) = 1),
    CONSTRAINT CK_Run_Filters CHECK (FiltersJson IS NULL OR ISJSON(FiltersJson) = 1),
    CONSTRAINT CK_Run_Period  CHECK (DateFrom IS NULL OR DateTo IS NULL OR DateFrom <= DateTo)
);
GO

/* ============================================================================
   STEP 11/29  Table ta.ResultFile
   the results CSV, byte for byte
   ============================================================================ */
PRINT 'STEP 11/29  Table ta.ResultFile';
GO

-- The results file (CSV written by the app from the analysis, one row per kept reading)
IF OBJECT_ID(N'ta.ResultFile', N'U') IS NULL
CREATE TABLE ta.ResultFile (
    ResultFileId     INT IDENTITY(1,1)  NOT NULL CONSTRAINT PK_ResultFile PRIMARY KEY,
    AnalysisRunId    INT                NOT NULL CONSTRAINT FK_ResultFile_Run REFERENCES ta.AnalysisRun (AnalysisRunId),
    FileName         NVARCHAR(260)      NOT NULL,             -- 'extreme_results_20250801-20260925.csv'
    Scope            VARCHAR(10)        NOT NULL CONSTRAINT DF_ResultFile_Scope DEFAULT 'all',
    FileSizeBytes    BIGINT             NOT NULL,
    FileSha256       BINARY(32)         NOT NULL,
    FileContent      VARBINARY(MAX)     NOT NULL,             -- the CSV, byte for byte
    ResultRows         INT                NULL,
    LoadStatus       VARCHAR(20)        NOT NULL CONSTRAINT DF_ResultFile_Status DEFAULT 'Staged',
    LoadMessage      NVARCHAR(1000)     NULL,
    SavedAtUtc       DATETIME2(0)       NOT NULL CONSTRAINT DF_ResultFile_Saved DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_ResultFile_Sha UNIQUE (AnalysisRunId, FileSha256),
    CONSTRAINT CK_ResultFile_Scope  CHECK (Scope IN ('all', 'page', 'filtered')),
    CONSTRAINT CK_ResultFile_Status CHECK (LoadStatus IN ('Staged', 'Loaded', 'Failed'))
);
GO

/* ============================================================================
   STEP 12/29  Table stg.AnalysisResult
   results CSV rows as text (staging)
   ============================================================================ */
PRINT 'STEP 12/29  Table stg.AnalysisResult';
GO

-- The CSV rows loaded as-is (all text), same 30 columns as the file
IF OBJECT_ID(N'stg.AnalysisResult', N'U') IS NULL
CREATE TABLE stg.AnalysisResult (
    ResultFileId         INT            NOT NULL,
    SourceRowNumber      INT            NOT NULL,             -- data row in the CSV (1 = first)
    [Timestamp]          NVARCHAR(40)   NULL,
    [Value]              NVARCHAR(40)   NULL,
    AbnormalChangeFlag   NVARCHAR(10)   NULL,
    ConfirmedShiftFlag   NVARCHAR(10)   NULL,
    DeltaLower           NVARCHAR(40)   NULL,
    DeltaLower_pct       NVARCHAR(40)   NULL,
    DeltaUpper           NVARCHAR(40)   NULL,
    DeltaUpper_pct       NVARCHAR(40)   NULL,
    DeltaX               NVARCHAR(40)   NULL,
    EventEndTime         NVARCHAR(40)   NULL,
    EventStartTime       NVARCHAR(40)   NULL,
    ExtremeDirection     NVARCHAR(10)   NULL,
    ExtremeFlag          NVARCHAR(10)   NULL,
    FrequencyCount       NVARCHAR(20)   NULL,
    LowerLimit           NVARCHAR(40)   NULL,
    MaterialChangeFlag   NVARCHAR(10)   NULL,
    MaterialExtremeFlag  NVARCHAR(10)   NULL,
    MaterialityScore     NVARCHAR(40)   NULL,
    MeanZ_event          NVARCHAR(40)   NULL,
    MovingAverage        NVARCHAR(40)   NULL,
    PersistenceCount     NVARCHAR(20)   NULL,
    ROC                  NVARCHAR(40)   NULL,
    ROC_MeanBaseline     NVARCHAR(40)   NULL,
    ROC_StdDev           NVARCHAR(40)   NULL,
    ROC_ZScore           NVARCHAR(40)   NULL,
    RollingStdDev        NVARCHAR(40)   NULL,
    [State]              NVARCHAR(60)   NULL,
    UpperLimit           NVARCHAR(40)   NULL,
    ZScore               NVARCHAR(40)   NULL,
    TimeGap_min          NVARCHAR(40)   NULL,
    [Day/Night]          NVARCHAR(10)   NULL,
    OutsideTemperature   NVARCHAR(40)   NULL,
    StagedAtUtc          DATETIME2(0)   NOT NULL CONSTRAINT DF_stgRes_Staged DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_stgAnalysisResult PRIMARY KEY (ResultFileId, SourceRowNumber)
);
GO

/* ============================================================================
   STEP 13/29  Table ta.AnalysisResult + 2 indexes
   typed results, one row per reading
   ============================================================================ */
PRINT 'STEP 13/29  Table ta.AnalysisResult + 2 indexes';
GO

IF OBJECT_ID(N'ta.AnalysisResult', N'U') IS NULL
CREATE TABLE ta.AnalysisResult (
    AnalysisRunId        INT            NOT NULL CONSTRAINT FK_Result_Run REFERENCES ta.AnalysisRun (AnalysisRunId),
    RowNumber            INT            NOT NULL,
    ReadingTime          DATETIME2(0)   NOT NULL,             -- CSV 'Timestamp' (local time)
    Value                DECIMAL(12,4)  NOT NULL,
    DayNight             VARCHAR(10)    NULL,
    MovingAverage        FLOAT          NULL,
    RollingStdDev        FLOAT          NULL,
    UpperLimit           FLOAT          NULL,
    LowerLimit           FLOAT          NULL,
    ZScore               FLOAT          NULL,
    DeltaX               FLOAT          NULL,
    DeltaUpper           FLOAT          NULL,
    DeltaUpper_pct       FLOAT          NULL,
    DeltaLower           FLOAT          NULL,
    DeltaLower_pct       FLOAT          NULL,
    ExtremeFlag          BIT            NOT NULL,
    ExtremeDirection     VARCHAR(10)    NULL,
    [State]              VARCHAR(40)    NOT NULL,
    PersistenceCount     INT            NULL,
    EventStartTime       DATETIME2(0)   NULL,
    EventEndTime         DATETIME2(0)   NULL,
    MeanZ_event          FLOAT          NULL,
    ConfirmedShiftFlag   BIT            NOT NULL,
    MaterialExtremeFlag  BIT            NOT NULL,
    ROC                  FLOAT          NULL,
    ROC_MeanBaseline     FLOAT          NULL,
    ROC_StdDev           FLOAT          NULL,
    ROC_ZScore           FLOAT          NULL,
    AbnormalChangeFlag   BIT            NOT NULL,
    FrequencyCount       INT            NULL,
    MaterialChangeFlag   BIT            NOT NULL,
    MaterialityScore     FLOAT          NULL,
    TimeGap_min          FLOAT          NULL,                 -- minutes since the previous reading in the file
    OutsideTemperature   FLOAT          NULL,                 -- outside temperature at this reading (red line, gap)
    CONSTRAINT PK_AnalysisResult PRIMARY KEY CLUSTERED (AnalysisRunId, RowNumber),
    CONSTRAINT CK_Result_DayNight  CHECK (DayNight IS NULL OR DayNight IN ('Day', 'Night')),
    CONSTRAINT CK_Result_Direction CHECK (ExtremeDirection IS NULL OR ExtremeDirection IN ('upper', 'lower', 'none'))
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_AnalysisResult_Run_Time')
    CREATE INDEX IX_AnalysisResult_Run_Time ON ta.AnalysisResult (AnalysisRunId, ReadingTime) INCLUDE (Value, [State], DayNight);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_AnalysisResult_NotNormal')
    CREATE INDEX IX_AnalysisResult_NotNormal ON ta.AnalysisResult (AnalysisRunId, [State], ReadingTime)
    WHERE [State] <> 'Normal';
GO

/* ============================================================================
   STEP 14/29  Table ta.TimeGap
   readings removed by Max time gap
   ============================================================================ */
PRINT 'STEP 14/29  Table ta.TimeGap';
GO

IF OBJECT_ID(N'ta.TimeGap', N'U') IS NULL
CREATE TABLE ta.TimeGap (
    AnalysisRunId        INT            NOT NULL CONSTRAINT FK_TimeGap_Run REFERENCES ta.AnalysisRun (AnalysisRunId),
    GapNumber            INT            NOT NULL,             -- 'Gap #'
    BeforeTime           DATETIME2(0)   NULL,                 -- last kept reading before the gap (local time)
    BeforeValue          FLOAT          NULL,
    BeforeSourceRow      INT            NULL,                 -- line in the source file
    AfterTime            DATETIME2(0)   NOT NULL,             -- the removed reading
    AfterValue           FLOAT          NULL,
    AfterSourceRow       INT            NULL,
    GapMinutes           FLOAT          NOT NULL,
    GapHours             FLOAT          NULL,
    EstMissingReadings   INT            NULL,                 -- gap / usual interval
    IntervalMinutes      INT            NULL,                 -- usual interval between readings
    MeasuredOn           VARCHAR(12)    NULL,                 -- 'UTC' or 'local time'
    ContextJson          NVARCHAR(MAX)  NULL,                 -- Before:/After: columns (Timezone, Day/Night ...)
    CONSTRAINT PK_TimeGap PRIMARY KEY CLUSTERED (AnalysisRunId, GapNumber),
    CONSTRAINT CK_TimeGap_Context CHECK (ContextJson IS NULL OR ISJSON(ContextJson) = 1)
);
GO

/* ============================================================================
   STEP 15/29  Table ta.Report + index
   each Word / Excel report of a run + its facts
   ============================================================================ */
PRINT 'STEP 15/29  Table ta.Report + index';
GO

IF OBJECT_ID(N'ta.Report', N'U') IS NULL
CREATE TABLE ta.Report (
    ReportId             INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_Report PRIMARY KEY,
    AnalysisRunId        INT            NOT NULL CONSTRAINT FK_Report_Run REFERENCES ta.AnalysisRun (AnalysisRunId),
    ResultFileId         INT            NULL     CONSTRAINT FK_Report_ResultFile REFERENCES ta.ResultFile (ResultFileId),
    ReferenceDocumentId  INT            NULL     CONSTRAINT FK_Report_RefDoc REFERENCES ta.ReferenceDocument (ReferenceDocumentId),
    FileName             NVARCHAR(260)  NOT NULL,             -- 'extreme_results_20250801-20251231.docx'
    LocationLabel        NVARCHAR(150)  NULL,                 -- 'Jensen Beach, AHU 1 (channel 0)'
    UnitsLabel           NVARCHAR(10)   NULL,                 -- N'°F'
    Scope                VARCHAR(10)    NOT NULL CONSTRAINT DF_Report_Scope DEFAULT 'all',
    PeriodStart          DATETIME2(0)   NULL,
    PeriodEnd            DATETIME2(0)   NULL,
    AISource             VARCHAR(20)    NOT NULL,             -- 'openai' or 'built-in'
    AIModel              VARCHAR(60)    NULL,                 -- 'gpt-4o-mini'
    AINote               NVARCHAR(500)  NULL,
    RemovedSentences     INT            NULL,                 -- AI sentences dropped by the number check
    FactsJson            NVARCHAR(MAX)  NULL,                 -- facts the report was built from
    ReportTextJson       NVARCHAR(MAX)  NULL,                 -- the wording used (AI or built-in)
    FileSizeBytes        BIGINT         NOT NULL,
    FileSha256           BINARY(32)     NOT NULL,
    ReportContent        VARBINARY(MAX) NOT NULL,             -- the .docx or .xlsx, byte for byte
    GeneratedAtUtc       DATETIME2(0)   NOT NULL CONSTRAINT DF_Report_Generated DEFAULT SYSUTCDATETIME(),
    GeneratedBy          NVARCHAR(128)  NOT NULL CONSTRAINT DF_Report_By DEFAULT SUSER_SNAME(),
    CONSTRAINT CK_Report_Scope  CHECK (Scope IN ('all', 'page', 'file')),
    CONSTRAINT CK_Report_Source CHECK (AISource IN ('openai', 'built-in')),
    CONSTRAINT CK_Report_Facts  CHECK (FactsJson IS NULL OR ISJSON(FactsJson) = 1),
    CONSTRAINT CK_Report_Text   CHECK (ReportTextJson IS NULL OR ISJSON(ReportTextJson) = 1)
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_Report_Run')
    CREATE INDEX IX_Report_Run ON ta.Report (AnalysisRunId, GeneratedAtUtc DESC);
GO

/* ============================================================================
   STEP 16/29  Table ta.SummaryReport + 2 indexes
   Analytics TS & WL Summary reports (tab: Analytics TS & WL Summary)
   ============================================================================ */
PRINT 'STEP 16/29  Table ta.SummaryReport + 2 indexes';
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

/* ============================================================================
   STEP 17/29  Table ta.CostResult + index
   cost and savings of each saved run: one row per run and per month (for reporting)
   ============================================================================ */
PRINT 'STEP 17/29  Table ta.CostResult + index';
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

/* ============================================================================
   STEP 18/29  Procedure ta.usp_LoadRawReadings
   ETL: stg.RawReading -> ta.RawReading
   ============================================================================ */
PRINT 'STEP 18/29  Procedure ta.usp_LoadRawReadings';
GO

-- ETL step 2: stg.RawReading (text) -> ta.RawReading (typed)
CREATE OR ALTER PROCEDURE ta.usp_LoadRawReadings
    @SourceFileId INT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    DECLARE @SensorId INT = (SELECT SensorId FROM ta.SourceFile WHERE SourceFileId = @SourceFileId);
    IF @SensorId IS NULL
        THROW 50001, 'Unknown SourceFileId.', 1;

    BEGIN TRANSACTION;

    DELETE FROM ta.RawReading WHERE SourceFileId = @SourceFileId;   -- re-runnable

    ;WITH typed AS (
        SELECT
            s.SourceRowNumber,
            -- Date: '08/01/2025' (MM/DD/YYYY) or '2025-08-01 00:00:00'
            COALESCE(TRY_CONVERT(date, s.DateText, 101),
                     TRY_CONVERT(date, LEFT(s.DateText, 10), 23))      AS LocalDate,
            TRY_CONVERT(time(0), s.TimeText)                          AS LocalTime,
            NULLIF(LTRIM(RTRIM(s.TimezoneText)), N'')                 AS Timezone,
            TRY_CONVERT(bigint, s.EpochText)                          AS EpochSeconds,
            NULLIF(LTRIM(RTRIM(s.DayNightText)), N'')                 AS DayNight,
            TRY_CONVERT(decimal(12,4), s.ValueText)                   AS Value,
            TRY_CONVERT(decimal(12,4), NULLIF(s.OutsideTempText, N'')) AS OutsideTemperature
        FROM stg.RawReading AS s
        WHERE s.SourceFileId = @SourceFileId
    )
    INSERT INTO ta.RawReading
        (SourceFileId, SensorId, SourceRowNumber, EpochSeconds, TimestampUtc,
         LocalDate, LocalTime, LocalTimestamp, Timezone, DayNight, Value, OutsideTemperature)
    SELECT
        @SourceFileId, @SensorId, t.SourceRowNumber, t.EpochSeconds,
        -- epoch seconds -> UTC (split into days + seconds: safe after 2038)
        CASE WHEN t.EpochSeconds IS NOT NULL THEN
            DATEADD(SECOND, CAST(t.EpochSeconds % 86400 AS int),
                    DATEADD(DAY, CAST(t.EpochSeconds / 86400 AS int), CAST('1970-01-01' AS datetime2(0))))
        END,
        t.LocalDate, t.LocalTime,
        DATEADD(SECOND, DATEDIFF(SECOND, CAST('00:00:00' AS time(0)), t.LocalTime), CAST(t.LocalDate AS datetime2(0))),
        t.Timezone, t.DayNight, t.Value, t.OutsideTemperature
    FROM typed AS t
    WHERE t.LocalDate IS NOT NULL AND t.LocalTime IS NOT NULL AND t.Value IS NOT NULL;

    DECLARE @loaded INT = @@ROWCOUNT;
    DECLARE @staged INT = (SELECT COUNT(*) FROM stg.RawReading WHERE SourceFileId = @SourceFileId);

    UPDATE f SET
        ReadingCount    = @loaded,
        FirstReadingUtc = x.FirstUtc,
        LastReadingUtc  = x.LastUtc,
        LoadStatus      = 'Loaded',
        LoadMessage     = CONCAT(@loaded, N' of ', @staged, N' rows loaded',
                                 CASE WHEN @loaded < @staged THEN CONCAT(N'; ', @staged - @loaded, N' rejected (bad date/time/value)') END)
    FROM ta.SourceFile AS f
    CROSS APPLY (SELECT MIN(TimestampUtc) AS FirstUtc, MAX(TimestampUtc) AS LastUtc
                 FROM ta.RawReading WHERE SourceFileId = @SourceFileId) AS x
    WHERE f.SourceFileId = @SourceFileId;

    DELETE FROM stg.RawReading WHERE SourceFileId = @SourceFileId;   -- staging is temporary

    COMMIT TRANSACTION;

    SELECT @SourceFileId AS SourceFileId, @staged AS StagedRows, @loaded AS LoadedRows,
           @staged - @loaded AS RejectedRows;
END;
GO

/* ============================================================================
   STEP 19/29  Procedure ta.usp_LoadAnalysisResults
   ELT: stg.AnalysisResult -> ta.AnalysisResult
   ============================================================================ */
PRINT 'STEP 19/29  Procedure ta.usp_LoadAnalysisResults';
GO

-- ELT step 2: stg.AnalysisResult (CSV as text) -> ta.AnalysisResult (typed)
CREATE OR ALTER PROCEDURE ta.usp_LoadAnalysisResults
    @ResultFileId INT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    DECLARE @RunId INT = (SELECT AnalysisRunId FROM ta.ResultFile WHERE ResultFileId = @ResultFileId);
    IF @RunId IS NULL
        THROW 50002, 'Unknown ResultFileId.', 1;

    BEGIN TRANSACTION;

    DELETE FROM ta.AnalysisResult WHERE AnalysisRunId = @RunId;     -- re-runnable

    INSERT INTO ta.AnalysisResult
        (AnalysisRunId, RowNumber, ReadingTime, Value, DayNight,
         MovingAverage, RollingStdDev, UpperLimit, LowerLimit, ZScore,
         DeltaX, DeltaUpper, DeltaUpper_pct, DeltaLower, DeltaLower_pct,
         ExtremeFlag, ExtremeDirection, [State], PersistenceCount,
         EventStartTime, EventEndTime, MeanZ_event, ConfirmedShiftFlag, MaterialExtremeFlag,
         ROC, ROC_MeanBaseline, ROC_StdDev, ROC_ZScore,
         AbnormalChangeFlag, FrequencyCount, MaterialChangeFlag, MaterialityScore, TimeGap_min, OutsideTemperature)
    SELECT
        @RunId,
        s.SourceRowNumber,
        TRY_CONVERT(datetime2(0), LEFT(s.[Timestamp], 19), 120),
        TRY_CONVERT(decimal(12,4), s.[Value]),
        NULLIF(s.[Day/Night], N''),
        TRY_CONVERT(float, s.MovingAverage),
        TRY_CONVERT(float, s.RollingStdDev),
        TRY_CONVERT(float, s.UpperLimit),
        TRY_CONVERT(float, s.LowerLimit),
        TRY_CONVERT(float, s.ZScore),
        TRY_CONVERT(float, s.DeltaX),
        TRY_CONVERT(float, s.DeltaUpper),
        TRY_CONVERT(float, s.DeltaUpper_pct),
        TRY_CONVERT(float, s.DeltaLower),
        TRY_CONVERT(float, s.DeltaLower_pct),
        CASE WHEN s.ExtremeFlag         IN (N'True', N'true', N'1') THEN 1 ELSE 0 END,
        NULLIF(LOWER(s.ExtremeDirection), N''),
        COALESCE(NULLIF(s.[State], N''), N'Normal'),
        TRY_CONVERT(int, TRY_CONVERT(float, s.PersistenceCount)),
        TRY_CONVERT(datetime2(0), LEFT(NULLIF(s.EventStartTime, N''), 19), 120),
        TRY_CONVERT(datetime2(0), LEFT(NULLIF(s.EventEndTime, N''), 19), 120),
        TRY_CONVERT(float, s.MeanZ_event),
        CASE WHEN s.ConfirmedShiftFlag  IN (N'True', N'true', N'1') THEN 1 ELSE 0 END,
        CASE WHEN s.MaterialExtremeFlag IN (N'True', N'true', N'1') THEN 1 ELSE 0 END,
        TRY_CONVERT(float, s.ROC),
        TRY_CONVERT(float, s.ROC_MeanBaseline),
        TRY_CONVERT(float, s.ROC_StdDev),
        TRY_CONVERT(float, s.ROC_ZScore),
        CASE WHEN s.AbnormalChangeFlag  IN (N'True', N'true', N'1') THEN 1 ELSE 0 END,
        TRY_CONVERT(int, TRY_CONVERT(float, s.FrequencyCount)),
        CASE WHEN s.MaterialChangeFlag  IN (N'True', N'true', N'1') THEN 1 ELSE 0 END,
        TRY_CONVERT(float, s.MaterialityScore),
        TRY_CONVERT(float, s.TimeGap_min),
        TRY_CONVERT(float, NULLIF(s.OutsideTemperature, N''))
    FROM stg.AnalysisResult AS s
    WHERE s.ResultFileId = @ResultFileId
      AND TRY_CONVERT(datetime2(0), LEFT(s.[Timestamp], 19), 120) IS NOT NULL
      AND TRY_CONVERT(decimal(12,4), s.[Value]) IS NOT NULL;

    DECLARE @loaded INT = @@ROWCOUNT;
    DECLARE @staged INT = (SELECT COUNT(*) FROM stg.AnalysisResult WHERE ResultFileId = @ResultFileId);

    UPDATE ta.ResultFile
       SET ResultRows = @loaded, LoadStatus = 'Loaded',
           LoadMessage = CONCAT(@loaded, N' of ', @staged, N' rows loaded',
                                CASE WHEN @loaded < @staged THEN CONCAT(N'; ', @staged - @loaded, N' rejected') END)
     WHERE ResultFileId = @ResultFileId;

    UPDATE ta.AnalysisRun
       SET ResultRowCount = @loaded, Status = 'ResultsLoaded'
     WHERE AnalysisRunId = @RunId;

    DELETE FROM stg.AnalysisResult WHERE ResultFileId = @ResultFileId;

    COMMIT TRANSACTION;

    SELECT @RunId AS AnalysisRunId, @ResultFileId AS ResultFileId,
           @staged AS StagedRows, @loaded AS LoadedRows, @staged - @loaded AS RejectedRows;
END;
GO

/* ============================================================================
   STEP 20/29  View ta.vw_RawReading_SourceLayout
   raw readings in the original file layout
   ============================================================================ */
PRINT 'STEP 20/29  View ta.vw_RawReading_SourceLayout';
GO

-- Raw readings in the same layout as the original file (export to recreate it)
CREATE OR ALTER VIEW ta.vw_RawReading_SourceLayout
AS
SELECT
    r.SourceFileId,
    r.SourceRowNumber,
    CONVERT(char(10), r.LocalDate, 101)        AS [Date],              -- MM/DD/YYYY
    CONVERT(char(8),  r.LocalTime, 108)        AS [Time],              -- hh:mm:ss
    r.Timezone                                 AS [Timezone],
    r.EpochSeconds                             AS [Timestamp (UTC)],   -- seconds
    r.DayNight                                 AS [Day/Night],
    r.Value                                    AS [Value],             -- header: Sensor.ChannelName, units row: Sensor.UnitName
    r.OutsideTemperature                       AS [Outside Temperature],
    s.ChannelName                              AS ValueColumnName,
    s.UnitName                                 AS ValueUnits
FROM ta.RawReading AS r
JOIN ta.Sensor     AS s ON s.SensorId = r.SensorId;
GO

/* ============================================================================
   STEP 21/29  View ta.vw_Reading
   one reading per sensor and time (newest upload wins)
   ============================================================================ */
PRINT 'STEP 21/29  View ta.vw_Reading';
GO

-- One reading per sensor and time across all uploads (newest upload wins)
CREATE OR ALTER VIEW ta.vw_Reading
AS
SELECT SensorId, TimestampUtc, LocalTimestamp, DayNight, Value, SourceFileId
FROM (
    SELECT r.*, ROW_NUMBER() OVER (PARTITION BY r.SensorId, COALESCE(r.TimestampUtc, r.LocalTimestamp)
                                   ORDER BY r.SourceFileId DESC) AS rn
    FROM ta.RawReading AS r
) AS x
WHERE rn = 1;
GO

/* ============================================================================
   STEP 22/29  View ta.vw_AnalysisResult_CsvLayout
   results in the app's CSV column order
   ============================================================================ */
PRINT 'STEP 22/29  View ta.vw_AnalysisResult_CsvLayout';
GO

-- Results in the same column order as the app's results CSV
CREATE OR ALTER VIEW ta.vw_AnalysisResult_CsvLayout
AS
SELECT
    a.AnalysisRunId,
    a.RowNumber,
    CONVERT(varchar(19), a.ReadingTime, 120)                       AS [Timestamp],
    a.Value                                                        AS [Value],
    CASE a.AbnormalChangeFlag  WHEN 1 THEN 'true' ELSE 'false' END AS AbnormalChangeFlag,
    CASE a.ConfirmedShiftFlag  WHEN 1 THEN 'true' ELSE 'false' END AS ConfirmedShiftFlag,
    a.DeltaLower, a.DeltaLower_pct, a.DeltaUpper, a.DeltaUpper_pct, a.DeltaX,
    CONVERT(varchar(19), a.EventEndTime, 120)                      AS EventEndTime,
    CONVERT(varchar(19), a.EventStartTime, 120)                    AS EventStartTime,
    a.ExtremeDirection,
    CASE a.ExtremeFlag         WHEN 1 THEN 'true' ELSE 'false' END AS ExtremeFlag,
    a.FrequencyCount, a.LowerLimit,
    CASE a.MaterialChangeFlag  WHEN 1 THEN 'true' ELSE 'false' END AS MaterialChangeFlag,
    CASE a.MaterialExtremeFlag WHEN 1 THEN 'true' ELSE 'false' END AS MaterialExtremeFlag,
    a.MaterialityScore, a.MeanZ_event, a.MovingAverage, a.PersistenceCount,
    a.ROC, a.ROC_MeanBaseline, a.ROC_StdDev, a.ROC_ZScore, a.RollingStdDev,
    a.[State], a.UpperLimit, a.ZScore,
    a.TimeGap_min,
    a.DayNight                                                     AS [Day/Night],
    a.OutsideTemperature
FROM ta.AnalysisResult AS a;
GO

/* ============================================================================
   STEP 23/29  View ta.vw_RunHistory
   one line per analysis run (TS History / WL History)
   ============================================================================ */
PRINT 'STEP 23/29  View ta.vw_RunHistory';
GO

-- History overview: one line per analysis run
CREATE OR ALTER VIEW ta.vw_RunHistory
AS
SELECT
    ar.AnalysisRunId,
    ar.RunAtUtc,
    ar.RunBy,
    si.SiteName,
    se.ChannelName,
    se.SensorExternalId            AS SensorID,
    se.SensorCategory, se.SensorLocation, se.NetworkId, se.Customer, se.Address,
    ar.OutsideColumn,
    sf.SourceType,
    sf.FileName                    AS SourceFileName,
    sf.ReadingCount                AS SourceReadings,
    ar.DateFrom, ar.DateTo,
    ar.BaselineMethod, ar.WindowSize, ar.K_E,
    ar.MaxGapMinutes, ar.SkippedReadings,
    ar.ResultRowCount,
    ar.AppBuild, ar.AppVersion,
    ar.Status,
    (SELECT COUNT(*) FROM ta.ResultFile rf WHERE rf.AnalysisRunId = ar.AnalysisRunId) AS ResultFiles,
    (SELECT COUNT(*) FROM ta.Report rp WHERE rp.AnalysisRunId = ar.AnalysisRunId)     AS Reports,
    (SELECT TOP (1) rp.FileName FROM ta.Report rp
      WHERE rp.AnalysisRunId = ar.AnalysisRunId ORDER BY rp.GeneratedAtUtc DESC)     AS LatestReport,
    (SELECT COUNT(*) FROM ta.AnalysisResult x
      WHERE x.AnalysisRunId = ar.AnalysisRunId AND x.ExtremeFlag = 1)                 AS ExtremeReadings
FROM ta.AnalysisRun AS ar
JOIN ta.SourceFile  AS sf ON sf.SourceFileId = ar.SourceFileId
JOIN ta.Sensor      AS se ON se.SensorId = ar.SensorId
JOIN ta.Site        AS si ON si.SiteId = se.SiteId;
GO

/* ============================================================================
   STEP 24/29  View ta.vw_SummaryReport
   the saved summary reports list (no file contents)
   ============================================================================ */
PRINT 'STEP 24/29  View ta.vw_SummaryReport';
GO

CREATE OR ALTER VIEW ta.vw_SummaryReport AS
SELECT SummaryReportId, GeneratedAtUtc, GeneratedLocal, GeneratedBy, Customer, SiteName, NetworkId, Description,
       SummaryText, TestedText, OverallRating, PeriodStart, PeriodEnd, TsSources, WlSources, Readings, Sensors,
       SavingsPerYear, WordFileName, ExcelFileName,
       DATALENGTH(WordContent) AS WordBytes, DATALENGTH(ExcelContent) AS ExcelBytes, AppBuild, AppVersion
FROM ta.SummaryReport;
GO

/* ============================================================================
   STEP 25/29  View ta.vw_CostResult
   cost rows with customer, site, sensor and run
   ============================================================================ */
PRINT 'STEP 25/29  View ta.vw_CostResult';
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

/* ============================================================================
   STEP 26/29  View ta.vw_CostBySiteMonth
   cost and savings per customer, site, kind and month (newest run per sensor)
   ============================================================================ */
PRINT 'STEP 26/29  View ta.vw_CostBySiteMonth';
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

/* ============================================================================
   STEP 27/29  Starter data
   site Jensen Beach + sensor AHU 1 (channel 0)
   ============================================================================ */
PRINT 'STEP 27/29  Starter data';
GO

IF NOT EXISTS (SELECT 1 FROM ta.Site WHERE SiteName = N'Jensen Beach')
    INSERT INTO ta.Site (SiteName, Timezone) VALUES (N'Jensen Beach', 'America/New_York');

IF NOT EXISTS (SELECT 1 FROM ta.Sensor se JOIN ta.Site si ON si.SiteId = se.SiteId
               WHERE si.SiteName = N'Jensen Beach' AND se.ChannelName = N'AHU 1 (channel 0)')
    INSERT INTO ta.Sensor (SiteId, EquipmentName, ChannelName, Measurement, UnitName, UnitSymbol)
    SELECT SiteId, N'AHU 1', N'AHU 1 (channel 0)', N'Temperature', N'Fahrenheit', N'°F'
    FROM ta.Site WHERE SiteName = N'Jensen Beach';
GO

/* ============================================================================
   STEP 28/29  App access on the SERVER (optional - changes security)
   login + database user + read/write/execute for the account the app runs as. Only on the server (the app runs there as NT AUTHORITY\SYSTEM); on the PC the app runs as you and this step is not needed. Set @AppAccount = N'' to skip it.
   ============================================================================ */
PRINT 'STEP 28/29  App access on the SERVER (optional - changes security)';
GO

DECLARE @AppAccount sysname = N'NT AUTHORITY\SYSTEM';     -- N'' = skip this step
IF @AppAccount <> N''
BEGIN
    IF SUSER_ID(@AppAccount) IS NULL
        EXEC (N'CREATE LOGIN ' + QUOTENAME(@AppAccount) + N' FROM WINDOWS');
    IF USER_ID(@AppAccount) IS NULL
        EXEC (N'CREATE USER ' + QUOTENAME(@AppAccount) + N' FOR LOGIN ' + QUOTENAME(@AppAccount));
    EXEC (N'ALTER ROLE db_datareader ADD MEMBER ' + QUOTENAME(@AppAccount));
    EXEC (N'ALTER ROLE db_datawriter ADD MEMBER ' + QUOTENAME(@AppAccount));
    EXEC (N'GRANT EXECUTE ON SCHEMA::ta TO ' + QUOTENAME(@AppAccount));
    PRINT '   access granted to ' + @AppAccount;
END
ELSE PRINT '   skipped (no app account)';
GO

/* ============================================================================
   STEP 29/29  Verify the full image
   every table / view / procedure present, counts, version columns
   ============================================================================ */
PRINT 'STEP 29/29  Verify the full image';
GO

USE PBI_Projects;
GO

-- every object of the full image: expect 23 rows with Present = 'yes'
SELECT x.ObjectName, x.ObjectType,
       CASE WHEN OBJECT_ID(x.ObjectName, x.ObjectType) IS NULL THEN 'MISSING' ELSE 'yes' END AS Present
FROM (VALUES
    ('ta.Site', 'U'),
    ('ta.Sensor', 'U'),
    ('ta.SourceFile', 'U'),
    ('stg.RawReading', 'U'),
    ('ta.RawReading', 'U'),
    ('ta.ReferenceDocument', 'U'),
    ('ta.AnalysisRun', 'U'),
    ('ta.ResultFile', 'U'),
    ('stg.AnalysisResult', 'U'),
    ('ta.AnalysisResult', 'U'),
    ('ta.TimeGap', 'U'),
    ('ta.Report', 'U'),
    ('ta.SummaryReport', 'U'),
    ('ta.CostResult', 'U'),
    ('ta.vw_RawReading_SourceLayout', 'V'),
    ('ta.vw_Reading', 'V'),
    ('ta.vw_AnalysisResult_CsvLayout', 'V'),
    ('ta.vw_RunHistory', 'V'),
    ('ta.vw_SummaryReport', 'V'),
    ('ta.vw_CostResult', 'V'),
    ('ta.vw_CostBySiteMonth', 'V'),
    ('ta.usp_LoadRawReadings', 'P'),
    ('ta.usp_LoadAnalysisResults', 'P')
) AS x(ObjectName, ObjectType)
ORDER BY CASE WHEN OBJECT_ID(x.ObjectName, x.ObjectType) IS NULL THEN 0 ELSE 1 END, x.ObjectType, x.ObjectName;

-- counts: stg 2 tables; ta 12 tables, 7 views, 2 procedures
SELECT s.name AS [schema], o.type_desc, COUNT(*) AS objects
FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id
WHERE s.name IN ('ta', 'stg') AND o.type IN ('U', 'V', 'P')
GROUP BY s.name, o.type_desc ORDER BY 1, 2;

-- version columns (no NULL = version 1.3 image)
SELECT COL_LENGTH('ta.SourceFile', 'SourceType')            AS v1_1_SourceType,
       COL_LENGTH('ta.AnalysisRun', 'MaxGapMinutes')        AS v1_1_MaxGapMinutes,
       COL_LENGTH('ta.Sensor', 'NetworkId')                 AS v1_2_NetworkId,
       COL_LENGTH('ta.AnalysisResult', 'OutsideTemperature') AS v1_2_OutsideTemperature,
       OBJECT_ID('ta.SummaryReport')                        AS v1_3_SummaryReport,
       OBJECT_ID('ta.CostResult')                           AS v1_4_CostResult;

-- the database itself
SELECT name, compatibility_level, state_desc, recovery_model_desc,
       CAST(SERVERPROPERTY('ProductVersion') AS varchar(20)) AS server_version
FROM sys.databases WHERE name = N'PBI_Projects';
PRINT '   check the result grids: no MISSING rows';
GO

PRINT 'Full database image built: 29 steps done.';
GO
