# extreme_values_TS_WL – database objects (PBI_Projects, version 1.9)

Every object of the history database, as built by `database\reports\00_full_database_build.sql` plus the upgrades `06_security_users_v1_5.sql` (users and roles) `07_client_pages_v1_6.sql` (client pages) `08_client_customers_v1_7.sql` (client customers) `09_activity_log_v1_8.sql` (activity log) and `10_must_change_password_v1_9.sql` (temporary passwords). Generated from those scripts on 2026-12-20, so names, columns and types match them exactly.

Charts in this folder:

- `Functional_ERM_model.jpg` – functional ERM model: business entities, meaning, which app function creates them, relationships with verbs and cardinality.
- `ERM_model.jpg` – technical entity-relationship model: all 18 tables with every column, primary and foreign keys.
- `Database_architecture.jpg` – architecture: sources, app, staging, load procedures, tables, views and consumers.

![Database architecture](Database_architecture.jpg)

## 1. Summary

| Object type | Count | Objects |
|---|---|---|
| Database | 1 | PBI_Projects (compatibility level 130+, for the JSON functions) |
| Schemas | 2 | `ta` (typed history), `stg` (staging, text as loaded) |
| Tables | 18 | ta: ta.Site, ta.Sensor, ta.SourceFile, ta.RawReading, ta.ReferenceDocument, ta.AnalysisRun, ta.ResultFile, ta.AnalysisResult, ta.TimeGap, ta.Report, ta.SummaryReport, ta.CostResult, ta.AppUser, ta.AppUserAudit, ta.AppUserCustomer, ta.ActivityLog; stg: stg.RawReading, stg.AnalysisResult |
| Views | 10 | ta.vw_RawReading_SourceLayout, ta.vw_Reading, ta.vw_AnalysisResult_CsvLayout, ta.vw_RunHistory, ta.vw_SummaryReport, ta.vw_CostResult, ta.vw_CostBySiteMonth, ta.vw_AppUser, ta.vw_AppUserCustomer, ta.vw_ActivityLog |
| Stored procedures | 2 | ta.usp_LoadRawReadings, ta.usp_LoadAnalysisResults |
| Indexes (besides primary keys / unique constraints) | 11 | UX_Sensor_Channel_External, IX_RawReading_Sensor_Utc, IX_AnalysisResult_Run_Time, IX_AnalysisResult_NotNormal, IX_Report_Run, IX_SummaryReport_Generated, IX_SummaryReport_Find, IX_CostResult_Month, IX_AppUserAudit_User, IX_ActivityLog_At, IX_ActivityLog_User |
| Constraints | 97 | 18 primary key, 28 default, 7 unique, 15 foreign key, 29 check |
| Columns | 318 | in the 18 tables |
| App users, roles, client pages, customers, activity log (v1.5 - v1.9) | 4 tables | ta.AppUser (user name, role admin \| client, password hash, AllowedTabs = client pages TS / WL / both), ta.AppUserAudit (sign-ins and changes), ta.AppUserCustomer (the customers whose runs and summaries each client sees); managed on the Security tab; ta.ActivityLog (who did what, when, on which site / file / run / report; Activity log tab) |
| Security (server only, optional) | – | Windows login + database user for the app account (NT AUTHORITY\SYSTEM): db_datareader, db_datawriter, EXECUTE on schema ta (build step 28) |

## 2. Functional ERM model

The business view of the same database: what each entity means, which app function creates it and how the entities relate, with verbs and cardinality (1 = exactly one, 0..1 = optional, 0..* = none or many). Staging tables are technical and are not shown. The technical model with every column is in section 10.

![Functional ERM model](Functional_ERM_model.jpg)

