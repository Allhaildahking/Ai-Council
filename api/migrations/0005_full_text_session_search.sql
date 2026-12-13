-- Full-text-like substring search over every message in a user's durable sessions.
-- SECURITY INVOKER is deliberate: caller JWT + council_sessions RLS remain in force.
CREATE OR REPLACE FUNCTION public.search_council_sessions(
  p_query text,
  p_limit integer DEFAULT 50
)
RETURNS TABLE (
  id uuid,
  title text,
  mode text,
  rounds smallint,
  status text,
  version integer,
  created_at timestamptz,
  updated_at timestamptz,
  last_active_at timestamptz
)
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
  SELECT s.id, s.title, s.mode, s.rounds, s.status, s.version,
         s.created_at, s.updated_at, s.last_active_at
  FROM public.council_sessions AS s
  WHERE NULLIF(pg_catalog.btrim(p_query), '') IS NOT NULL
    AND (
      pg_catalog.strpos(pg_catalog.lower(s.title), pg_catalog.lower(pg_catalog.left(pg_catalog.btrim(p_query), 120))) > 0
      OR EXISTS (
        SELECT 1
        FROM pg_catalog.jsonb_array_elements(s.transcript) AS entry
        WHERE pg_catalog.strpos(
          pg_catalog.lower(pg_catalog.coalesce(entry ->> 'content', '')),
          pg_catalog.lower(pg_catalog.left(pg_catalog.btrim(p_query), 120))
        ) > 0
      )
    )
  ORDER BY s.updated_at DESC
  LIMIT pg_catalog.least(pg_catalog.greatest(pg_catalog.coalesce(p_limit, 50), 1), 50);
$$;

REVOKE ALL ON FUNCTION public.search_council_sessions(text, integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.search_council_sessions(text, integer) TO authenticated;
