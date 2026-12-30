BEGIN;

CREATE SCHEMA IF NOT EXISTS app_private;
REVOKE ALL ON SCHEMA app_private FROM PUBLIC, anon;
GRANT USAGE ON SCHEMA app_private TO anon, authenticated;

ALTER TABLE public.events
    ADD COLUMN IF NOT EXISTS description text,
    ADD COLUMN IF NOT EXISTS category text,
    ADD COLUMN IF NOT EXISTS starts_at timestamptz,
    ADD COLUMN IF NOT EXISTS ends_at timestamptz,
    ADD COLUMN IF NOT EXISTS venue text,
    ADD COLUMN IF NOT EXISTS registration_deadline timestamptz,
    ADD COLUMN IF NOT EXISTS banner_url text;

ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.registrations ENABLE ROW LEVEL SECURITY;

CREATE INDEX IF NOT EXISTS registrations_event_id_idx
    ON public.registrations (event_id);

CREATE OR REPLACE FUNCTION app_private.is_organizer()
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.users AS u
        WHERE u.id = auth.uid()
          AND lower(u.role) = 'organizer'
    );
$$;

CREATE OR REPLACE FUNCTION app_private.owns_event(p_event_id uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT app_private.is_organizer()
       AND EXISTS (
            SELECT 1
            FROM public.events AS e
            WHERE e.id = p_event_id
              AND e.organizer_id = auth.uid()
       );
$$;

CREATE OR REPLACE FUNCTION app_private.is_registered_for_event(p_event_id uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT auth.uid() IS NOT NULL
       AND EXISTS (
            SELECT 1
            FROM public.registrations AS r
            WHERE r.event_id = p_event_id
              AND r.user_id = auth.uid()
       );
$$;

CREATE OR REPLACE FUNCTION app_private.can_view_user(p_user_id uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT p_user_id = auth.uid()
       OR (
            app_private.is_organizer()
            AND EXISTS (
                SELECT 1
                FROM public.registrations AS r
                JOIN public.events AS e ON e.id = r.event_id
                WHERE r.user_id = p_user_id
                  AND e.organizer_id = auth.uid()
            )
       );
$$;

REVOKE ALL ON FUNCTION app_private.is_organizer() FROM PUBLIC;
REVOKE ALL ON FUNCTION app_private.owns_event(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION app_private.is_registered_for_event(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION app_private.can_view_user(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app_private.is_organizer() TO anon, authenticated;
GRANT EXECUTE ON FUNCTION app_private.owns_event(uuid) TO anon, authenticated;
GRANT EXECUTE ON FUNCTION app_private.is_registered_for_event(uuid) TO anon, authenticated;
GRANT EXECUTE ON FUNCTION app_private.can_view_user(uuid) TO anon, authenticated;

DROP POLICY IF EXISTS users_read_self_or_event_attendees ON public.users;
CREATE POLICY users_read_self_or_event_attendees
    ON public.users
    FOR SELECT
    TO authenticated
    USING (app_private.can_view_user(id));

DROP POLICY IF EXISTS events_read_public_or_owned ON public.events;
CREATE POLICY events_read_public_or_owned
    ON public.events
    FOR SELECT
    TO anon, authenticated
    USING (
        status IN ('upcoming', 'published')
        OR app_private.owns_event(id)
        OR app_private.is_registered_for_event(id)
    );

DROP POLICY IF EXISTS events_insert_organizer_owned ON public.events;
CREATE POLICY events_insert_organizer_owned
    ON public.events
    FOR INSERT
    TO authenticated
    WITH CHECK (
        organizer_id = auth.uid()
        AND app_private.is_organizer()
    );

DROP POLICY IF EXISTS events_delete_organizer_owned ON public.events;
CREATE POLICY events_delete_organizer_owned
    ON public.events
    FOR DELETE
    TO authenticated
    USING (app_private.owns_event(id));

DROP POLICY IF EXISTS registrations_read_self_or_event_owner ON public.registrations;
CREATE POLICY registrations_read_self_or_event_owner
    ON public.registrations
    FOR SELECT
    TO authenticated
    USING (
        user_id = auth.uid()
        OR app_private.owns_event(event_id)
    );

GRANT SELECT ON public.events TO anon, authenticated;
GRANT INSERT, DELETE ON public.events TO authenticated;
REVOKE UPDATE ON public.events FROM anon, authenticated;
GRANT SELECT ON public.users TO authenticated;
REVOKE INSERT, UPDATE, DELETE ON public.users FROM anon, authenticated;
GRANT SELECT ON public.registrations TO authenticated;
REVOKE INSERT, UPDATE, DELETE ON public.registrations FROM anon, authenticated;

CREATE OR REPLACE FUNCTION public.get_event_registration_counts(p_event_ids uuid[])
RETURNS TABLE (event_id uuid, registration_count bigint)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT e.id, count(r.id)
    FROM public.events AS e
    LEFT JOIN public.registrations AS r ON r.event_id = e.id
    WHERE e.id = ANY (COALESCE(p_event_ids, ARRAY[]::uuid[]))
      AND (
          e.status IN ('upcoming', 'published')
          OR app_private.owns_event(e.id)
      )
    GROUP BY e.id;
$$;

CREATE OR REPLACE FUNCTION public.register_for_event(p_event_id uuid)
RETURNS SETOF public.registrations
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    actor_id uuid := auth.uid();
    actor_role text;
    event_row public.events%ROWTYPE;
    registered_count bigint;
BEGIN
    IF actor_id IS NULL THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'authentication_required';
    END IF;

    SELECT u.role INTO actor_role
    FROM public.users AS u
    WHERE u.id = actor_id;

    IF lower(actor_role) IS DISTINCT FROM 'student' THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'student_role_required';
    END IF;

    SELECT e.* INTO event_row
    FROM public.events AS e
    WHERE e.id = p_event_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'event_not_found';
    END IF;

    IF event_row.status IS NULL
       OR event_row.status NOT IN ('upcoming', 'published')
       OR (
            event_row.registration_deadline IS NOT NULL
            AND event_row.registration_deadline < clock_timestamp()
       ) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'event_closed';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.registrations AS r
        WHERE r.user_id = actor_id
          AND r.event_id = p_event_id
    ) THEN
        RAISE EXCEPTION USING ERRCODE = '23505', MESSAGE = 'already_registered';
    END IF;

    SELECT count(*) INTO registered_count
    FROM public.registrations AS r
    WHERE r.event_id = p_event_id;

    IF event_row.capacity IS NOT NULL
       AND registered_count >= event_row.capacity THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'event_full';
    END IF;

    RETURN QUERY
    INSERT INTO public.registrations (user_id, event_id)
    VALUES (actor_id, p_event_id)
    RETURNING *;
END;
$$;

CREATE OR REPLACE FUNCTION public.deregister_from_event(p_registration_id uuid)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    actor_id uuid := auth.uid();
    actor_role text;
    target_event_id uuid;
    removed boolean := false;
BEGIN
    IF actor_id IS NULL THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'authentication_required';
    END IF;

    SELECT u.role INTO actor_role
    FROM public.users AS u
    WHERE u.id = actor_id;

    IF lower(actor_role) IS DISTINCT FROM 'student' THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'student_role_required';
    END IF;

    SELECT r.event_id INTO target_event_id
    FROM public.registrations AS r
    WHERE r.id = p_registration_id
      AND r.user_id = actor_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'registration_not_found';
    END IF;

    PERFORM 1
    FROM public.events AS e
    WHERE e.id = target_event_id
    FOR UPDATE;

    DELETE FROM public.registrations AS r
    WHERE r.id = p_registration_id
      AND r.user_id = actor_id
    RETURNING true INTO removed;

    RETURN COALESCE(removed, false);
END;
$$;

CREATE OR REPLACE FUNCTION public.update_organizer_event(
    p_event_id uuid,
    p_changes jsonb
)
RETURNS SETOF public.events
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    actor_id uuid := auth.uid();
    event_row public.events%ROWTYPE;
    updated_event public.events%ROWTYPE;
    registered_count bigint;
    next_capacity integer;
    next_title text;
    next_status text;
    next_starts_at timestamptz;
    next_ends_at timestamptz;
    next_registration_deadline timestamptz;
BEGIN
    IF actor_id IS NULL OR NOT app_private.is_organizer() THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'organizer_role_required';
    END IF;

    IF p_changes IS NULL
       OR jsonb_typeof(p_changes) <> 'object'
       OR p_changes = '{}'::jsonb THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_event_changes';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM jsonb_object_keys(p_changes) AS changes(key)
        WHERE changes.key <> ALL (ARRAY[
            'title', 'capacity', 'status', 'description', 'category',
            'starts_at', 'ends_at', 'venue', 'registration_deadline', 'banner_url'
        ]::text[])
    ) THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'unsupported_event_field';
    END IF;

    SELECT e.* INTO event_row
    FROM public.events AS e
    WHERE e.id = p_event_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'event_not_found';
    END IF;

    IF event_row.organizer_id <> actor_id THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'event_owner_required';
    END IF;

    SELECT count(*) INTO registered_count
    FROM public.registrations AS r
    WHERE r.event_id = p_event_id;

    next_capacity := event_row.capacity;
    IF p_changes ? 'capacity' THEN
        IF jsonb_typeof(p_changes -> 'capacity') IS DISTINCT FROM 'number' THEN
            RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_capacity';
        END IF;
        next_capacity := (p_changes ->> 'capacity')::integer;
        IF next_capacity < 1 OR next_capacity < registered_count THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'capacity_below_registrations';
        END IF;
    END IF;

    next_title := event_row.title;
    IF p_changes ? 'title' THEN
        next_title := NULLIF(btrim(p_changes ->> 'title'), '');
        IF next_title IS NULL THEN
            RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'title_required';
        END IF;
    END IF;

    next_status := event_row.status;
    IF p_changes ? 'status' THEN
        next_status := p_changes ->> 'status';
        IF next_status IS NULL
           OR next_status NOT IN (
                'draft', 'upcoming', 'published', 'closed', 'completed'
           ) THEN
            RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_event_status';
        END IF;
    END IF;

    next_starts_at := event_row.starts_at;
    IF p_changes ? 'starts_at' THEN
        next_starts_at := NULLIF(p_changes ->> 'starts_at', '')::timestamptz;
    END IF;
    next_ends_at := event_row.ends_at;
    IF p_changes ? 'ends_at' THEN
        next_ends_at := NULLIF(p_changes ->> 'ends_at', '')::timestamptz;
    END IF;
    next_registration_deadline := event_row.registration_deadline;
    IF p_changes ? 'registration_deadline' THEN
        next_registration_deadline :=
            NULLIF(p_changes ->> 'registration_deadline', '')::timestamptz;
    END IF;

    IF next_starts_at IS NOT NULL
       AND next_ends_at IS NOT NULL
       AND next_ends_at <= next_starts_at THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_event_time_range';
    END IF;
    IF next_starts_at IS NOT NULL
       AND next_registration_deadline IS NOT NULL
       AND next_registration_deadline > next_starts_at THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_registration_deadline';
    END IF;

    UPDATE public.events AS e
    SET title = next_title,
        capacity = next_capacity,
        status = next_status,
        description = CASE WHEN p_changes ? 'description'
            THEN p_changes ->> 'description' ELSE e.description END,
        category = CASE WHEN p_changes ? 'category'
            THEN NULLIF(p_changes ->> 'category', '') ELSE e.category END,
        starts_at = next_starts_at,
        ends_at = next_ends_at,
        venue = CASE WHEN p_changes ? 'venue'
            THEN NULLIF(p_changes ->> 'venue', '') ELSE e.venue END,
        registration_deadline = next_registration_deadline,
        banner_url = CASE WHEN p_changes ? 'banner_url'
            THEN NULLIF(p_changes ->> 'banner_url', '') ELSE e.banner_url END
    WHERE e.id = p_event_id
    RETURNING e.* INTO updated_event;

    RETURN NEXT updated_event;
END;
$$;

REVOKE ALL ON FUNCTION public.get_event_registration_counts(uuid[]) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.register_for_event(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.deregister_from_event(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.update_organizer_event(uuid, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.get_event_registration_counts(uuid[]) TO anon, authenticated;
GRANT EXECUTE ON FUNCTION public.register_for_event(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.deregister_from_event(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.update_organizer_event(uuid, jsonb) TO authenticated;

COMMIT;
