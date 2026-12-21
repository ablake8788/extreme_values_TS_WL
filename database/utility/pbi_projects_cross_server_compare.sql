/* ============================================================================
   PBI_Projects - cross-server comparison (T-SQL)
     LOCAL  : localhost  (machine ALEXB)            -> run this script HERE
     REMOTE : 76-205-178-68\SQLEXPRESS1 (GoDaddy VPS, public IP 68.178.205.76)

   Part 0  Prerequisites on the GoDaddy server (one time, done in Windows/SSMS)
   Part 1  Create the linked server on LOCAL (one time)
   Part 2  Compare: objects + code, columns, indexes, row counts (run any time)

   Parts 1 and 2 only READ from PBI_Projects; they change no data.
   ============================================================================ */

/* ----------------------------------------------------------------------------
   PART 0 - prerequisites on the GoDaddy server (Remote Desktop to 68.178.205.76)
   ----------------------------------------------------------------------------
   1. SQL Server Configuration Manager -> SQL Server Network Configuration
      -> Protocols for SQLEXPRESS1 -> TCP/IP = Enabled.
      TCP/IP Properties -> IP Addresses -> IPAll: clear "TCP Dynamic Ports",
      set "TCP Port" = 14330 (any free port). Restart "SQL Server (SQLEXPRESS1)".
   2. Windows Defender Firewall -> Inbound rule: TCP 14330, Allow,
      Scope -> Remote IP = YOUR home/office public IP only (never "Any").
      Also allow it in the GoDaddy VPS firewall if one is enabled.
   3. SSMS on the server -> server Properties -> Security ->
      "SQL Server and Windows Authentication mode" (restart service if changed).
   4. Create a read-only login for the comparison (run on the GoDaddy server):

        CREATE LOGIN pbi_compare WITH PASSWORD = N'<choose a strong password>';
        USE PBI_Projects;
        CREATE USER pbi_compare FOR LOGIN pbi_compare;
        GRANT VIEW DEFINITION TO pbi_compare;      -- see code of procs/views
        ALTER ROLE db_datareader ADD MEMBER pbi_compare;

   5. Test from your PC (Command Prompt):
        sqlcmd -S 68.178.205.76,14330 -U pbi_compare -Q "SELECT @@SERVERNAME"
      It should print 76-205-178-68\SQLEXPRESS1.
   ---------------------------------------------------------------------------- */


/* ============================================================================
   PART 1 - linked server on LOCAL (run once; re-run to change settings)
   ============================================================================ */
USE master;
GO
-- Remove an older definition with the same name (only this linked server).
IF EXISTS (SELECT 1 FROM sys.servers WHERE name = N'GODADDY_SQL')
    EXEC sp_dropserver @server = N'GODADDY_SQL', @droplogins = 'droplogins';
GO
EXEC sp_addlinkedserver
     @server     = N'GODADDY_SQL',
     @srvproduct = N'',
     @provider   = N'MSOLEDBSQL',            -- if "not registered": use N'SQLNCLI11'
     @datasrc    = N'68.178.205.76,14330';   -- IP,port from Part 0
GO
EXEC sp_addlinkedsrvlogin
     @rmtsrvname  = N'GODADDY_SQL',
     @useself     = N'FALSE',
     @locallogin  = NULL,
     @rmtuser     = N'pbi_compare',
     @rmtpassword = N'<password of pbi_compare>';   -- type it here yourself
GO
EXEC sp_serveroption N'GODADDY_SQL', 'rpc out', 'true';
EXEC sp_serveroption N'GODADDY_SQL', 'remote proc transaction promotion', 'false';
EXEC sp_serveroption N'GODADDY_SQL', 'connect timeout', '30';
GO
-- Test: should return the GoDaddy server name and a database id (not NULL)
SELECT * FROM OPENQUERY(GODADDY_SQL,
    'SELECT @@SERVERNAME AS remote_server, DB_ID(''PBI_Projects'') AS pbi_projects_db_id');
GO


/* ============================================================================
   PART 2 - compare PBI_Projects on LOCAL vs GODADDY_SQL
   ============================================================================ */
SET NOCOUNT ON;

DECLARE @Db       sysname = N'PBI_Projects';  -- same name on both servers
DECLARE @ShowSame bit     = 0;                -- 1 = also list identical items
DECLARE @q nvarchar(max);
DECLARE @LocalServer  sysname = @@SERVERNAME;
DECLARE @RemoteServer sysname;

