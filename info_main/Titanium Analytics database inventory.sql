/* ============================================================================
   Titanium Analytics - inventory of all related database objects
   Server: SQL Server (T-SQL). Read-only: this script changes nothing.

   HOW TO USE
   1. Open in SSMS (or Azure Data Studio) connected to the server.
   2. Set @DbPattern to match your database name(s). Examples:
        N'%titanium%'      -> TitaniumAnalytics, titanium_dev, ...
        N'%extreme%'       -> ExtremeValues, extreme_values_TS_WL, ...
        N'MyExactDbName'   -> one database
   3. Leave @ObjPattern = N'%' for all objects, or filter, e.g. N'%sensor%'.
   4. Run (F5). Result sets:
        1  Server details (server name, instance, version)
        2  All databases on the server (matched ones flagged)
        3  Object count by database and type
        4  Every object (tables, views, procedures, functions, triggers, ...)
        5  Every column of tables and views
        6  Dependencies between objects (what uses what)
        7  Database users and roles
        8  SQL Agent jobs that reference the database(s)
   ============================================================================ */
SET NOCOUNT ON;

DECLARE @DbPattern  sysname = N'%titanium%';   -- <== change if needed
DECLARE @ObjPattern sysname = N'%';            -- <== object name filter


SELECT @@SERVERNAME AS server_name, name AS database_name FROM sys.databases ORDER BY name;

/* ---------- 1. Server details ---------- */
SELECT  @@SERVERNAME                                   AS server_name,
        CAST(SERVERPROPERTY('MachineName')  AS sysname) AS machine_name,
        ISNULL(CAST(SERVERPROPERTY('InstanceName') AS sysname), N'MSSQLSERVER (default)') AS instance_name,
        CAST(SERVERPROPERTY('Edition')        AS nvarchar(128)) AS edition,
        CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(128)) AS product_version,
        CAST(SERVERPROPERTY('ProductLevel')   AS nvarchar(128)) AS product_level,
        DB_NAME()                                       AS current_database,
        SUSER_SNAME()                                   AS connected_as,
        SYSDATETIME()                                   AS run_at;

/* ---------- 2. Databases on this server ---------- */
SELECT  @@SERVERNAME AS server_name,
        d.name       AS database_name,
        d.state_desc,
        d.recovery_model_desc,
        d.compatibility_level,
        d.create_date,
        CASE WHEN d.name LIKE @DbPattern THEN 'YES' ELSE '' END AS matches_pattern,
        CASE WHEN HAS_DBACCESS(d.name) = 1 THEN 'YES' ELSE 'NO' END AS you_have_access
FROM    sys.databases d
ORDER BY matches_pattern DESC, d.name;

/* ---------- temp tables for results gathered from each matching database ---------- */
IF OBJECT_ID('tempdb..#objects') IS NOT NULL DROP TABLE #objects;
IF OBJECT_ID('tempdb..#columns') IS NOT NULL DROP TABLE #columns;
IF OBJECT_ID('tempdb..#deps')    IS NOT NULL DROP TABLE #deps;
IF OBJECT_ID('tempdb..#users')   IS NOT NULL DROP TABLE #users;

CREATE TABLE #objects (
    server_name    sysname, database_name sysname, schema_name sysname,
    object_name    sysname, object_type   nvarchar(60),
    parent_object  sysname NULL, row_count bigint NULL,
    create_date    datetime, modify_date  datetime);

CREATE TABLE #columns (
    server_name  sysname, database_name sysname, schema_name sysname,
    object_name  sysname, object_type   nvarchar(60),
    column_id    int,     column_name   sysname, data_type sysname,
    max_length   smallint, precision tinyint, scale tinyint,
    is_nullable  bit, is_identity bit, is_computed bit);

CREATE TABLE #deps (
    server_name  sysname, database_name sysname,
    referencing_schema sysname, referencing_object sysname, referencing_type nvarchar(60),
    referenced_server  sysname NULL, referenced_database sysname NULL,
    referenced_schema  sysname NULL, referenced_object   sysname NULL);

CREATE TABLE #users (
    server_name sysname, database_name sysname, principal_name sysname,
    principal_type nvarchar(60), login_name sysname NULL,
    role_memberships nvarchar(max) NULL, create_date datetime);

/* ---------- loop over every matching database ---------- */
DECLARE @db sysname, @sql nvarchar(max);

DECLARE db_cursor CURSOR LOCAL FAST_FORWARD FOR
    SELECT name FROM sys.databases
    WHERE  name LIKE @DbPattern
      AND  state_desc = 'ONLINE'
      AND  HAS_DBACCESS(name) = 1
    ORDER BY name;

OPEN db_cursor;
FETCH NEXT FROM db_cursor INTO @db;

