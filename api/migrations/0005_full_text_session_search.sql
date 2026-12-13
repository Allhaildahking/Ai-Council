-- Indexed full-text search over every message in a user's durable sessions.
-- SECURITY INVOKER is deliberate: caller JWT + council_sessions RLS remain in force.
ALTER TABLE public.council_sessions
  ADD COLUMN IF NOT EXISTS search_vector tsvector NOT NULL DEFAULT ''::tsvector;

CREATE INDEX IF NOT EXISTS council_sessions_search_vector_idx
  ON public.council_sessions USING GIN (search_vector);

CREATE OR REPLACE FUNCTION public.set_council_session_search_vector()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
DECLARE
  transcript_text text;
BEGIN
  SELECT COALESCE(
    pg_catalog.string_agg(COALESCE(entry ->> 'content', ''), ' '),
    ''
  )
  INTO transcript_text
  FROM pg_catalog.jsonb_array_elements(COALESCE(NEW.transcript, '[]'::jsonb)) AS entry;

  NEW.search_vector := pg_catalog.to_tsvector(
    'pg_catalog.simple'::regconfig,
    COALESCE(NEW.title, '') || ' ' || COALESCE(transcript_text, '')
  );
  RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.set_council_session_search_vector() FROM PUBLIC;

DROP TRIGGER IF EXISTS council_sessions_search_vector ON public.council_sessions;
CREATE TRIGGER council_sessions_search_vector
  BEFORE INSERT OR UPDATE OF title, transcript ON public.council_sessions
  FOR EACH ROW EXECUTE FUNCTION public.set_council_session_search_vector();

UPDATE public.council_sessions AS s
SET search_vector = pg_catalog.to_tsvector(
  'pg_catalog.simple'::regconfig,
  COALESCE(s.title, '') || ' ' || COALESCE((
    SELECT pg_catalog.string_agg(COALESCE(entry ->> 'content', ''), ' ')
    FROM pg_catalog.jsonb_array_elements(COALESCE(s.transcript, '[]'::jsonb)) AS entry
  ), '')
);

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
    AND s.search_vector @@ pg_catalog.plainto_tsquery(
      'pg_catalog.simple'::regconfig,
      pg_catalog.left(pg_catalog.btrim(p_query), 120)
    )
  ORDER BY s.updated_at DESC
  LIMIT LEAST(GREATEST(COALESCE(p_limit, 50), 1), 50);
$$;

REVOKE ALL ON FUNCTION public.search_council_sessions(text, integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.search_council_sessions(text, integer) TO authenticated;