SELECT @RemoteServer = remote_server
FROM OPENQUERY(GODADDY_SQL, 'SELECT @@SERVERNAME AS remote_server');

/* ---------- temp tables ---------- */
IF OBJECT_ID('tempdb..#obj_l') IS NOT NULL DROP TABLE #obj_l;
IF OBJECT_ID('tempdb..#obj_r') IS NOT NULL DROP TABLE #obj_r;
IF OBJECT_ID('tempdb..#col_l') IS NOT NULL DROP TABLE #col_l;
IF OBJECT_ID('tempdb..#col_r') IS NOT NULL DROP TABLE #col_r;
IF OBJECT_ID('tempdb..#ix_l')  IS NOT NULL DROP TABLE #ix_l;
IF OBJECT_ID('tempdb..#ix_r')  IS NOT NULL DROP TABLE #ix_r;
IF OBJECT_ID('tempdb..#rc_l')  IS NOT NULL DROP TABLE #rc_l;
IF OBJECT_ID('tempdb..#rc_r')  IS NOT NULL DROP TABLE #rc_r;

CREATE TABLE #obj_l (schema_name nvarchar(128), object_name nvarchar(128), object_type nvarchar(60),
                     parent_name nvarchar(128), modify_date datetime, def_hash varchar(64));
CREATE TABLE #col_l (schema_name nvarchar(128), table_name nvarchar(128), column_id int, column_name nvarchar(128),
                     type_name nvarchar(128), max_length smallint, precision tinyint, scale tinyint,
                     is_nullable bit, is_identity bit);
CREATE TABLE #ix_l  (schema_name nvarchar(128), table_name nvarchar(128), index_name nvarchar(128),
                     index_type nvarchar(60), is_unique bit, is_primary_key bit, columns_list nvarchar(4000));
CREATE TABLE #rc_l  (schema_name nvarchar(128), table_name nvarchar(128), row_count bigint);
SELECT * INTO #obj_r FROM #obj_l WHERE 1 = 0;
SELECT * INTO #col_r FROM #col_l WHERE 1 = 0;
SELECT * INTO #ix_r  FROM #ix_l  WHERE 1 = 0;
SELECT * INTO #rc_r  FROM #rc_l  WHERE 1 = 0;

