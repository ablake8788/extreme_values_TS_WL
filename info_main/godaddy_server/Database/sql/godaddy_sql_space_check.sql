/* ============================================================================
   SQL Server space check - GoDaddy server 76-205-178-68\SQLEXPRESS1
   Run in SSMS connected to the GoDaddy instance (Remote Desktop to
   68.178.205.76, or from your PC with 68.178.205.76,14330).
   Read-only: changes nothing. Needs a login with VIEW SERVER STATE
   (an administrator login is simplest).

   Result sets
     1  Server and edition (SQL Express has a 10 GB limit per database)
     2  Disk drives that hold SQL Server files: total / free
     3  Per database: data and log, allocated vs used, % of Express limit
     4  Per file: path, size, used, free, growth and max size
     5  Largest tables in @TopTablesDb
     6  Backups in the last 30 days: size and destination
   ============================================================================ */
SET NOCOUNT ON;

DECLARE @ExpressLimitMB decimal(18,2) = 10240;          -- 10 GB data limit (Express)
DECLARE @TopTablesDb    sysname       = N'PBI_Projects'; -- database for result 5

/* ---------- 1. Server and edition ---------- */
SELECT  @@SERVERNAME                                        AS server_name,
        CAST(SERVERPROPERTY('Edition')        AS nvarchar(128)) AS edition,
        CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(128)) AS product_version,
        CASE WHEN CAST(SERVERPROPERTY('EngineEdition') AS int) = 4
             THEN 'YES: each database data file total is limited to 10 GB'
             ELSE 'NO' END                                  AS is_express_edition,
        (SELECT CAST(physical_memory_kb / 1024.0 / 1024 AS decimal(10,1)) FROM sys.dm_os_sys_info) AS server_ram_gb;

/* ---------- 2. Drives used by SQL Server files ---------- */
SELECT  DISTINCT
        vs.volume_mount_point                                         AS drive,
        vs.logical_volume_name                                        AS volume_label,
        CAST(vs.total_bytes     / 1073741824.0 AS decimal(10,2))      AS total_gb,
        CAST((vs.total_bytes - vs.available_bytes) / 1073741824.0 AS decimal(10,2)) AS used_gb,
        CAST(vs.available_bytes / 1073741824.0 AS decimal(10,2))      AS free_gb,
        CAST(100.0 * vs.available_bytes / vs.total_bytes AS decimal(5,1)) AS free_pct
FROM    sys.master_files mf
CROSS APPLY sys.dm_os_volume_stats(mf.database_id, mf.file_id) vs
ORDER BY drive;

/* ---------- collect file sizes from every database ---------- */
IF OBJECT_ID('tempdb..#files') IS NOT NULL DROP TABLE #files;
CREATE TABLE #files (
    database_name nvarchar(128), file_name nvarchar(128), file_type nvarchar(60),
    physical_name nvarchar(260), size_mb decimal(18,2), used_mb decimal(18,2) NULL,
    growth nvarchar(40), max_size nvarchar(40));

DECLARE @db sysname, @sql nvarchar(max);
DECLARE c CURSOR LOCAL FAST_FORWARD FOR
    SELECT name FROM sys.databases
    WHERE state_desc = 'ONLINE' AND HAS_DBACCESS(name) = 1
    ORDER BY name;
OPEN c; FETCH NEXT FROM c INTO @db;
WHILE @@FETCH_STATUS = 0
BEGIN
    SET @sql = N'USE ' + QUOTENAME(@db) + N';
    INSERT #files
    SELECT DB_NAME(), f.name, f.type_desc, f.physical_name,
           f.size / 128.0,
           FILEPROPERTY(f.name, ''SpaceUsed'') / 128.0,
           CASE WHEN f.is_percent_growth = 1 THEN CAST(f.growth AS varchar(20)) + '' %''
                ELSE CAST(f.growth / 128 AS varchar(20)) + '' MB'' END,
           CASE f.max_size WHEN -1 THEN ''Unlimited'' WHEN 0 THEN ''No growth''
                ELSE CAST(CAST(f.max_size / 128.0 AS decimal(18,0)) AS varchar(20)) + '' MB'' END
    FROM sys.database_files f;';
    BEGIN TRY EXEC sys.sp_executesql @sql; END TRY
    BEGIN CATCH PRINT N'Skipped ' + @db + N': ' + ERROR_MESSAGE(); END CATCH;
    FETCH NEXT FROM c INTO @db;
