# Full database image - extreme_values_TS_WL (history database PBI_Projects)

Run **`database\reports\00_full_database_build.sql`** once in the database tool (F5) to build the whole database from nothing.
It runs the 29 steps below in this order; each step is its own batch, prints `STEP n/29`, and is safe to run again.
The order follows the foreign keys: a table comes after every table it refers to; procedures and views come after
the tables they read.

| Step | What | Objects / statements |
| --- | --- | --- |
| 1 | **Create the database PBI_Projects** - database (compatibility level 130+ for the JSON functions) | `USE master`<br>`CREATE DATABASE PBI_Projects;`<br>`ALTER DATABASE PBI_Projects SET COMPATIBILITY_LEVEL` |
| 2 | **Switch to PBI_Projects and set the session options** - USE, ANSI_NULLS, QUOTED_IDENTIFIER | `USE PBI_Projects`<br>`SET ANSI_NULLS ON`<br>`SET QUOTED_IDENTIFIER ON` |
| 3 | **Create the schemas ta (typed history) and stg (staging)** - schemas ta, stg | `CREATE SCHEMA ta`<br>`CREATE SCHEMA stg` |
| 4 | **Table ta.Site** - sites (one row per site name) | `CREATE TABLE ta.Site` |
| 5 | **Table ta.Sensor + unique index** - sensors (channel, units, SensorID, category, location, Network Id, customer, address) | `CREATE TABLE ta.Sensor`<br>`CREATE UNIQUE INDEX UX_Sensor_Channel_External ON ta.Sensor` |
| 6 | **Table ta.SourceFile** - the original uploaded / Live file, byte for byte | `CREATE TABLE ta.SourceFile` |
| 7 | **Table stg.RawReading** - file rows as text (staging) | `CREATE TABLE stg.RawReading` |
| 8 | **Table ta.RawReading + index** - typed readings (UTC + local time, Day/Night, value, outside temperature) | `CREATE TABLE ta.RawReading`<br>`CREATE INDEX IX_RawReading_Sensor_Utc ON ta.RawReading` |
| 9 | **Table ta.ReferenceDocument** - versions of Titanium_analytics.docx | `CREATE TABLE ta.ReferenceDocument` |
| 10 | **Table ta.AnalysisRun** - who / when / which file / all parameters / app build | `CREATE TABLE ta.AnalysisRun` |
| 11 | **Table ta.ResultFile** - the results CSV, byte for byte | `CREATE TABLE ta.ResultFile` |
| 12 | **Table stg.AnalysisResult** - results CSV rows as text (staging) | `CREATE TABLE stg.AnalysisResult` |
| 13 | **Table ta.AnalysisResult + 2 indexes** - typed results, one row per reading | `CREATE TABLE ta.AnalysisResult`<br>`CREATE INDEX IX_AnalysisResult_Run_Time ON ta.AnalysisResult`<br>`CREATE INDEX IX_AnalysisResult_NotNormal ON ta.AnalysisResult` |
| 14 | **Table ta.TimeGap** - readings removed by Max time gap | `CREATE TABLE ta.TimeGap` |
| 15 | **Table ta.Report + index** - each Word / Excel report of a run + its facts | `CREATE TABLE ta.Report`<br>`CREATE INDEX IX_Report_Run ON ta.Report` |
| 16 | **Table ta.SummaryReport + 2 indexes** - Analytics TS & WL Summary reports (tab: Analytics TS & WL Summary) | `CREATE TABLE ta.SummaryReport`<br>`CREATE INDEX IX_SummaryReport_Generated ON ta.SummaryReport`<br>`CREATE INDEX IX_SummaryReport_Find ON ta.SummaryReport` |
| 17 | **Table ta.CostResult + index** - cost and savings of each saved run: one row per run and per month (for reporting) | `CREATE TABLE ta.CostResult`<br>`CREATE INDEX IX_CostResult_Month ON ta.CostResult` |
| 18 | **Procedure ta.usp_LoadRawReadings** - ETL: stg.RawReading -> ta.RawReading | `CREATE OR ALTER PROCEDURE ta.usp_LoadRawReadings`<br>`INSERT INTO ta.RawReading` |
| 19 | **Procedure ta.usp_LoadAnalysisResults** - ELT: stg.AnalysisResult -> ta.AnalysisResult | `CREATE OR ALTER PROCEDURE ta.usp_LoadAnalysisResults`<br>`INSERT INTO ta.AnalysisResult` |
| 20 | **View ta.vw_RawReading_SourceLayout** - raw readings in the original file layout | `CREATE OR ALTER VIEW ta.vw_RawReading_SourceLayout` |
| 21 | **View ta.vw_Reading** - one reading per sensor and time (newest upload wins) | `CREATE OR ALTER VIEW ta.vw_Reading` |
| 22 | **View ta.vw_AnalysisResult_CsvLayout** - results in the app's CSV column order | `CREATE OR ALTER VIEW ta.vw_AnalysisResult_CsvLayout` |
| 23 | **View ta.vw_RunHistory** - one line per analysis run (TS History / WL History) | `CREATE OR ALTER VIEW ta.vw_RunHistory` |
| 24 | **View ta.vw_SummaryReport** - the saved summary reports list (no file contents) | `CREATE OR ALTER VIEW ta.vw_SummaryReport` |
| 25 | **View ta.vw_CostResult** - cost rows with customer, site, sensor and run | `CREATE OR ALTER VIEW ta.vw_CostResult` |
| 26 | **View ta.vw_CostBySiteMonth** - cost and savings per customer, site, kind and month (newest run per sensor) | `CREATE OR ALTER VIEW ta.vw_CostBySiteMonth` |
| 27 | **Starter data** - site Jensen Beach + sensor AHU 1 (channel 0) | `INSERT INTO ta.Site`<br>`INSERT INTO ta.Sensor` |
| 28 | **App access on the SERVER (optional - changes security)** - login + database user + read/write/execute for the account the app runs as. Only on the server (the app runs there as NT AUTHORITY\SYSTEM); on the PC the app runs as you and this step is not needed. Set @AppAccount = N'' to skip it. | `CREATE LOGIN [app account]`<br>`CREATE USER [app account]`<br>`ALTER ROLE db_datareader`<br>`ALTER ROLE db_datawriter`<br>`GRANT EXECUTE ON SCHEMA::ta` |
| 29 | **Verify the full image** - every table / view / procedure present, counts, version columns | `USE PBI_Projects`<br>`SELECT x.ObjectName`<br>`COL_LENGTH` |

