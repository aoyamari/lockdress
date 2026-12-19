-- Catalog fingerprint of schema public (OID-free) + data checksum of orders + alembic version.
WITH cols AS (
  SELECT format('col %s.%s %s notnull=%s default=%s identity=%s', c.relname, a.attname,
                format_type(a.atttypid, a.atttypmod), a.attnotnull,
                pg_get_expr(d.adbin, d.adrelid), a.attidentity) AS line
  FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
  JOIN pg_namespace n ON n.oid = c.relnamespace
  LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
  WHERE n.nspname = 'public' AND c.relkind IN ('r','p') AND a.attnum > 0 AND NOT a.attisdropped
), idx AS (
  SELECT format('idx %s valid=%s ready=%s live=%s', pg_get_indexdef(i.indexrelid), i.indisvalid, i.indisready, i.indislive) AS line
  FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE n.nspname = 'public'
), cons AS (
  SELECT format('con %s.%s %s', c.relname, k.conname, pg_get_constraintdef(k.oid)) AS line
  FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE n.nspname = 'public'
), allx AS (SELECT line FROM cols UNION ALL SELECT line FROM idx UNION ALL SELECT line FROM cons)
SELECT 'schema_md5', md5(string_agg(line, E'\n' ORDER BY line)), count(*) FROM allx
UNION ALL
SELECT 'data_md5', md5(string_agg(o::text, E'\n' ORDER BY o.id)), count(*) FROM orders o
UNION ALL
SELECT 'alembic_version', string_agg(version_num, ','), count(*) FROM alembic_version;