END
CLOSE c; DEALLOCATE c;

/* ---------- 3. Per database summary ---------- */
SELECT  @@SERVERNAME AS server_name,
        database_name,
        SUM(CASE WHEN file_type = 'ROWS' THEN size_mb END)            AS data_allocated_mb,
        SUM(CASE WHEN file_type = 'ROWS' THEN used_mb END)            AS data_used_mb,
        SUM(CASE WHEN file_type = 'ROWS' THEN size_mb - used_mb END)  AS data_free_mb,
        SUM(CASE WHEN file_type = 'LOG'  THEN size_mb END)            AS log_allocated_mb,
        SUM(CASE WHEN file_type = 'LOG'  THEN used_mb END)            AS log_used_mb,
        SUM(size_mb)                                                  AS total_allocated_mb,
        CAST(100.0 * SUM(CASE WHEN file_type = 'ROWS' THEN size_mb END) / @ExpressLimitMB AS decimal(5,1))
                                                                      AS pct_of_express_10gb,
        (SELECT recovery_model_desc FROM sys.databases d WHERE d.name = #files.database_name) AS recovery_model
FROM    #files
GROUP BY database_name
ORDER BY total_allocated_mb DESC;

/* ---------- 4. Per file detail ---------- */
SELECT  database_name, file_name, file_type, physical_name,
        size_mb, used_mb, size_mb - used_mb AS free_mb,
        CAST(100.0 * used_mb / NULLIF(size_mb, 0) AS decimal(5,1)) AS used_pct,
        growth, max_size
FROM    #files
ORDER BY size_mb DESC;

/* ---------- 5. Largest tables in @TopTablesDb ---------- */
IF DB_ID(@TopTablesDb) IS NOT NULL
BEGIN
    SET @sql = N'USE ' + QUOTENAME(@TopTablesDb) + N';
    SELECT TOP (25)
           DB_NAME() AS database_name, s.name AS schema_name, t.name AS table_name,
           (SELECT SUM(p.rows) FROM sys.partitions p
             WHERE p.object_id = t.object_id AND p.index_id IN (0,1)) AS row_count,
           CAST(SUM(ps.reserved_page_count) / 128.0 AS decimal(18,2)) AS reserved_mb,
           CAST(SUM(ps.used_page_count)     / 128.0 AS decimal(18,2)) AS used_mb,
           CAST(SUM(CASE WHEN ps.index_id IN (0,1) THEN ps.used_page_count ELSE 0 END) / 128.0 AS decimal(18,2)) AS data_mb,
           CAST(SUM(CASE WHEN ps.index_id > 1     THEN ps.used_page_count ELSE 0 END) / 128.0 AS decimal(18,2)) AS index_mb
    FROM   sys.dm_db_partition_stats ps
    JOIN   sys.tables  t ON t.object_id = ps.object_id
    JOIN   sys.schemas s ON s.schema_id = t.schema_id
    GROUP BY s.name, t.name, t.object_id
    ORDER BY reserved_mb DESC;';
    EXEC sys.sp_executesql @sql;
END
ELSE
    PRINT N'Database ' + @TopTablesDb + N' not found on this server; result 5 skipped.';

/* ---------- 6. Backups in the last 30 days ---------- */
SELECT  b.database_name,
        CASE b.type WHEN 'D' THEN 'Full' WHEN 'I' THEN 'Differential' WHEN 'L' THEN 'Log' ELSE b.type END AS backup_type,
        COUNT(*)                                                    AS backups,
        CAST(SUM(b.backup_size) / 1048576.0 AS decimal(18,2))       AS total_size_mb,
        CAST(SUM(b.compressed_backup_size) / 1048576.0 AS decimal(18,2)) AS total_on_disk_mb,
        MAX(b.backup_finish_date)                                   AS last_backup,
        MAX(mf.physical_device_name)                                AS example_destination
FROM    msdb.dbo.backupset b
JOIN    msdb.dbo.backupmediafamily mf ON mf.media_set_id = b.media_set_id
WHERE   b.backup_finish_date >= DATEADD(DAY, -30, GETDATE())
GROUP BY b.database_name, b.type
ORDER BY b.database_name, backup_type;