## Result (version 1.4 image)

| Schema | Tables | Views | Procedures |
| --- | --- | --- | --- |
| ta | 12: Site, Sensor, SourceFile, RawReading, ReferenceDocument, AnalysisRun, ResultFile, AnalysisResult, TimeGap, Report, SummaryReport, CostResult | 7: vw_RawReading_SourceLayout, vw_Reading, vw_AnalysisResult_CsvLayout, vw_RunHistory, vw_SummaryReport, vw_CostResult, vw_CostBySiteMonth | 2: usp_LoadRawReadings, usp_LoadAnalysisResults |
| stg | 2: RawReading, AnalysisResult | - | - |

Indexes (8): UX_Sensor_Channel_External, IX_RawReading_Sensor_Utc, IX_AnalysisResult_Run_Time,
IX_AnalysisResult_NotNormal, IX_Report_Run, IX_SummaryReport_Generated, IX_SummaryReport_Find, IX_CostResult_Month
(+ the primary keys and unique constraints in the table definitions).

## Other database scripts

| Script | Use |
| --- | --- |
| database\tables\02_upgrade_history_v1_1.sql | upgrade an existing 1.0 database to 1.1 |
| database\tables\03_upgrade_history_v1_2.sql | upgrade an existing 1.1 database to 1.2 |
| database\reports\04_summary_reports_v1_3.sql | upgrade an existing 1.2 database to 1.3 (Analytics TS & WL Summary) |
| database\reports\05_cost_results_v1_4.sql | upgrade an existing 1.3 database to 1.4 (ta.CostResult, cost per site per month for reporting) |
| tools\backfill_cost_results.py, or "Update cost results" on the Summary tab | fill ta.CostResult for runs saved before 1.4 |
| database\sql\03_history_queries.sql, 04_history_utility.sql, 05_verify_history_v1_2.sql | queries and checks |
| database\reports\run_summary.sql, processing_report.sql, extreme_data_export.sql | reports on saved runs |
| database\sql\98_reset_history_data.sql | empty the tables (keeps the structure) |
| database\sql\99_drop_history_objects.sql, 99_drop_history_full.sql | remove the history objects |