WHILE @@FETCH_STATUS = 0
BEGIN
    SET @sql = N'USE ' + QUOTENAME(@db) + N';

    /* objects */
    INSERT #objects
    SELECT  @@SERVERNAME, DB_NAME(), s.name, o.name, o.type_desc,
            OBJECT_SCHEMA_NAME(o.parent_object_id) + N''.'' + OBJECT_NAME(o.parent_object_id),
            p.row_count, o.create_date, o.modify_date
    FROM    sys.objects o
    JOIN    sys.schemas s ON s.schema_id = o.schema_id
    LEFT JOIN (SELECT object_id, SUM(rows) AS row_count
               FROM sys.partitions WHERE index_id IN (0,1)
               GROUP BY object_id) p ON p.object_id = o.object_id
    WHERE   o.is_ms_shipped = 0
      AND   o.name LIKE @ObjPattern;

    /* user-defined types (not in sys.objects) */
    INSERT #objects
    SELECT  @@SERVERNAME, DB_NAME(), s.name, t.name,
            CASE WHEN t.is_table_type = 1 THEN N''USER_TABLE_TYPE'' ELSE N''USER_DATA_TYPE'' END,
            NULL, NULL, NULL, NULL
    FROM    sys.types t JOIN sys.schemas s ON s.schema_id = t.schema_id
    WHERE   t.is_user_defined = 1 AND t.name LIKE @ObjPattern;

    /* indexes (named, excluding heaps) */
    INSERT #objects
    SELECT  @@SERVERNAME, DB_NAME(), s.name, i.name, N''INDEX_'' + i.type_desc,
            s.name + N''.'' + o.name, NULL, NULL, NULL
    FROM    sys.indexes i
    JOIN    sys.objects o ON o.object_id = i.object_id AND o.is_ms_shipped = 0
    JOIN    sys.schemas s ON s.schema_id = o.schema_id
    WHERE   i.type > 0 AND i.is_primary_key = 0 AND i.is_unique_constraint = 0
      AND   o.name LIKE @ObjPattern;

    /* columns of tables and views */
    INSERT #columns
    SELECT  @@SERVERNAME, DB_NAME(), s.name, o.name, o.type_desc,
            c.column_id, c.name, ty.name, c.max_length, c.precision, c.scale,
            c.is_nullable, c.is_identity, c.is_computed
    FROM    sys.columns c
    JOIN    sys.objects o  ON o.object_id = c.object_id
    JOIN    sys.schemas s  ON s.schema_id = o.schema_id
    JOIN    sys.types   ty ON ty.user_type_id = c.user_type_id
    WHERE   o.is_ms_shipped = 0 AND o.type IN (''U'',''V'')
      AND   o.name LIKE @ObjPattern;

    /* dependencies: which object uses which */
    INSERT #deps
    SELECT  @@SERVERNAME, DB_NAME(),
            OBJECT_SCHEMA_NAME(d.referencing_id), OBJECT_NAME(d.referencing_id), o.type_desc,
            d.referenced_server_name, ISNULL(d.referenced_database_name, DB_NAME()),
            d.referenced_schema_name, d.referenced_entity_name
    FROM    sys.sql_expression_dependencies d
    JOIN    sys.objects o ON o.object_id = d.referencing_id
    WHERE   o.name LIKE @ObjPattern;

    /* users and roles */
    INSERT #users
    SELECT  @@SERVERNAME, DB_NAME(), dp.name, dp.type_desc, sp.name,
            STUFF((SELECT N'', '' + r.name
                   FROM sys.database_role_members rm
                   JOIN sys.database_principals r ON r.principal_id = rm.role_principal_id
                   WHERE rm.member_principal_id = dp.principal_id
                   FOR XML PATH('''')), 1, 2, N''''),
            dp.create_date
    FROM    sys.database_principals dp
    LEFT JOIN sys.server_principals sp ON sp.sid = dp.sid
    WHERE   dp.type IN (''S'',''U'',''G'',''R'',''E'',''X'')
      AND   dp.is_fixed_role = 0
      AND   dp.name NOT IN (N''dbo'',N''guest'',N''INFORMATION_SCHEMA'',N''sys'',N''public'');';

    BEGIN TRY
        EXEC sys.sp_executesql @sql, N'@ObjPattern sysname', @ObjPattern = @ObjPattern;
    END TRY
    BEGIN CATCH
        PRINT N'Skipped ' + @db + N': ' + ERROR_MESSAGE();
    END CATCH;

    FETCH NEXT FROM db_cursor INTO @db;
END

CLOSE db_cursor;
DEALLOCATE db_cursor;

IF NOT EXISTS (SELECT 1 FROM #objects)
    PRINT N'No objects found. Check result set 2 for the database name and change @DbPattern.';

/* ---------- 3. Summary: object count by database and type ---------- */
SELECT  server_name, database_name, object_type, COUNT(*) AS object_count
FROM    #objects
GROUP BY server_name, database_name, object_type
ORDER BY database_name, object_type;

/* ---------- 4. All objects ---------- */
SELECT  server_name, database_name, schema_name, object_name, object_type,
        parent_object, row_count, create_date, modify_date,
        server_name + N'.' + database_name + N'.' + schema_name + N'.' + object_name AS full_name
FROM    #objects
ORDER BY database_name, object_type, schema_name, object_name;

/* ---------- 5. Columns ---------- */
SELECT  * FROM #columns
ORDER BY database_name, schema_name, object_name, column_id;

/* ---------- 6. Dependencies ---------- */
SELECT  * FROM #deps
ORDER BY database_name, referencing_schema, referencing_object, referenced_object;

/* ---------- 7. Users and roles ---------- */
SELECT  * FROM #users
ORDER BY database_name, principal_type, principal_name;

/* ---------- 8. SQL Agent jobs that touch these databases ---------- */
BEGIN TRY
    SELECT  @@SERVERNAME AS server_name, j.name AS job_name, j.enabled,
            s.step_id, s.step_name, s.subsystem, s.database_name,
            LEFT(s.command, 400) AS command_start
    FROM    msdb.dbo.sysjobs j
    JOIN    msdb.dbo.sysjobsteps s ON s.job_id = j.job_id
    WHERE   s.database_name LIKE @DbPattern
       OR   s.command LIKE @DbPattern
       OR   j.name LIKE @DbPattern
    ORDER BY j.name, s.step_id;
END TRY
BEGIN CATCH
    PRINT N'SQL Agent jobs not listed (no access to msdb): ' + ERROR_MESSAGE();
END CATCH;