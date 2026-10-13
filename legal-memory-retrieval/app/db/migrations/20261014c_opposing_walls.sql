-- Opposing-team walls (plan 23, pile 1). Additive and safe to re-run.
--
-- A standing rule with two sides. Each side is a set of clients and matters. Whoever has worked on one side
-- is screened from every matter of the other, including matters opened later and people who join later.
-- The screens are ordinary rows in matter_screens, so everything that honours a screen honours the wall.

CREATE TABLE IF NOT EXISTS opposing_walls (
    wall_id          TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    reason           TEXT NOT NULL,
    label_a          TEXT NOT NULL DEFAULT 'Side A',
    label_b          TEXT NOT NULL DEFAULT 'Side B',
    created_by       TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    end_requested_by TEXT,
    end_requested_at TIMESTAMPTZ,
    end_reason       TEXT,
    ended_by         TEXT,
    ended_at         TIMESTAMPTZ
);

-- What is on each side. A client or matter is on one side of a wall only.
CREATE TABLE IF NOT EXISTS opposing_wall_sides (
    wall_id  TEXT NOT NULL REFERENCES opposing_walls (wall_id) ON DELETE CASCADE,
    side     TEXT NOT NULL CHECK (side IN ('a', 'b')),
    scope    TEXT NOT NULL CHECK (scope IN ('client', 'matter')),
    scope_id TEXT NOT NULL,
    added_by TEXT,
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (wall_id, scope, scope_id)
);
CREATE INDEX IF NOT EXISTS idx_opposing_wall_sides_scope ON opposing_wall_sides (scope, scope_id);

-- A person placed on a side by name: someone who has worked on both and must now keep to one, or someone
-- who brings the conflict with them (a lawyer who acted for the other side at a previous firm).
CREATE TABLE IF NOT EXISTS opposing_wall_people (
    wall_id   TEXT NOT NULL REFERENCES opposing_walls (wall_id) ON DELETE CASCADE,
    member_id TEXT NOT NULL REFERENCES members (member_id) ON DELETE CASCADE,
    side      TEXT NOT NULL CHECK (side IN ('a', 'b')),
    reason    TEXT NOT NULL DEFAULT '',
    added_by  TEXT,
    added_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (wall_id, member_id)
);

-- A matter screen that exists because of an opposing-team wall (it goes when the wall ends, not on its own).
ALTER TABLE matter_screens ADD COLUMN IF NOT EXISTS via_wall TEXT;
CREATE INDEX IF NOT EXISTS idx_matter_screens_via_wall ON matter_screens (via_wall) WHERE via_wall IS NOT NULL;

-- The matters on each side of a wall.
CREATE OR REPLACE FUNCTION opposing_wall_matters(p_wall TEXT) RETURNS TABLE (side TEXT, matter_id TEXT) AS $$
    SELECT DISTINCT s.side, m.matter_id
    FROM opposing_wall_sides s
    JOIN matters m ON (s.scope = 'matter' AND m.matter_id = s.scope_id) OR (s.scope = 'client' AND m.client_id = s.scope_id)
    WHERE s.wall_id = p_wall
$$ LANGUAGE sql STABLE;

-- The people on each side: placed there by name, or staffed on (now or in the past) or granted access to one
-- of the side's matters. A person placed by name is on that side only.
CREATE OR REPLACE FUNCTION opposing_wall_members(p_wall TEXT) RETURNS TABLE (side TEXT, member_id TEXT) AS $$
    SELECT p.side, p.member_id FROM opposing_wall_people p WHERE p.wall_id = p_wall
    UNION
    SELECT DISTINCT sm.side, x.member_id
    FROM opposing_wall_matters(p_wall) sm
    JOIN (SELECT mm.matter_id, mm.member_id FROM matter_members mm
          UNION
          SELECT g.matter_id, g.principal_id FROM matter_grants g WHERE g.principal_type = 'member') x ON x.matter_id = sm.matter_id
    WHERE NOT EXISTS (SELECT 1 FROM opposing_wall_people p WHERE p.wall_id = p_wall AND p.member_id = x.member_id)
$$ LANGUAGE sql STABLE;

-- Put up whatever screens the wall calls for and are not there yet. Never takes one down.
CREATE OR REPLACE FUNCTION opposing_wall_sync(p_wall TEXT) RETURNS INTEGER AS $$
DECLARE
    added INTEGER;
BEGIN
    WITH put AS (
        INSERT INTO matter_screens (matter_id, member_id, reason, created_by, via_wall)
        SELECT sm.matter_id, p.member_id, left('Opposing teams: ' || w.name, 500), w.created_by, w.wall_id
        FROM opposing_walls w
        JOIN opposing_wall_members(p_wall) p ON true
        JOIN opposing_wall_matters(p_wall) sm ON sm.side <> p.side
        JOIN members mb ON mb.member_id = p.member_id
        WHERE w.wall_id = p_wall AND w.ended_at IS NULL
        ON CONFLICT (matter_id, member_id) DO NOTHING
        RETURNING 1)
    SELECT count(*) INTO added FROM put;
    RETURN added;
END;
$$ LANGUAGE plpgsql;

-- Someone joins a matter, is granted access to one, or a matter opens (or moves client): the walls that
-- matter stands behind are brought up to date. Done here so that every way of staffing a matter is covered.
CREATE OR REPLACE FUNCTION trg_opposing_walls() RETURNS trigger AS $$
DECLARE
    w TEXT;
BEGIN
    FOR w IN
        SELECT DISTINCT s.wall_id
        FROM opposing_wall_sides s
        JOIN opposing_walls ow ON ow.wall_id = s.wall_id AND ow.ended_at IS NULL
        JOIN matters m ON m.matter_id = NEW.matter_id
        WHERE (s.scope = 'matter' AND s.scope_id = m.matter_id) OR (s.scope = 'client' AND s.scope_id = m.client_id)
    LOOP
        PERFORM opposing_wall_sync(w);
    END LOOP;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_opposing_walls_members ON matter_members;
CREATE TRIGGER trg_opposing_walls_members AFTER INSERT ON matter_members
    FOR EACH ROW EXECUTE FUNCTION trg_opposing_walls();
DROP TRIGGER IF EXISTS trg_opposing_walls_grants ON matter_grants;
CREATE TRIGGER trg_opposing_walls_grants AFTER INSERT ON matter_grants
    FOR EACH ROW WHEN (NEW.principal_type = 'member') EXECUTE FUNCTION trg_opposing_walls();
DROP TRIGGER IF EXISTS trg_opposing_walls_matters ON matters;
CREATE TRIGGER trg_opposing_walls_matters AFTER INSERT OR UPDATE OF client_id ON matters
    FOR EACH ROW EXECUTE FUNCTION trg_opposing_walls();