/* ---------- 1. objects + hash of their code (whitespace ignored) ---------- */
SET @q = N'
SELECT s.name, o.name, o.type_desc,
       ISNULL(OBJECT_NAME(o.parent_object_id, DB_ID(N''{db}'')), N''''),
       o.modify_date,
       CONVERT(varchar(64), HASHBYTES(''SHA2_256'',
           REPLACE(REPLACE(REPLACE(REPLACE(m.definition, CHAR(13), N''''), CHAR(10), N''''), CHAR(9), N''''), N'' '', N'''')), 2)
FROM   [{db}].sys.objects o
JOIN   [{db}].sys.schemas s ON s.schema_id = o.schema_id
LEFT JOIN [{db}].sys.sql_modules m ON m.object_id = o.object_id
WHERE  o.is_ms_shipped = 0 AND o.type NOT IN (''IT'',''S'',''SQ'');';
SET @q = REPLACE(@q, N'{db}', @Db);
INSERT #obj_l EXEC (@q);
INSERT #obj_r EXEC (@q) AT GODADDY_SQL;

/* ---------- 2. columns of tables and views ---------- */
SET @q = N'
SELECT s.name, t.name, c.column_id, c.name, ty.name, c.max_length, c.precision, c.scale, c.is_nullable, c.is_identity
FROM   [{db}].sys.columns c
JOIN   [{db}].sys.objects t ON t.object_id = c.object_id AND t.is_ms_shipped = 0 AND t.type IN (''U'',''V'')
JOIN   [{db}].sys.schemas s ON s.schema_id = t.schema_id
JOIN   [{db}].sys.types  ty ON ty.user_type_id = c.user_type_id;';
SET @q = REPLACE(@q, N'{db}', @Db);
INSERT #col_l EXEC (@q);
INSERT #col_r EXEC (@q) AT GODADDY_SQL;

/* ---------- 3. indexes with their columns ---------- */
SET @q = N'
SELECT s.name, t.name, i.name, i.type_desc, i.is_unique, i.is_primary_key,
       STUFF((SELECT N'','' + c.name
                     + CASE WHEN ic.is_descending_key = 1 THEN N'' DESC'' ELSE N'''' END
                     + CASE WHEN ic.is_included_column = 1 THEN N'' (incl)'' ELSE N'''' END
              FROM [{db}].sys.index_columns ic
              JOIN [{db}].sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
              WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id
              ORDER BY ic.is_included_column, ic.key_ordinal, ic.index_column_id
              FOR XML PATH('''')), 1, 1, N'''')
FROM   [{db}].sys.indexes i
JOIN   [{db}].sys.objects t ON t.object_id = i.object_id AND t.is_ms_shipped = 0 AND t.type IN (''U'',''V'')
JOIN   [{db}].sys.schemas s ON s.schema_id = t.schema_id
WHERE  i.type > 0;';
SET @q = REPLACE(@q, N'{db}', @Db);
INSERT #ix_l EXEC (@q);
INSERT #ix_r EXEC (@q) AT GODADDY_SQL;

/* ---------- 4. row counts ---------- */
SET @q = N'
SELECT s.name, t.name, SUM(p.rows)
FROM   [{db}].sys.partitions p
JOIN   [{db}].sys.objects t ON t.object_id = p.object_id AND t.type = ''U'' AND t.is_ms_shipped = 0
JOIN   [{db}].sys.schemas s ON s.schema_id = t.schema_id
WHERE  p.index_id IN (0,1)
GROUP BY s.name, t.name;';
SET @q = REPLACE(@q, N'{db}', @Db);
INSERT #rc_l EXEC (@q);
INSERT #rc_r EXEC (@q) AT GODADDY_SQL;


/* ============================== RESULTS ============================== */

/* R0. Which servers were compared */
SELECT @LocalServer AS local_server, @RemoteServer AS remote_server, @Db AS database_name,
       (SELECT COUNT(*) FROM #obj_l) AS local_objects, (SELECT COUNT(*) FROM #obj_r) AS remote_objects,
       SYSDATETIME() AS compared_at;

/* R1. Summary by status */
;WITH cmp AS (
    SELECT CASE WHEN r.object_name IS NULL THEN 'ONLY ON LOCAL'
                WHEN l.object_name IS NULL THEN 'ONLY ON GODADDY'
                WHEN ISNULL(l.def_hash,'') <> ISNULL(r.def_hash,'') THEN 'CODE DIFFERS'
                ELSE 'SAME' END AS status,
           COALESCE(l.object_type, r.object_type) AS object_type
    FROM #obj_l l
    FULL JOIN #obj_r r ON r.schema_name = l.schema_name AND r.object_name = l.object_name
                      AND r.object_type = l.object_type AND r.parent_name = l.parent_name)
SELECT status, object_type, COUNT(*) AS objects
FROM cmp GROUP BY status, object_type
ORDER BY CASE status WHEN 'ONLY ON LOCAL' THEN 1 WHEN 'ONLY ON GODADDY' THEN 2 WHEN 'CODE DIFFERS' THEN 3 ELSE 4 END, object_type;

/* R2. Object-by-object comparison */
SELECT @LocalServer  AS local_server,
       @RemoteServer AS remote_server,
       COALESCE(l.schema_name, r.schema_name) AS schema_name,
       COALESCE(l.object_name, r.object_name) AS object_name,
       COALESCE(l.object_type, r.object_type) AS object_type,
       NULLIF(COALESCE(l.parent_name, r.parent_name), N'') AS parent_object,
       CASE WHEN r.object_name IS NULL THEN 'ONLY ON LOCAL'
            WHEN l.object_name IS NULL THEN 'ONLY ON GODADDY'
            WHEN ISNULL(l.def_hash,'') <> ISNULL(r.def_hash,'') THEN 'CODE DIFFERS'
            ELSE 'SAME' END AS status,
       l.modify_date AS local_modified,
       r.modify_date AS godaddy_modified
FROM #obj_l l
FULL JOIN #obj_r r ON r.schema_name = l.schema_name AND r.object_name = l.object_name
                  AND r.object_type = l.object_type AND r.parent_name = l.parent_name
WHERE @ShowSame = 1
   OR r.object_name IS NULL OR l.object_name IS NULL
   OR ISNULL(l.def_hash,'') <> ISNULL(r.def_hash,'')
ORDER BY 7, 5, 3, 4;   -- status, type, schema, object

/* R3. Column differences (tables/views that exist on both servers) */
SELECT COALESCE(l.schema_name, r.schema_name) AS schema_name,
       COALESCE(l.table_name,  r.table_name)  AS table_name,
       COALESCE(l.column_name, r.column_name) AS column_name,
       CASE WHEN r.column_name IS NULL THEN 'ONLY ON LOCAL'
            WHEN l.column_name IS NULL THEN 'ONLY ON GODADDY'
            WHEN l.type_name <> r.type_name OR l.max_length <> r.max_length
              OR l.precision <> r.precision OR l.scale <> r.scale
              OR l.is_nullable <> r.is_nullable OR l.is_identity <> r.is_identity THEN 'DEFINITION DIFFERS'
            ELSE 'SAME' END AS status,
       CONCAT(l.type_name, '(', l.max_length, ',', l.precision, ',', l.scale, ')',
              CASE l.is_nullable WHEN 1 THEN ' NULL' WHEN 0 THEN ' NOT NULL' END,
              CASE WHEN l.is_identity = 1 THEN ' IDENTITY' END) AS local_definition,
       CONCAT(r.type_name, '(', r.max_length, ',', r.precision, ',', r.scale, ')',
              CASE r.is_nullable WHEN 1 THEN ' NULL' WHEN 0 THEN ' NOT NULL' END,
              CASE WHEN r.is_identity = 1 THEN ' IDENTITY' END) AS godaddy_definition
FROM #col_l l
FULL JOIN #col_r r ON r.schema_name = l.schema_name AND r.table_name = l.table_name AND r.column_name = l.column_name
WHERE EXISTS (SELECT 1 FROM #col_l x WHERE x.schema_name = COALESCE(l.schema_name, r.schema_name) AND x.table_name = COALESCE(l.table_name, r.table_name))
  AND EXISTS (SELECT 1 FROM #col_r y WHERE y.schema_name = COALESCE(l.schema_name, r.schema_name) AND y.table_name = COALESCE(l.table_name, r.table_name))
  AND (@ShowSame = 1 OR r.column_name IS NULL OR l.column_name IS NULL
       OR l.type_name <> r.type_name OR l.max_length <> r.max_length OR l.precision <> r.precision
       OR l.scale <> r.scale OR l.is_nullable <> r.is_nullable OR l.is_identity <> r.is_identity)
ORDER BY 1, 2, 3;

/* R4. Index differences (matched by table + index name).
       Note: primary keys created without a name get a random name on each
       server, so they can appear as ONLY ON LOCAL / ONLY ON GODADDY pairs. */
SELECT COALESCE(l.schema_name, r.schema_name) AS schema_name,
       COALESCE(l.table_name,  r.table_name)  AS table_name,
       COALESCE(l.index_name,  r.index_name)  AS index_name,
       CASE WHEN r.index_name IS NULL THEN 'ONLY ON LOCAL'
            WHEN l.index_name IS NULL THEN 'ONLY ON GODADDY'
            WHEN l.index_type <> r.index_type OR l.is_unique <> r.is_unique
              OR ISNULL(l.columns_list, N'') <> ISNULL(r.columns_list, N'') THEN 'DEFINITION DIFFERS'
            ELSE 'SAME' END AS status,
       l.index_type AS local_type,   l.columns_list AS local_columns,
       r.index_type AS godaddy_type, r.columns_list AS godaddy_columns
FROM #ix_l l
FULL JOIN #ix_r r ON r.schema_name = l.schema_name AND r.table_name = l.table_name AND r.index_name = l.index_name
WHERE @ShowSame = 1 OR r.index_name IS NULL OR l.index_name IS NULL
   OR l.index_type <> r.index_type OR l.is_unique <> r.is_unique
   OR ISNULL(l.columns_list, N'') <> ISNULL(r.columns_list, N'')
ORDER BY 1, 2, 3;

/* R5. Row counts side by side (all tables) */
SELECT COALESCE(l.schema_name, r.schema_name) AS schema_name,
       COALESCE(l.table_name,  r.table_name)  AS table_name,
       l.row_count AS local_rows,
       r.row_count AS godaddy_rows,
       ISNULL(l.row_count, 0) - ISNULL(r.row_count, 0) AS difference,
       CASE WHEN r.table_name IS NULL THEN 'ONLY ON LOCAL'
            WHEN l.table_name IS NULL THEN 'ONLY ON GODADDY'
            WHEN l.row_count = r.row_count THEN 'SAME'
            ELSE 'DIFFERENT' END AS status
FROM #rc_l l
FULL JOIN #rc_r r ON r.schema_name = l.schema_name AND r.table_name = l.table_name
ORDER BY 6, 1, 2;