| Entity | Table | Meaning | Created by |
|---|---|---|---|
| Site | ta.Site | a building or location being monitored | File converter, Save to history |
| Sensor | ta.Sensor | one measuring point at a site (TS channel or WL leak sensor) | Save to history (found or added) |
| Source file | ta.SourceFile | the original data file or Live download, kept byte for byte | Upload / Load data, then Save to history |
| Reading | ta.RawReading | one measured value at a point in time | ta.usp_LoadRawReadings |
| Analysis run | ta.AnalysisRun | one run of the TS or WL analysis with all its settings | Run analysis, then Save to history |
| Results file | ta.ResultFile | the results CSV of the run | Save to history |
| Result | ta.AnalysisResult | the analysis verdict for one reading | ta.usp_LoadAnalysisResults |
| Time gap | ta.TimeGap | a reading removed because of a long gap | Save to history |
| Reference document | ta.ReferenceDocument | Titanium_analytics.docx version used by the AI | AI report, Save to history |
| Report | ta.Report | a Word / Excel report of one run | Generate report, Save to history |
| Summary report | ta.SummaryReport | Analytics Summary report for management | Summary tab: Save to the history |
| Cost result | ta.CostResult | cost and savings of a run, in total and per month | last step of Save to history |
| App user | ta.AppUser | a person who signs in: admin (every page) or client (only the pages an admin chose: TS, WL or both) | Security tab (admins) |
| User audit | ta.AppUserAudit | sign-ins, failed sign-ins, adds, changes and password resets, and who did them | sign-in page, Security tab |
| Activity | ta.ActivityLog | one action in the app: who did what, when, on which site, file, run or report | every action (sign-in, upload, analysis, report, download, email, history, Security) |
| Client customer | ta.AppUserCustomer | a customer whose saved runs and summaries a client user may see (matched to the sensor's Customer) | Security tab (admins) |

| Relationship | Cardinality |
|---|---|
| A site has sensors | 1 : 0..* |
| A sensor supplies source files | 1 : 0..* |
| A source file contains readings; a sensor measures readings | 1 : 0..* |
| A source file is analyzed in analysis runs; a sensor is the subject of runs | 1 : 0..* |
| An analysis run produces results files, classifies readings as results, removes time gaps | 1 : 0..* |
| An analysis run is reported in reports and is priced as cost results | 1 : 0..* |
| A results file is used by reports; a reference document guides the AI text of reports | 0..1 : 0..* |
| Analysis runs are summarized in summary reports (run ids in SourcesJson, no constraint) | 0..* : 0..* |
| An app user is recorded in user audit rows | 1 : 0..* |
| An app user does activities (UserName); an activity can be about an analysis run (AnalysisRunId); no constraints | 0..1 : 0..* |
| An app user may see the data of client customers; a client customer matches sensors by Customer (no constraint) | 1 : 0..* |
| An app user runs and saves analysis runs and generates reports and summary reports (RunBy / GeneratedBy = user name, no constraint) | 0..1 : 0..* |

## 3. Tables

| # | Table | Area | Columns | Primary key | Purpose |
|---|---|---|---|---|---|
| 1 | [ta.Site](#tasite) | Master data | 5 | SiteId | sites (one row per site name) |
| 2 | [ta.Sensor](#tasensor) | Master data | 15 | SensorId | sensors (channel, units, SensorID, category, location, Network Id, customer, address) |
| 3 | [ta.SourceFile](#tasourcefile) | Source files and readings | 18 | SourceFileId | the original uploaded / Live file, byte for byte |
| 4 | [stg.RawReading](#stgrawreading) | Source files and readings (staging) | 10 | SourceFileId, SourceRowNumber | file rows as text (staging) |
| 5 | [ta.RawReading](#tarawreading) | Source files and readings | 13 | SourceFileId, SourceRowNumber | typed readings (UTC + local time, Day/Night, value, outside temperature) |
| 6 | [ta.ReferenceDocument](#tareferencedocument) | Reports | 6 | ReferenceDocumentId | versions of Titanium_analytics.docx |
| 7 | [ta.AnalysisRun](#taanalysisrun) | Analysis runs and results | 41 | AnalysisRunId | who / when / which file / all parameters / app build |
| 8 | [ta.ResultFile](#taresultfile) | Analysis runs and results | 11 | ResultFileId | the results CSV, byte for byte |
| 9 | [stg.AnalysisResult](#stganalysisresult) | Analysis runs and results (staging) | 35 | ResultFileId, SourceRowNumber | results CSV rows as text (staging) |
| 10 | [ta.AnalysisResult](#taanalysisresult) | Analysis runs and results | 34 | AnalysisRunId, RowNumber | typed results, one row per reading |
| 11 | [ta.TimeGap](#tatimegap) | Analysis runs and results | 14 | AnalysisRunId, GapNumber | readings removed by Max time gap |
| 12 | [ta.Report](#tareport) | Reports | 21 | ReportId | each Word / Excel report of a run + its facts |
| 13 | [ta.SummaryReport](#tasummaryreport) | Reports | 27 | SummaryReportId | Analytics Summary reports (tab: Analytics Summary) |
| 14 | [ta.CostResult](#tacostresult) | Cost and savings | 24 | CostResultId | cost and savings of each saved run: one row per run and per month (for reporting) |
| 15 | [ta.AppUser](#taappuser) | Users and access | 14 | AppUserId | people who sign in: role admin \| client, password hash, client pages (AllowedTabs) |
| 16 | [ta.AppUserAudit](#taappuseraudit) | Users and access | 7 | AppUserAuditId | sign-ins and user changes (who, what, when) |
| 17 | [ta.AppUserCustomer](#taappusercustomer) | Users and access | 4 | AppUserId, Customer | the customers each client user may see (runs and summaries) |
| 18 | [ta.ActivityLog](#taactivitylog) | Users and access | 19 | ActivityLogId | who did what and when (activity log, Activity log tab) |

## 4. Relationships

| Parent (one) | Child (many) | Child column | Constraint | Optional |
|---|---|---|---|---|
| ta.Site | ta.Sensor | SiteId | FK_Sensor_Site | no |
| ta.Sensor | ta.SourceFile | SensorId | FK_SourceFile_Sensor | no |
| ta.SourceFile | ta.RawReading | SourceFileId | FK_RawReading_File | no |
| ta.Sensor | ta.RawReading | SensorId | FK_RawReading_Sensor | no |
| ta.SourceFile | ta.AnalysisRun | SourceFileId | FK_Run_SourceFile | no |
| ta.Sensor | ta.AnalysisRun | SensorId | FK_Run_Sensor | no |
| ta.AnalysisRun | ta.ResultFile | AnalysisRunId | FK_ResultFile_Run | no |
| ta.AnalysisRun | ta.AnalysisResult | AnalysisRunId | FK_Result_Run | no |
| ta.AnalysisRun | ta.TimeGap | AnalysisRunId | FK_TimeGap_Run | no |
| ta.AnalysisRun | ta.Report | AnalysisRunId | FK_Report_Run | no |
| ta.ResultFile | ta.Report | ResultFileId | FK_Report_ResultFile | yes (NULL allowed) |
| ta.ReferenceDocument | ta.Report | ReferenceDocumentId | FK_Report_RefDoc | yes (NULL allowed) |
| ta.AnalysisRun | ta.CostResult | AnalysisRunId | FK_CostResult_Run | no |
| ta.SourceFile | stg.RawReading | SourceFileId | – (logical, staging) | no |
| ta.ResultFile | stg.AnalysisResult | ResultFileId | – (logical, staging) | no |
| ta.AnalysisRun | ta.SummaryReport | run ids inside SourcesJson | – (logical) | yes |
| ta.AppUser | ta.AppUserAudit | AppUserId | FK_AppUserAudit_User | yes (NULL allowed) |
| ta.AppUser | ta.AppUserCustomer | AppUserId | FK_AppUserCustomer_User | no |
| ta.AppUserCustomer | ta.Sensor | Customer (name) | – (logical) | yes |
| ta.AnalysisRun | ta.ActivityLog | AnalysisRunId | – (logical) | yes |
| ta.AppUser | ta.AnalysisRun, ta.Report, ta.SummaryReport | RunBy / GeneratedBy (user name) | – (logical) | yes |

## 5. Table details

### ta.Site

sites (one row per site name). Area: Master data. 5 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | SiteId | int | no | PK identity |  |  |
| 2 | SiteName | nvarchar(100) | no |  |  | 'Jensen Beach' |
| 3 | Timezone | varchar(64) | no |  |  | 'America/New_York' |
| 4 | Notes | nvarchar(500) | yes |  |  |  |
| 5 | CreatedAtUtc | datetime2(0) | no |  | SYSUTCDATETIME() |  |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_Site | Primary key | (SiteId) |
| DF_Site_Created | Default | CreatedAtUtc = SYSUTCDATETIME() |
| UQ_Site_Name | Unique | (SiteName) |

### ta.Sensor

sensors (channel, units, SensorID, category, location, Network Id, customer, address). Area: Master data. 15 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | SensorId | int | no | PK identity |  |  |
| 2 | SiteId | int | no | FK &rarr; ta.Site |  |  |
| 3 | EquipmentName | nvarchar(100) | no |  |  | 'AHU 1' |
| 4 | ChannelName | nvarchar(150) | no |  |  | 'AHU 1 (channel 0)'  (column header in the file) |
| 5 | Measurement | nvarchar(50) | no |  |  | 'Temperature' |
| 6 | UnitName | nvarchar(30) | yes |  |  | 'Fahrenheit'         (units row in the file) |
| 7 | UnitSymbol | nvarchar(10) | yes |  |  | N'°F' |
| 8 | SensorExternalId | nvarchar(64) | yes |  |  | the file's SensorID, e.g. '0D67DB89-EC85-...' |
| 9 | SensorCategory | nvarchar(100) | yes |  |  | 'AHU1 temperature' |
| 10 | SensorLocation | nvarchar(300) | yes |  |  | '1st Floor Lobby One Conference Room ...' |
| 11 | NetworkId | nvarchar(64) | yes |  |  | the file's Network Id |
| 12 | Customer | nvarchar(150) | yes |  |  | 'La-Z-Boy' |
| 13 | Address | nvarchar(300) | yes |  |  |  |
| 14 | IsActive | bit | no |  | 1 |  |
| 15 | CreatedAtUtc | datetime2(0) | no |  | SYSUTCDATETIME() |  |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_Sensor | Primary key | (SensorId) |
| FK_Sensor_Site | Foreign key | SiteId &rarr; ta.Site (SiteId) |
| DF_Sensor_Active | Default | IsActive = 1 |
| DF_Sensor_Created | Default | CreatedAtUtc = SYSUTCDATETIME() |

Indexes:

| Name | Unique | Key columns | Included columns | Filter |
|---|---|---|---|---|
| UX_Sensor_Channel_External | yes | SiteId, ChannelName, SensorExternalId |  |  |

### ta.SourceFile

the original uploaded / Live file, byte for byte. Area: Source files and readings. 18 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | SourceFileId | int | no | PK identity |  |  |
| 2 | SensorId | int | no | FK &rarr; ta.Sensor |  |  |
| 3 | FileName | nvarchar(260) | no |  |  | 'Jensen_Beach_AHU1_temperature.xlsx' |
| 4 | FileExtension | varchar(10) | no |  |  | '.xlsx' '.xlsm' '.csv' |
| 5 | SheetName | nvarchar(128) | yes |  |  | 'Sheet1' |
| 6 | FileSizeBytes | bigint | no |  |  |  |
| 7 | FileSha256 | binary(32) | no |  |  | same file is stored once per sensor |
| 8 | FileContent | varbinary(max) | no |  |  | the original file, byte for byte |
| 9 | SourceType | varchar(10) | no |  | 'Upload' | Upload \| Live |
| 10 | SourceRef | nvarchar(max) | yes |  |  | Live: site_id, point_id, date range (JSON) |
| 11 | HeaderJson | nvarchar(max) | yes |  |  | column headers + units row as read |
| 12 | ReadingCount | int | yes |  |  |  |
| 13 | FirstReadingUtc | datetime2(0) | yes |  |  |  |
| 14 | LastReadingUtc | datetime2(0) | yes |  |  |  |
| 15 | LoadStatus | varchar(20) | no |  | 'Staged' |  |
| 16 | LoadMessage | nvarchar(1000) | yes |  |  |  |
| 17 | LoadedAtUtc | datetime2(0) | no |  | SYSUTCDATETIME() |  |
| 18 | LoadedBy | nvarchar(128) | no |  | SUSER_SNAME() |  |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_SourceFile | Primary key | (SourceFileId) |
| FK_SourceFile_Sensor | Foreign key | SensorId &rarr; ta.Sensor (SensorId) |
| DF_SourceFile_Type | Default | SourceType = 'Upload' |
| DF_SourceFile_Status | Default | LoadStatus = 'Staged' |
| DF_SourceFile_Loaded | Default | LoadedAtUtc = SYSUTCDATETIME() |
| DF_SourceFile_By | Default | LoadedBy = SUSER_SNAME() |
| UQ_SourceFile_Sha_Sensor | Unique | (FileSha256, SensorId) |
| CK_SourceFile_Status | Check | (LoadStatus IN ('Staged', 'Loaded', 'Failed')) |
| CK_SourceFile_Header | Check | (HeaderJson IS NULL OR ISJSON(HeaderJson) = 1) |
| CK_SourceFile_Type | Check | (SourceType IN ('Upload', 'Live')) |
| CK_SourceFile_Ref | Check | (SourceRef IS NULL OR ISJSON(SourceRef) = 1) |

### stg.RawReading

file rows as text (staging). Area: Source files and readings (staging). 10 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | SourceFileId | int | no | PK |  |  |
| 2 | SourceRowNumber | int | no | PK |  | line in the file (header = 1, as in the app's gap listing) |
| 3 | DateText | nvarchar(30) | yes |  |  | 'Date'            e.g. '08/01/2025' or '2025-08-01 00:00:00' |
| 4 | TimeText | nvarchar(20) | yes |  |  | 'Time'            e.g. '11:29:27' |
| 5 | TimezoneText | nvarchar(64) | yes |  |  | 'Timezone'        e.g. 'America/New_York' |
| 6 | EpochText | nvarchar(20) | yes |  |  | 'Timestamp (UTC)' e.g. '1754062167' |
| 7 | DayNightText | nvarchar(10) | yes |  |  | 'Day/Night' |
| 8 | ValueText | nvarchar(40) | yes |  |  | 'AHU 1 (channel 0)' e.g. '73.2236' |
| 9 | OutsideTempText | nvarchar(40) | yes |  |  | 'Outside Temperature' e.g. '84.2' (blank when not measured) |
| 10 | StagedAtUtc | datetime2(0) | no |  | SYSUTCDATETIME() |  |

Constraints:

| Name | Type | Definition |
|---|---|---|
| DF_stgRaw_Staged | Default | StagedAtUtc = SYSUTCDATETIME() |
| PK_stgRawReading | Primary key | (SourceFileId, SourceRowNumber) |

### ta.RawReading

typed readings (UTC + local time, Day/Night, value, outside temperature). Area: Source files and readings. 13 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | RawReadingId | bigint | no | identity |  |  |
| 2 | SourceFileId | int | no | PK FK &rarr; ta.SourceFile |  |  |
| 3 | SensorId | int | no | FK &rarr; ta.Sensor |  |  |
| 4 | SourceRowNumber | int | no | PK |  |  |
| 5 | EpochSeconds | bigint | yes |  |  | 'Timestamp (UTC)' as in the file |
| 6 | TimestampUtc | datetime2(0) | yes |  |  | from EpochSeconds |
| 7 | LocalDate | date | no |  |  | 'Date' |
| 8 | LocalTime | time(0) | no |  |  | 'Time' |
| 9 | LocalTimestamp | datetime2(0) | no |  |  | Date + Time (what the app calls DateTime) |
| 10 | Timezone | varchar(64) | yes |  |  |  |
| 11 | DayNight | varchar(10) | yes |  |  |  |
| 12 | Value | decimal(12,4) | no |  |  | 4 decimals, as in the file |
| 13 | OutsideTemperature | decimal(12,4) | yes |  |  | the file's outside temperature at this reading |

Constraints:

| Name | Type | Definition |
|---|---|---|
| FK_RawReading_File | Foreign key | SourceFileId &rarr; ta.SourceFile (SourceFileId) |
| FK_RawReading_Sensor | Foreign key | SensorId &rarr; ta.Sensor (SensorId) |
| PK_RawReading | Primary key | (SourceFileId, SourceRowNumber) |
| UQ_RawReading_Id | Unique | (RawReadingId) |
| CK_RawReading_DayNight | Check | (DayNight IS NULL OR DayNight IN ('Day', 'Night')) |

Indexes:

| Name | Unique | Key columns | Included columns | Filter |
|---|---|---|---|---|
| IX_RawReading_Sensor_Utc | no | SensorId, TimestampUtc | Value, DayNight, LocalTimestamp |  |

### ta.ReferenceDocument

versions of Titanium_analytics.docx. Area: Reports. 6 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | ReferenceDocumentId | int | no | PK identity |  |  |
| 2 | FileName | nvarchar(260) | no |  |  |  |
| 3 | FileSha256 | binary(32) | no |  |  |  |
| 4 | FileContent | varbinary(max) | no |  |  |  |
| 5 | ExtractedText | nvarchar(max) | yes |  |  | the text the AI was given |
| 6 | AddedAtUtc | datetime2(0) | no |  | SYSUTCDATETIME() |  |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_ReferenceDocument | Primary key | (ReferenceDocumentId) |
| DF_RefDoc_Added | Default | AddedAtUtc = SYSUTCDATETIME() |
| UQ_ReferenceDocument_Sha | Unique | (FileSha256) |

### ta.AnalysisRun

who / when / which file / all parameters / app build. Area: Analysis runs and results. 41 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | AnalysisRunId | int | no | PK identity |  |  |
| 2 | SourceFileId | int | no | FK &rarr; ta.SourceFile |  |  |
| 3 | SensorId | int | no | FK &rarr; ta.Sensor |  |  |
| 4 | SheetName | nvarchar(128) | yes |  |  |  |
| 5 | TimestampColumn | nvarchar(150) | yes |  |  | 'DateTime' |
| 6 | ValueColumn | nvarchar(150) | no |  |  | 'AHU 1 (channel 0) [Fahrenheit]' |
| 7 | DateFrom | datetime2(0) | yes |  |  | From / To time period (local time) |
| 8 | DateTo | datetime2(0) | yes |  |  |  |
| 9 | BaselineMethod | varchar(20) | no |  |  | bollinger, ewma, percentile, iqr, mad |
| 10 | WindowSize | int | no |  |  | e.g. 96 |
| 11 | EwmaAlpha | decimal(9,4) | yes |  |  |  |
| 12 | K_E | decimal(9,4) | yes |  |  |  |
| 13 | K_P | decimal(9,4) | yes |  |  |  |
| 14 | N_P | int | yes |  |  |  |
| 15 | N_M | int | yes |  |  |  |
| 16 | K_M | decimal(9,4) | yes |  |  |  |
| 17 | N_Exit | int | yes |  |  |  |
| 18 | PercentileP | decimal(9,4) | yes |  |  |  |
| 19 | K_IQR | decimal(9,4) | yes |  |  |  |
| 20 | RocWindow | int | yes |  |  |  |
| 21 | RocBaselineWindow | int | yes |  |  |  |
| 22 | RocK | decimal(9,4) | yes |  |  |  |
| 23 | FrequencyWindow | int | yes |  |  |  |
| 24 | FrequencyMinCount | int | yes |  |  |  |
| 25 | W_Magnitude | decimal(9,4) | yes |  |  |  |
| 26 | W_Duration | decimal(9,4) | yes |  |  |  |
| 27 | W_Frequency | decimal(9,4) | yes |  |  |  |
| 28 | MaxGapMinutes | decimal(9,2) | yes |  |  |  |
| 29 | SkippedReadings | int | yes |  |  | removed by Max time gap (see ta.TimeGap) |
| 30 | ReadingsInFile | int | yes |  |  | readings in the period before removal |
| 31 | ParametersJson | nvarchar(max) | yes |  |  | everything the app sent, for exact re-runs |
| 32 | FiltersJson | nvarchar(max) | yes |  |  | step 2 choices: {"Site": ..., "SensorID": ...} |
| 33 | OutsideColumn | nvarchar(150) | yes |  |  | 'Outside Temperature [Fahrenheit]' (when the file has one) |
| 34 | SummaryJson | nvarchar(max) | yes |  |  | the app's result summary |
| 35 | ResultRowCount | int | yes |  |  |  |
| 36 | AppBuild | int | yes |  |  | build number from the badge |
| 37 | AppVersion | varchar(20) | yes |  |  | '1.0.12' |
| 38 | GitCommit | varchar(40) | yes |  |  |  |
| 39 | RunAtUtc | datetime2(0) | no |  | SYSUTCDATETIME() |  |
| 40 | RunBy | nvarchar(128) | no |  | SUSER_SNAME() |  |
| 41 | Status | varchar(20) | no |  | 'Created' |  |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_AnalysisRun | Primary key | (AnalysisRunId) |
| FK_Run_SourceFile | Foreign key | SourceFileId &rarr; ta.SourceFile (SourceFileId) |
| FK_Run_Sensor | Foreign key | SensorId &rarr; ta.Sensor (SensorId) |
| DF_Run_At | Default | RunAtUtc = SYSUTCDATETIME() |
| DF_Run_By | Default | RunBy = SUSER_SNAME() |
| DF_Run_Status | Default | Status = 'Created' |
| CK_Run_Status | Check | (Status IN ('Created', 'ResultsLoaded', 'Failed')) |
| CK_Run_Params | Check | (ParametersJson IS NULL OR ISJSON(ParametersJson) = 1) |
| CK_Run_Summary | Check | (SummaryJson IS NULL OR ISJSON(SummaryJson) = 1) |
| CK_Run_Filters | Check | (FiltersJson IS NULL OR ISJSON(FiltersJson) = 1) |
| CK_Run_Period | Check | (DateFrom IS NULL OR DateTo IS NULL OR DateFrom <= DateTo) |

### ta.ResultFile

the results CSV, byte for byte. Area: Analysis runs and results. 11 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | ResultFileId | int | no | PK identity |  |  |
| 2 | AnalysisRunId | int | no | FK &rarr; ta.AnalysisRun |  |  |
| 3 | FileName | nvarchar(260) | no |  |  | 'extreme_results_20250801-20260925.csv' |
| 4 | Scope | varchar(10) | no |  | 'all' |  |
| 5 | FileSizeBytes | bigint | no |  |  |  |
| 6 | FileSha256 | binary(32) | no |  |  |  |
| 7 | FileContent | varbinary(max) | no |  |  | the CSV, byte for byte |
| 8 | ResultRows | int | yes |  |  |  |
| 9 | LoadStatus | varchar(20) | no |  | 'Staged' |  |
| 10 | LoadMessage | nvarchar(1000) | yes |  |  |  |
| 11 | SavedAtUtc | datetime2(0) | no |  | SYSUTCDATETIME() |  |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_ResultFile | Primary key | (ResultFileId) |
| FK_ResultFile_Run | Foreign key | AnalysisRunId &rarr; ta.AnalysisRun (AnalysisRunId) |
| DF_ResultFile_Scope | Default | Scope = 'all' |
| DF_ResultFile_Status | Default | LoadStatus = 'Staged' |
| DF_ResultFile_Saved | Default | SavedAtUtc = SYSUTCDATETIME() |
| UQ_ResultFile_Sha | Unique | (AnalysisRunId, FileSha256) |
| CK_ResultFile_Scope | Check | (Scope IN ('all', 'page', 'filtered')) |
| CK_ResultFile_Status | Check | (LoadStatus IN ('Staged', 'Loaded', 'Failed')) |

### stg.AnalysisResult

results CSV rows as text (staging). Area: Analysis runs and results (staging). 35 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | ResultFileId | int | no | PK |  |  |
| 2 | SourceRowNumber | int | no | PK |  | data row in the CSV (1 = first) |
| 3 | Timestamp | nvarchar(40) | yes |  |  |  |
| 4 | Value | nvarchar(40) | yes |  |  |  |
| 5 | AbnormalChangeFlag | nvarchar(10) | yes |  |  |  |
| 6 | ConfirmedShiftFlag | nvarchar(10) | yes |  |  |  |
| 7 | DeltaLower | nvarchar(40) | yes |  |  |  |
| 8 | DeltaLower_pct | nvarchar(40) | yes |  |  |  |
| 9 | DeltaUpper | nvarchar(40) | yes |  |  |  |
| 10 | DeltaUpper_pct | nvarchar(40) | yes |  |  |  |
| 11 | DeltaX | nvarchar(40) | yes |  |  |  |
| 12 | EventEndTime | nvarchar(40) | yes |  |  |  |
| 13 | EventStartTime | nvarchar(40) | yes |  |  |  |
| 14 | ExtremeDirection | nvarchar(10) | yes |  |  |  |
| 15 | ExtremeFlag | nvarchar(10) | yes |  |  |  |
| 16 | FrequencyCount | nvarchar(20) | yes |  |  |  |
| 17 | LowerLimit | nvarchar(40) | yes |  |  |  |
| 18 | MaterialChangeFlag | nvarchar(10) | yes |  |  |  |
| 19 | MaterialExtremeFlag | nvarchar(10) | yes |  |  |  |
| 20 | MaterialityScore | nvarchar(40) | yes |  |  |  |
| 21 | MeanZ_event | nvarchar(40) | yes |  |  |  |
| 22 | MovingAverage | nvarchar(40) | yes |  |  |  |
| 23 | PersistenceCount | nvarchar(20) | yes |  |  |  |
| 24 | ROC | nvarchar(40) | yes |  |  |  |
| 25 | ROC_MeanBaseline | nvarchar(40) | yes |  |  |  |
| 26 | ROC_StdDev | nvarchar(40) | yes |  |  |  |
| 27 | ROC_ZScore | nvarchar(40) | yes |  |  |  |
| 28 | RollingStdDev | nvarchar(40) | yes |  |  |  |
| 29 | State | nvarchar(60) | yes |  |  |  |
| 30 | UpperLimit | nvarchar(40) | yes |  |  |  |
| 31 | ZScore | nvarchar(40) | yes |  |  |  |
| 32 | TimeGap_min | nvarchar(40) | yes |  |  |  |
| 33 | Day/Night | nvarchar(10) | yes |  |  |  |
| 34 | OutsideTemperature | nvarchar(40) | yes |  |  |  |
| 35 | StagedAtUtc | datetime2(0) | no |  | SYSUTCDATETIME() |  |

Constraints:

| Name | Type | Definition |
|---|---|---|
| DF_stgRes_Staged | Default | StagedAtUtc = SYSUTCDATETIME() |
| PK_stgAnalysisResult | Primary key | (ResultFileId, SourceRowNumber) |

### ta.AnalysisResult

typed results, one row per reading. Area: Analysis runs and results. 34 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | AnalysisRunId | int | no | PK FK &rarr; ta.AnalysisRun |  |  |
| 2 | RowNumber | int | no | PK |  |  |
| 3 | ReadingTime | datetime2(0) | no |  |  | CSV 'Timestamp' (local time) |
| 4 | Value | decimal(12,4) | no |  |  |  |
| 5 | DayNight | varchar(10) | yes |  |  |  |
| 6 | MovingAverage | float | yes |  |  |  |
| 7 | RollingStdDev | float | yes |  |  |  |
| 8 | UpperLimit | float | yes |  |  |  |
| 9 | LowerLimit | float | yes |  |  |  |
| 10 | ZScore | float | yes |  |  |  |
| 11 | DeltaX | float | yes |  |  |  |
| 12 | DeltaUpper | float | yes |  |  |  |
| 13 | DeltaUpper_pct | float | yes |  |  |  |
| 14 | DeltaLower | float | yes |  |  |  |
| 15 | DeltaLower_pct | float | yes |  |  |  |
| 16 | ExtremeFlag | bit | no |  |  |  |
| 17 | ExtremeDirection | varchar(10) | yes |  |  |  |
| 18 | State | varchar(40) | no |  |  |  |
| 19 | PersistenceCount | int | yes |  |  |  |
| 20 | EventStartTime | datetime2(0) | yes |  |  |  |
| 21 | EventEndTime | datetime2(0) | yes |  |  |  |
| 22 | MeanZ_event | float | yes |  |  |  |
| 23 | ConfirmedShiftFlag | bit | no |  |  |  |
| 24 | MaterialExtremeFlag | bit | no |  |  |  |
| 25 | ROC | float | yes |  |  |  |
| 26 | ROC_MeanBaseline | float | yes |  |  |  |
| 27 | ROC_StdDev | float | yes |  |  |  |
| 28 | ROC_ZScore | float | yes |  |  |  |
| 29 | AbnormalChangeFlag | bit | no |  |  |  |
| 30 | FrequencyCount | int | yes |  |  |  |
| 31 | MaterialChangeFlag | bit | no |  |  |  |
| 32 | MaterialityScore | float | yes |  |  |  |
| 33 | TimeGap_min | float | yes |  |  | minutes since the previous reading in the file |
| 34 | OutsideTemperature | float | yes |  |  | outside temperature at this reading (red line, gap) |

Constraints:

| Name | Type | Definition |
|---|---|---|
| FK_Result_Run | Foreign key | AnalysisRunId &rarr; ta.AnalysisRun (AnalysisRunId) |
| PK_AnalysisResult | Primary key | (AnalysisRunId, RowNumber) |
| CK_Result_DayNight | Check | (DayNight IS NULL OR DayNight IN ('Day', 'Night')) |
| CK_Result_Direction | Check | (ExtremeDirection IS NULL OR ExtremeDirection IN ('upper', 'lower', 'none')) |

Indexes:

| Name | Unique | Key columns | Included columns | Filter |
|---|---|---|---|---|
| IX_AnalysisResult_Run_Time | no | AnalysisRunId, ReadingTime | Value, [State], DayNight |  |
| IX_AnalysisResult_NotNormal | no | AnalysisRunId, [State], ReadingTime |  | [State] <> 'Normal' |

### ta.TimeGap

readings removed by Max time gap. Area: Analysis runs and results. 14 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | AnalysisRunId | int | no | PK FK &rarr; ta.AnalysisRun |  |  |
| 2 | GapNumber | int | no | PK |  | 'Gap #' |
| 3 | BeforeTime | datetime2(0) | yes |  |  | last kept reading before the gap (local time) |
| 4 | BeforeValue | float | yes |  |  |  |
| 5 | BeforeSourceRow | int | yes |  |  | line in the source file |
| 6 | AfterTime | datetime2(0) | no |  |  | the removed reading |
| 7 | AfterValue | float | yes |  |  |  |
| 8 | AfterSourceRow | int | yes |  |  |  |
| 9 | GapMinutes | float | no |  |  |  |
| 10 | GapHours | float | yes |  |  |  |
| 11 | EstMissingReadings | int | yes |  |  | gap / usual interval |
| 12 | IntervalMinutes | int | yes |  |  | usual interval between readings |
| 13 | MeasuredOn | varchar(12) | yes |  |  | 'UTC' or 'local time' |
| 14 | ContextJson | nvarchar(max) | yes |  |  | Before:/After: columns (Timezone, Day/Night ...) |

Constraints:

| Name | Type | Definition |
|---|---|---|
| FK_TimeGap_Run | Foreign key | AnalysisRunId &rarr; ta.AnalysisRun (AnalysisRunId) |
| PK_TimeGap | Primary key | (AnalysisRunId, GapNumber) |
| CK_TimeGap_Context | Check | (ContextJson IS NULL OR ISJSON(ContextJson) = 1) |

### ta.Report

each Word / Excel report of a run + its facts. Area: Reports. 21 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | ReportId | int | no | PK identity |  |  |
| 2 | AnalysisRunId | int | no | FK &rarr; ta.AnalysisRun |  |  |
| 3 | ResultFileId | int | yes | FK &rarr; ta.ResultFile |  |  |
| 4 | ReferenceDocumentId | int | yes | FK &rarr; ta.ReferenceDocument |  |  |
| 5 | FileName | nvarchar(260) | no |  |  | 'extreme_results_20250801-20251231.docx' |
| 6 | LocationLabel | nvarchar(150) | yes |  |  | 'Jensen Beach, AHU 1 (channel 0)' |
| 7 | UnitsLabel | nvarchar(10) | yes |  |  | N'°F' |
| 8 | Scope | varchar(10) | no |  | 'all' |  |
| 9 | PeriodStart | datetime2(0) | yes |  |  |  |
| 10 | PeriodEnd | datetime2(0) | yes |  |  |  |
| 11 | AISource | varchar(20) | no |  |  | 'openai' or 'built-in' |
| 12 | AIModel | varchar(60) | yes |  |  | 'gpt-4o-mini' |
| 13 | AINote | nvarchar(500) | yes |  |  |  |
| 14 | RemovedSentences | int | yes |  |  | AI sentences dropped by the number check |
| 15 | FactsJson | nvarchar(max) | yes |  |  | facts the report was built from |
| 16 | ReportTextJson | nvarchar(max) | yes |  |  | the wording used (AI or built-in) |
| 17 | FileSizeBytes | bigint | no |  |  |  |
| 18 | FileSha256 | binary(32) | no |  |  |  |
| 19 | ReportContent | varbinary(max) | no |  |  | the .docx or .xlsx, byte for byte |
| 20 | GeneratedAtUtc | datetime2(0) | no |  | SYSUTCDATETIME() |  |
| 21 | GeneratedBy | nvarchar(128) | no |  | SUSER_SNAME() |  |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_Report | Primary key | (ReportId) |
| FK_Report_Run | Foreign key | AnalysisRunId &rarr; ta.AnalysisRun (AnalysisRunId) |
| FK_Report_ResultFile | Foreign key | ResultFileId &rarr; ta.ResultFile (ResultFileId) |
| FK_Report_RefDoc | Foreign key | ReferenceDocumentId &rarr; ta.ReferenceDocument (ReferenceDocumentId) |
| DF_Report_Scope | Default | Scope = 'all' |
| DF_Report_Generated | Default | GeneratedAtUtc = SYSUTCDATETIME() |
| DF_Report_By | Default | GeneratedBy = SUSER_SNAME() |
| CK_Report_Scope | Check | (Scope IN ('all', 'page', 'file')) |
| CK_Report_Source | Check | (AISource IN ('openai', 'built-in')) |
| CK_Report_Facts | Check | (FactsJson IS NULL OR ISJSON(FactsJson) = 1) |
| CK_Report_Text | Check | (ReportTextJson IS NULL OR ISJSON(ReportTextJson) = 1) |

Indexes:

| Name | Unique | Key columns | Included columns | Filter |
|---|---|---|---|---|
| IX_Report_Run | no | AnalysisRunId, GeneratedAtUtc DESC |  |  |

### ta.SummaryReport

Analytics Summary reports (tab: Analytics Summary). Area: Reports. 27 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | SummaryReportId | int | no | PK identity |  |  |
| 2 | GeneratedAtUtc | datetime2(0) | no |  | SYSUTCDATETIME() |  |
| 3 | GeneratedLocal | datetime2(0) | yes |  |  | the time shown in the report (app's local time) |
| 4 | GeneratedBy | nvarchar(128) | no |  | SUSER_SNAME() |  |
| 5 | Customer | nvarchar(200) | yes |  |  | 'Invesco' |
| 6 | SiteName | nvarchar(200) | yes |  |  | 'Ladd' |
| 7 | NetworkId | nvarchar(200) | yes |  |  | the files' Network Id |
| 8 | Description | nvarchar(500) | yes |  |  | typed on the tab: 'Q4 review for the owner' |
| 9 | SummaryText | nvarchar(max) | yes |  |  | section 1 lead |
| 10 | TestedText | nvarchar(max) | yes |  |  | section 2 in one paragraph |
| 11 | OverallRating | varchar(40) | yes |  |  | 'Action needed' \| 'On track, with improvements' \| 'Meets industry standards' |
| 12 | PeriodStart | date | yes |  |  | data period of the report |
| 13 | PeriodEnd | date | yes |  |  |  |
| 14 | TsSources | int | yes |  |  | TS sources (current analysis or groups of saved runs) |
| 15 | WlSources | int | yes |  |  |  |
| 16 | Readings | bigint | yes |  |  |  |
| 17 | Sensors | int | yes |  |  |  |
| 18 | SavingsPerYear | decimal(18,2) | yes |  |  |  |
| 19 | RatingsJson | nvarchar(max) | yes |  |  | {"Speed of the analyses": "Meets", ...} |
| 20 | FactsJson | nvarchar(max) | yes |  |  | measured figures, for comparing similar reports |
| 21 | SourcesJson | nvarchar(max) | yes |  |  | what it was built from (files, run ids) |
| 22 | WordFileName | nvarchar(260) | yes |  |  |  |
| 23 | WordContent | varbinary(max) | yes |  |  | the .docx, byte for byte |
| 24 | ExcelFileName | nvarchar(260) | yes |  |  |  |
| 25 | ExcelContent | varbinary(max) | yes |  |  | the .xlsx, byte for byte |
| 26 | AppBuild | int | yes |  |  |  |
| 27 | AppVersion | varchar(20) | yes |  |  |  |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_SummaryReport | Primary key | (SummaryReportId) |
| DF_SummaryReport_At | Default | GeneratedAtUtc = SYSUTCDATETIME() |
| DF_SummaryReport_By | Default | GeneratedBy = SUSER_SNAME() |
| CK_SummaryReport_Ratings | Check | (RatingsJson IS NULL OR ISJSON(RatingsJson) = 1) |
| CK_SummaryReport_Facts | Check | (FactsJson   IS NULL OR ISJSON(FactsJson) = 1) |
| CK_SummaryReport_Sources | Check | (SourcesJson IS NULL OR ISJSON(SourcesJson) = 1) |
| CK_SummaryReport_Period | Check | (PeriodStart IS NULL OR PeriodEnd IS NULL OR PeriodStart <= PeriodEnd) |

Indexes:

| Name | Unique | Key columns | Included columns | Filter |
|---|---|---|---|---|
| IX_SummaryReport_Generated | no | GeneratedAtUtc DESC |  |  |
| IX_SummaryReport_Find | no | Customer, SiteName, NetworkId, GeneratedAtUtc DESC |  |  |

### ta.CostResult

cost and savings of each saved run: one row per run and per month (for reporting). Area: Cost and savings. 24 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | CostResultId | bigint | no | PK identity |  |  |
| 2 | AnalysisRunId | int | no | FK &rarr; ta.AnalysisRun |  |  |
| 3 | PeriodType | varchar(10) | no |  |  | 'Run' (the whole run) \| 'Month' |
| 4 | PeriodStart | date | no |  |  | first day with data (Month: in that month) |
| 5 | PeriodEnd | date | no |  |  | last day with data |
| 6 | MonthStart | date | yes |  |  | Month rows: the 1st of the month (for reporting) |
| 7 | Kind | char(2) | no |  |  | 'TS' (time series) \| 'WL' (water leak) |
| 8 | Days | decimal(9,2) | yes |  |  | days covered by the data (Run rows) |
| 9 | Sensors | int | yes |  |  |  |
| 10 | Incidents | int | yes |  |  |  |
| 11 | LeakMinutes | decimal(18,2) | yes |  |  |  |
| 12 | Gallons | decimal(18,2) | yes |  |  |  |
| 13 | WaterCost | decimal(18,2) | yes |  |  |  |
| 14 | IncidentCost | decimal(18,2) | yes |  |  |  |
| 15 | AbnormalHours | decimal(18,2) | yes |  |  |  |
| 16 | AbnormalShare | decimal(9,6) | yes |  |  | 0..1 |
| 17 | Kwh | decimal(18,2) | yes |  |  |  |
| 18 | TotalCost | decimal(18,2) | no |  |  | cost in the period |
| 19 | CostPerYear | decimal(18,2) | yes |  |  | Run rows: total x 365 / days |
| 20 | Savings | decimal(18,2) | yes |  |  | savings in the period if the causes are fixed |
| 21 | SavingsPerYear | decimal(18,2) | yes |  |  | Run rows |
| 22 | RatesJson | nvarchar(max) | yes |  |  | the [costs] rates used |
| 23 | CalculatedAtUtc | datetime2(0) | no |  | SYSUTCDATETIME() |  |
| 24 | AppBuild | int | yes |  |  |  |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_CostResult | Primary key | (CostResultId) |
| FK_CostResult_Run | Foreign key | AnalysisRunId &rarr; ta.AnalysisRun (AnalysisRunId) |
| DF_CostResult_At | Default | CalculatedAtUtc = SYSUTCDATETIME() |
| UQ_CostResult | Unique | (AnalysisRunId, PeriodType, PeriodStart) |
| CK_CostResult_Type | Check | (PeriodType IN ('Run', 'Month')) |
| CK_CostResult_Kind | Check | (Kind IN ('TS', 'WL')) |
| CK_CostResult_Rates | Check | (RatesJson IS NULL OR ISJSON(RatesJson) = 1) |
| CK_CostResult_Period | Check | (PeriodStart <= PeriodEnd) |

Indexes:

| Name | Unique | Key columns | Included columns | Filter |
|---|---|---|---|---|
| IX_CostResult_Month | no | PeriodType, MonthStart | AnalysisRunId, TotalCost, Savings |  |

### ta.AppUser

people who sign in: role admin | client, password hash (temporary until changed, v1.9), client pages (AllowedTabs, v1.6). Area: Users and access (v1.5 - v1.9). 14 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | AppUserId | int | no | PK identity |  | one row per user |
| 2 | UserName | nvarchar(80) | no | unique |  | sign-in name: 3-80 letters, digits or . _ @ - |
| 3 | DisplayName | nvarchar(120) | yes |  |  | the person's name |
| 4 | Email | nvarchar(254) | yes |  |  | email address |
| 5 | RoleName | varchar(20) | no |  |  | admin \| client |
| 6 | PasswordHash | nvarchar(255) | no |  |  | werkzeug scrypt / pbkdf2 hash, never the password |
| 7 | IsActive | bit | no |  | 1 | 0 = disabled (signed out within 5 minutes) |
| 8 | LastLoginAt | datetime2(0) | yes |  |  | last sign-in (UTC) |
| 9 | CreatedAt | datetime2(0) | no |  | SYSUTCDATETIME() | added (UTC) |
| 10 | CreatedBy | nvarchar(80) | yes |  |  | admin who added the user |
| 11 | UpdatedAt | datetime2(0) | yes |  |  | last change (UTC) |
| 12 | UpdatedBy | nvarchar(80) | yes |  |  | admin who changed the user |
| 13 | AllowedTabs | varchar(200) | yes |  |  | v1.6 - client pages: analysis, history, wl_analysis, wl_history, summary; NULL = all |
| 14 | MustChangePassword | bit | no |  | 0 | v1.9 - 1 = temporary password (set by an admin): the user must choose their own at the next sign-in |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_AppUser | Primary key | (AppUserId) |
| UQ_AppUser_UserName | Unique | (UserName) |
| CK_AppUser_Role | Check | (RoleName IN ('admin', 'client')) |
| CK_AppUser_AllowedTabs | Check | (AllowedTabs IS NULL OR (LEN(AllowedTabs) > 0 AND AllowedTabs NOT LIKE '%[^a-z_,]%')) |
| DF_AppUser_IsActive | Default | IsActive = 1 |
| DF_AppUser_CreatedAt | Default | CreatedAt = SYSUTCDATETIME() |
| DF_AppUser_MustChangePassword | Default | MustChangePassword = 0 |

### ta.AppUserAudit

sign-ins and user changes: who, what, when. Area: Users and access (v1.5). 7 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | AppUserAuditId | bigint | no | PK identity |  | one row per event |
| 2 | AppUserId | int | yes | FK &rarr; ta.AppUser |  | the user the event is about |
| 3 | UserName | nvarchar(80) | no |  |  | user name at the time |
| 4 | Action | varchar(30) | no |  |  | login \| login-failed \| create \| update \| password |
| 5 | Detail | nvarchar(400) | yes |  |  | e.g. role client -> admin, pages analysis,history |
| 6 | DoneBy | nvarchar(80) | yes |  |  | who did it (the admin, or the user signing in) |
| 7 | DoneAt | datetime2(0) | no |  | SYSUTCDATETIME() | when (UTC) |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_AppUserAudit | Primary key | (AppUserAuditId) |
| FK_AppUserAudit_User | Foreign key | AppUserId &rarr; ta.AppUser (AppUserId) |
| DF_AppUserAudit_DoneAt | Default | DoneAt = SYSUTCDATETIME() |

Indexes:

| Name | Unique | Key columns | Included columns | Filter |
|---|---|---|---|---|
| IX_AppUserAudit_User | no | AppUserId, DoneAt |  |  |

### ta.AppUserCustomer

the customers whose saved runs and summaries a client user may see in TS / WL History and on the Summary tab (plus what they saved themselves). Area: Users and access (v1.7). 4 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | AppUserId | int | no | PK FK &rarr; ta.AppUser |  | the client user |
| 2 | Customer | nvarchar(200) | no | PK |  | customer name as in ta.Sensor.Customer |
| 3 | AddedAt | datetime2(0) | no |  | SYSUTCDATETIME() | when (UTC) |
| 4 | AddedBy | nvarchar(80) | yes |  |  | admin who added it |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_AppUserCustomer | Primary key | (AppUserId, Customer) |
| FK_AppUserCustomer_User | Foreign key | AppUserId &rarr; ta.AppUser (AppUserId) |
| DF_AppUserCustomer_AddedAt | Default | AddedAt = SYSUTCDATETIME() |

### ta.ActivityLog

who did what and when: one row per action in the app, written in the background by activity_log.py (also to logs\activity_YYYY-MM.log). Area: Users and access (v1.8). 19 columns.

| # | Column | Type | Null | Key | Default | Description |
|---|---|---|---|---|---|---|
| 1 | ActivityLogId | bigint | no | PK identity |  | one row per action |
| 2 | AtUtc | datetime2(3) | no |  | SYSUTCDATETIME() | when (UTC) |
| 3 | UserName | nvarchar(80) | yes |  |  | signed-in user (or the name typed at a failed sign-in) |
| 4 | RoleName | varchar(20) | yes |  |  | admin \| client \| local |
| 5 | AppUserId | int | yes |  |  | ta.AppUser id for database users |
| 6 | Action | varchar(60) | no |  |  | e.g. Sign in, Upload file, Run analysis, Download report |
| 7 | Area | varchar(20) | yes |  |  | TS \| WL \| History \| Summary \| Security \| Sign-in \| Utility |
| 8 | Method | varchar(10) | yes |  |  | GET \| POST |
| 9 | Path | nvarchar(300) | yes |  |  | address of the request |
| 10 | StatusCode | int | yes |  |  | 200 ok, 401 / 403 refused, 5xx error |
| 11 | DurationMs | int | yes |  |  | how long it took |
| 12 | SiteName | nvarchar(200) | yes |  |  | site / location given with the action |
| 13 | Customer | nvarchar(200) | yes |  |  | customer given with the action |
| 14 | FileName | nvarchar(260) | yes |  |  | uploaded or source file |
| 15 | AnalysisRunId | int | yes |  |  | history run (ta.vw_ActivityLog adds its site, sensor, customer) |
| 16 | ReportName | nvarchar(260) | yes |  |  | generated / downloaded / emailed report |
| 17 | Detail | nvarchar(1000) | yes |  |  | value column, format, pages, customers, refusal reason ... |
| 18 | IpAddress | varchar(45) | yes |  |  | where the request came from |
| 19 | UserAgent | nvarchar(300) | yes |  |  | browser |

Constraints:

| Name | Type | Definition |
|---|---|---|
| PK_ActivityLog | Primary key | (ActivityLogId) |
| DF_ActivityLog_At | Default | AtUtc = SYSUTCDATETIME() |

Indexes:

| Name | Unique | Key columns | Included columns | Filter |
|---|---|---|---|---|
| IX_ActivityLog_At | no | AtUtc DESC |  |  |
| IX_ActivityLog_User | no | UserName, AtUtc DESC |  |  |

## 6. Views

| View | Purpose | Reads from | Used by |
|---|---|---|---|
| ta.vw_RawReading_SourceLayout | raw readings in the original file layout (Date, Time, Timezone, Timestamp (UTC), Day/Night, value, outside temperature) | ta.RawReading, ta.Sensor | the database tool / exports: recreate the original file |
| ta.vw_Reading | one reading per sensor and time across all uploads (newest upload wins) | ta.RawReading | database tool, reporting |
| ta.vw_AnalysisResult_CsvLayout | results in the app's CSV column order | ta.AnalysisResult | the database tool / exports: recreate the results CSV |
| ta.vw_RunHistory | one line per analysis run: site, sensor, file, parameters, counts of result files, reports and Extreme readings | ta.AnalysisRun, ta.SourceFile, ta.Sensor, ta.Site, ta.ResultFile, ta.Report, ta.AnalysisResult | database tool, reporting (run overview) |
| ta.vw_SummaryReport | the saved summary reports list without the file contents (sizes only) | ta.SummaryReport | database tool, reporting |
| ta.vw_CostResult | cost rows with customer, site, sensor, Network Id, file and run date | ta.CostResult, ta.AnalysisRun, ta.Sensor, ta.Site, ta.SourceFile | ta.vw_CostBySiteMonth, reporting tools |
| ta.vw_CostBySiteMonth | cost and savings per customer, site, Kind (TS / WL) and month; newest run per sensor, value column and month | ta.vw_CostResult | reporting tools; the app (cost history in every report and in the Summary report) |
| ta.vw_AppUser | the users with role, active and client pages, without the password hash (v1.6 adds AllowedTabs) | ta.AppUser | database tool, reporting (who uses the app) |
| ta.vw_ActivityLog | the activity log with the run's site, sensor and customer | ta.ActivityLog, ta.AnalysisRun, ta.Sensor, ta.Site | Activity log tab (admins), reporting |
| ta.vw_AppUserCustomer | each client user with the customers they may see | ta.AppUserCustomer, ta.AppUser | database tool, reporting (who sees which customer) |

## 7. Stored procedures

| Procedure | Parameter | What it does | Called by |
|---|---|---|---|
| ta.usp_LoadRawReadings | @SourceFileId INT | types stg.RawReading into ta.RawReading (date, time, epoch &rarr; UTC, Day/Night, value, outside temperature); updates ta.SourceFile counts and status; clears the staging rows; re-runnable | history_writer.py, converter_db.py (Save to history, File converter) |
| ta.usp_LoadAnalysisResults | @ResultFileId INT | types stg.AnalysisResult into ta.AnalysisResult; updates ta.ResultFile and sets ta.AnalysisRun.Status = ResultsLoaded; clears the staging rows; re-runnable | history_writer.py (Save to history) |

## 8. Which app code uses which table

| Object | Written by | Read by |
|---|---|---|
| ta.Site, ta.Sensor, ta.SourceFile | history_writer.py, converter_db.py | history_reader.py, converter_db.py, routes/summary.py |
| stg.RawReading, stg.AnalysisResult | history_writer.py (then the load procedures) | – |
| ta.RawReading | ta.usp_LoadRawReadings | converter_db.py (outside temperature from the database) |
| ta.AnalysisRun | history_writer.py | history_reader.py, cost_results.py, routes/summary.py |
| ta.ResultFile | history_writer.py | – |
| ta.AnalysisResult | ta.usp_LoadAnalysisResults | history_reader.py, routes/summary.py |
| ta.TimeGap, ta.Report | history_writer.py | history_reader.py |
| ta.ReferenceDocument | history_writer.py | – |
| ta.SummaryReport | summary_store.py (Summary tab: Save to the history) | summary_store.py (saved reports list, Word / Excel, Similar) |
| ta.CostResult | cost_results.py (last step of Save to history; Update cost results button; tools\backfill_cost_results.py) | ta.vw_CostBySiteMonth &rarr; cost_results.site_history (reports) |
| ta.ActivityLog | activity_log.py (after every action, in the background) | activity_log.read &rarr; routes/security_admin.py (Activity log tab, CSV) |
| ta.AppUser, ta.AppUserAudit, ta.AppUserCustomer | user_store.py (Security tab: add, change, disable, new password; sign-in: last sign-in + audit) | user_store.py &rarr; security.py (sign-in, role and client pages on every request), routes/security_admin.py; history_reader.py, routes/summary.py (client data limit) |

## 9. Scripts

| Script | What it does |
|---|---|
| database\reports\00_full_database_build.sql | builds the whole database image from nothing (29 steps) |
| database\reports\00_full_database_build_steps.md | every step and statement of the build |
| database\reports\04_summary_reports_v1_3.sql | upgrade 1.2 &rarr; 1.3: ta.SummaryReport + ta.vw_SummaryReport |
| database\reports\05_cost_results_v1_4.sql | upgrade 1.3 &rarr; 1.4: ta.CostResult + ta.vw_CostResult + ta.vw_CostBySiteMonth |
| database\reports\06_security_users_v1_5.sql | upgrade 1.4 &rarr; 1.5: ta.AppUser + ta.AppUserAudit + ta.vw_AppUser (users and roles) |
| database\reports\07_client_pages_v1_6.sql | upgrade 1.5 &rarr; 1.6: ta.AppUser.AllowedTabs (client pages TS / WL / both) + view update |
| database\reports\08_client_customers_v1_7.sql | upgrade 1.6 &rarr; 1.7: ta.AppUserCustomer + ta.vw_AppUserCustomer (client customers) |
| database\reports\09_activity_log_v1_8.sql | upgrade 1.7 &rarr; 1.8: ta.ActivityLog + ta.vw_ActivityLog (activity log) |
| database\reports\10_must_change_password_v1_9.sql | upgrade 1.8 &rarr; 1.9: ta.AppUser.MustChangePassword (temporary passwords) + view update |
| python -m app.services.db_upgrade | runs the missing upgrades (1.3 &rarr; 1.9) in order; also run by 0_release.ps1 and the server deploy |
| database\tables\02_upgrade_history_v1_1.sql, 03_upgrade_history_v1_2.sql | upgrades 1.0 &rarr; 1.1 &rarr; 1.2 |
| database\sql\98_reset_history_data.sql | empties all history data, keeps the objects |
| database\sql\99_drop_history_full.sql, 99_drop_history_objects.sql | removes the objects |

## 10. Entity-relationship model (technical)

![ERM model](ERM_model.jpg)
