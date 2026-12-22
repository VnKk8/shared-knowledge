-- The tables of the shared knowledge. Explained in docs/DESIGN.md.
-- Applied once by "python -m knowledge.admin init". Later changes come as 002.sql and so on, never in here.
-- Refusals have codes of their own, the service turns them into an answer: KN403, KN404, KN409, KN422.

CREATE SCHEMA mem0 AUTHORIZATION mem0;       -- Mem0 keeps the sentence once more, with its numbers for the search by meaning. Everything else is here
CREATE EXTENSION IF NOT EXISTS vector SCHEMA mem0;

CREATE TABLE settings (name text PRIMARY KEY, value text NOT NULL);  -- which embedding model Mem0 was filled with
CREATE TABLE teams (id text PRIMARY KEY, name text NOT NULL);
CREATE TABLE clients (
  id text PRIMARY KEY, name text NOT NULL, key_hash text NOT NULL UNIQUE,
  may_remove boolean NOT NULL DEFAULT false,  -- only for a key that people use, never for an agent: removes, brings back, replaces, dismisses an objection
  may_check boolean NOT NULL DEFAULT false);  -- compares the quoted words with what the tool really showed. An agent cannot claim that by itself
CREATE TABLE client_teams (client_id text REFERENCES clients, team_id text REFERENCES teams, PRIMARY KEY (client_id, team_id));  -- a bot speaks for one team, Hive for many
INSERT INTO clients (id, name, key_hash) VALUES ('sync', 'The service itself, it brings Mem0 up to date', 'no key fits');

-- The words of a text. Once as they are and once taken apart, so "NullPointerException" finds "java.lang.NullPointerException".
CREATE TEXT SEARCH DICTIONARY plain (TEMPLATE = simple, STOPWORDS = english);
CREATE TEXT SEARCH CONFIGURATION words (COPY = simple);
ALTER TEXT SEARCH CONFIGURATION words ALTER MAPPING FOR asciiword, asciihword, hword_asciipart, word, hword, hword_part WITH plain;
CREATE FUNCTION words_of(t text) RETURNS tsvector LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, public AS $$
  SELECT to_tsvector('public.words', t || ' ' || regexp_replace(t, '[^[:alnum:]]+', ' ', 'g')) $$;

-- The same sentence has the same wording: capitals, spaces and the full stop at the end do not matter.
CREATE FUNCTION wording_of(t text, applies_to jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog AS $$
  SELECT md5(lower(rtrim(regexp_replace(t, '\s+', ' ', 'g'), ' .!')) || applies_to::text) $$;

CREATE TABLE entries (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind text NOT NULL CHECK (kind IN ('part','behaviour','change','solved','bug','question')),
  text text NOT NULL CHECK (length(text) BETWEEN 10 AND 900),
  about text NOT NULL CHECK (length(about) BETWEEN 3 AND 200),  -- the same for every team: 'screen:/checkout', 'call:POST /api/orders', 'error:ORDERS_633'
  team_id text NOT NULL REFERENCES teams,    -- who says so
  applies_to jsonb NOT NULL DEFAULT '{}',    -- only for this brand, country, role ...
  visible_to text[],                         -- empty: everybody. Cannot be changed later: the change log would show what was limited before
  check_after timestamptz,                   -- then it is shown as "check again", it does not disappear
  replaced_by bigint REFERENCES entries,
  removed_at timestamptz, removed_why text,
  created_by text NOT NULL REFERENCES clients,
  created_at timestamptz NOT NULL DEFAULT now(),
  -- worked out by the database from the proofs, no client can set them
  trust text NOT NULL DEFAULT 'stated' CHECK (trust IN ('stated','read','seen','proven')),
  doubtful boolean NOT NULL DEFAULT false,
  confirmed_at timestamptz,
  state text GENERATED ALWAYS AS (CASE WHEN removed_at IS NOT NULL THEN 'removed' WHEN replaced_by IS NOT NULL THEN 'replaced' WHEN doubtful THEN 'doubtful' ELSE 'valid' END) STORED,
  wording text GENERATED ALWAYS AS (wording_of(text, applies_to)) STORED,
  words tsvector GENERATED ALWAYS AS (words_of(text || ' ' || about)) STORED,
  -- what is still to do
  memory_id uuid UNIQUE, memory_wording text,  -- the copy in Mem0; another wording than ours: bring it up to date
  CHECK (kind <> 'change' OR check_after IS NOT NULL),
  CHECK ((removed_at IS NULL) = (removed_why IS NULL)), CHECK (replaced_by <> id));
CREATE UNIQUE INDEX one_living ON entries (team_id, kind, about, wording) WHERE removed_at IS NULL AND replaced_by IS NULL;
CREATE INDEX ON entries (about); CREATE INDEX ON entries USING gin (words); CREATE INDEX ON entries (replaced_by);
CREATE INDEX to_index ON entries (team_id, id) WHERE memory_wording IS DISTINCT FROM wording;

CREATE TABLE sightings (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  entry_id bigint NOT NULL REFERENCES entries ON DELETE CASCADE, team_id text NOT NULL REFERENCES teams,
  client_id text NOT NULL REFERENCES clients DEFAULT current_setting('app.client', true),  -- whose key it was, filled in by the database
  wording text NOT NULL DEFAULT '',          -- which wording it was made for. Another one now: refused. Empty: the present one
  result text NOT NULL CHECK (result IN ('confirmed','contradicted','dismissed')),  -- dismissed: an objection that a person did not accept
  proof text NOT NULL CHECK (proof IN ('page','journey','code','test','ticket','document','person','entry')),
  link text NOT NULL CHECK (length(link) BETWEEN 1 AND 1000),  -- the page, the file, the ticket, 'entry:17'. Never the number of a run: every night would be a new proof
  quote text CHECK (length(quote) <= 300),   -- the exact words there
  checked boolean NOT NULL DEFAULT false,    -- the quote was compared with what the tool really showed, not only claimed by the agent
  visible_to text[],                         -- a page that not everybody may read
  version text, environment text,            -- the commit or release, the test environment
  first_at timestamptz NOT NULL DEFAULT now(), seen_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (entry_id, team_id, client_id, proof, link, wording, checked));  -- seen again: the same row gets a new date. Nobody can take back what another key said, and a claim never touches what was checked
CREATE INDEX ON sightings (link);

CREATE TABLE changes (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, entry_id bigint NOT NULL REFERENCES entries ON DELETE CASCADE, client_id text NOT NULL, at timestamptz NOT NULL DEFAULT now(), before jsonb NOT NULL, after jsonb NOT NULL);
CREATE INDEX ON changes (entry_id);
-- What was asked and what was found. Shows whether it helps anybody, and what nobody has written down yet.
CREATE TABLE searches (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), client_id text NOT NULL DEFAULT current_setting('app.client'), team_id text NOT NULL DEFAULT current_setting('app.team'),
  question text NOT NULL, found bigint[] NOT NULL, by_meaning boolean NOT NULL);

-- Who is asking. The service calls enter() at the start of every transaction. Without it every query fails.
CREATE FUNCTION enter(client text, team text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.client_teams c WHERE c.client_id = client AND c.team_id = team) THEN RAISE EXCEPTION 'this key does not speak for this team' USING ERRCODE = 'KN403'; END IF;
  PERFORM set_config('app.client', client, true), set_config('app.team', team, true);
END $$;
CREATE FUNCTION team() RETURNS text LANGUAGE plpgsql STABLE AS $$
DECLARE t text := current_setting('app.team', true);
BEGIN IF coalesce(t, '') = '' THEN RAISE EXCEPTION 'no team: call enter() first'; END IF; RETURN t; END $$;
-- The administrator does not come through the service and may do everything.
CREATE FUNCTION may(what text) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, public AS $$
  SELECT session_user <> 'service' OR EXISTS (SELECT 1 FROM public.clients c WHERE c.id = current_setting('app.client', true) AND CASE what WHEN 'remove' THEN c.may_remove WHEN 'check' THEN c.may_check END) $$;
-- Does everybody who sees the old one see the new one as well?
CREATE FUNCTION covers(new_visible_to text[], new_team text, old public.entries) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT new_visible_to IS NULL OR (old.visible_to IS NOT NULL AND (old.visible_to || old.team_id) <@ (new_visible_to || new_team)) $$;
-- Takes an entry for writing, one session after the other. A hidden one is answered like one that does not exist.
CREATE FUNCTION take(entry bigint) RETURNS public.entries LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
DECLARE e public.entries;
BEGIN
  SELECT * INTO e FROM public.entries x WHERE x.id = entry FOR NO KEY UPDATE;
  IF e.id IS NULL OR NOT (e.visible_to IS NULL OR e.team_id = public.team() OR public.team() = ANY (e.visible_to)) THEN RAISE EXCEPTION 'there is no such entry' USING ERRCODE = 'KN404'; END IF;
  RETURN e;
END $$;

-- How sure, and is there an open objection? Only proofs of the present wording count.
CREATE FUNCTION weigh(e bigint) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
  PERFORM 1 FROM public.entries x WHERE x.id = e FOR NO KEY UPDATE;  -- first wait, then count: otherwise a proof of another session is missed
  UPDATE public.entries x SET doubtful = w.objection, confirmed_at = w.last, trust = CASE
      WHEN x.kind = 'solved' THEN CASE WHEN w.repairs > 1 THEN 'proven' ELSE 'stated' END  -- one green test can be luck
      WHEN w.repairs > 0 THEN 'proven' WHEN w.seen THEN 'seen' WHEN w.read THEN 'read' ELSE 'stated' END
  FROM (SELECT coalesce(bool_or(s.result = 'contradicted'), false) objection, max(s.seen_at) FILTER (WHERE s.result = 'confirmed') last,
      count(DISTINCT s.link) FILTER (WHERE s.result = 'confirmed' AND s.checked AND s.proof = 'test') repairs,
      coalesce(bool_or(s.result = 'confirmed' AND s.checked AND s.proof IN ('page','journey')), false) seen, coalesce(bool_or(s.result = 'confirmed' AND s.checked AND s.proof = 'code'), false) read
    FROM public.sightings s JOIN public.entries i ON i.id = s.entry_id AND i.wording = s.wording WHERE i.id = e) w
  WHERE x.id = e;
END $$;

CREATE FUNCTION before_sighting() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE e public.entries := public.take(NEW.entry_id); by_entry public.entries;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF e.state NOT IN ('valid','doubtful') THEN RAISE EXCEPTION 'this entry was %', e.state USING ERRCODE = 'KN409'; END IF;
    IF NEW.wording NOT IN ('', e.wording) THEN RAISE EXCEPTION 'somebody changed this entry meanwhile, read it again' USING ERRCODE = 'KN409'; END IF;
    NEW.wording := e.wording;
  END IF;
  IF NEW.checked AND NEW.result <> 'dismissed' AND NOT public.may('check') THEN RAISE EXCEPTION 'this key may not say that the quote was compared' USING ERRCODE = 'KN403'; END IF;
  IF NEW.result = 'contradicted' AND NOT public.covers(NEW.visible_to, NEW.team_id, e) THEN RAISE EXCEPTION 'this objection is limited: not everybody who sees entry % could read why it is doubtful', e.id USING ERRCODE = 'KN409'; END IF;
  IF NEW.proof = 'entry' AND NEW.result = 'confirmed' THEN RAISE EXCEPTION 'an entry can be used only to object to another one, it proves nothing' USING ERRCODE = 'KN422'; END IF;
  IF NEW.proof = 'entry' AND NEW.result <> 'dismissed' THEN
    SELECT * INTO by_entry FROM public.entries x WHERE x.id = substring(NEW.link FROM '^entry:([0-9]{1,18})$')::bigint FOR SHARE;  -- it cannot go away before this objection is counted
    IF by_entry.id IS NULL OR by_entry.id = e.id OR by_entry.team_id <> NEW.team_id OR by_entry.state NOT IN ('valid','doubtful') THEN RAISE EXCEPTION 'the link has to name another living entry of your team, like entry:17' USING ERRCODE = 'KN422'; END IF;
    IF NOT public.covers(by_entry.visible_to, by_entry.team_id, e) THEN RAISE EXCEPTION 'entry % is limited: not everybody who sees entry % could read why', by_entry.id, e.id USING ERRCODE = 'KN409'; END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER before_sighting BEFORE INSERT OR UPDATE ON sightings FOR EACH ROW EXECUTE FUNCTION before_sighting();
CREATE FUNCTION after_sighting() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$ BEGIN PERFORM public.weigh(NEW.entry_id); RETURN NULL; END $$;
CREATE TRIGGER after_sighting AFTER INSERT OR UPDATE ON sightings FOR EACH ROW EXECUTE FUNCTION after_sighting();

-- Nothing is saved or reworded without a proof. Looked at when the transaction ends.
CREATE FUNCTION needs_proof() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.entries e JOIN public.sightings s ON s.entry_id = e.id AND s.wording = e.wording AND s.result = 'confirmed' WHERE e.id = NEW.id)
    AND EXISTS (SELECT 1 FROM public.entries e WHERE e.id = NEW.id) THEN RAISE EXCEPTION 'entry % has no proof for this wording', NEW.id USING ERRCODE = 'KN422'; END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER needs_proof AFTER INSERT OR UPDATE OF text, applies_to ON entries DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION needs_proof();

-- An entry that is gone has nothing to say any more: its objections go, and a question that it answered is open again.
CREATE FUNCTION gone(entry bigint) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE other bigint;
BEGIN
  FOR other IN DELETE FROM public.sightings WHERE proof = 'entry' AND link = 'entry:' || entry AND result = 'contradicted' RETURNING entry_id LOOP PERFORM public.weigh(other); END LOOP;
  UPDATE public.entries q SET replaced_by = NULL WHERE q.replaced_by = entry AND q.kind = 'question' AND q.removed_at IS NULL
    AND NOT EXISTS (SELECT 1 FROM public.entries t WHERE t.team_id = q.team_id AND t.kind = q.kind AND t.about = q.about AND t.wording = q.wording AND t.removed_at IS NULL
      AND (t.replaced_by IS NULL OR t.replaced_by = entry AND t.id > q.id));  -- the same question twice: only the newer one opens
END $$;

-- Who changed what. Written by the database itself, so nobody can forget it.
CREATE FUNCTION on_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  skip text[] := '{words,wording,state,trust,doubtful,confirmed_at,memory_id,memory_wording}'; o jsonb := to_jsonb(OLD) - skip; n jsonb := to_jsonb(NEW) - skip;
  who text := coalesce(nullif(current_setting('app.client', true), ''), 'the administrator');
BEGIN
  IF o = n THEN RETURN NULL; END IF;
  IF ((NEW.removed_at IS NULL) <> (OLD.removed_at IS NULL) OR (NEW.replaced_by IS DISTINCT FROM OLD.replaced_by AND OLD.kind <> 'question')) AND NOT public.may('remove') THEN
    RAISE EXCEPTION 'this key may not remove, replace or bring back entries, only object to them' USING ERRCODE = 'KN403'; END IF;
  INSERT INTO public.changes (entry_id, client_id, before, after) SELECT NEW.id, who, jsonb_object_agg(key, value), jsonb_object_agg(key, n -> key) FROM jsonb_each(o) WHERE value IS DISTINCT FROM n -> key;
  IF OLD.wording <> NEW.wording THEN PERFORM public.weigh(NEW.id); END IF;
  IF OLD.removed_at IS NULL AND NEW.removed_at IS NOT NULL THEN PERFORM public.gone(NEW.id); END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER on_change AFTER UPDATE ON entries FOR EACH ROW EXECUTE FUNCTION on_change();

-- The old entry points to the new one and is not found any more. For an open question any team may do that: it is the answer.
CREATE FUNCTION replace_entry(entry bigint, by_entry bigint) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE o public.entries; n public.entries;
BEGIN
  IF by_entry < entry THEN n := public.take(by_entry); o := public.take(entry); ELSE o := public.take(entry); n := public.take(by_entry); END IF;  -- always in the same order, so two sessions cannot block each other
  IF o.kind <> 'question' AND (o.team_id <> public.team() OR NOT public.may('remove')) THEN RAISE EXCEPTION 'only a person of the team may replace this entry' USING ERRCODE = 'KN403'; END IF;
  IF o.state NOT IN ('valid','doubtful') THEN RAISE EXCEPTION 'this entry was %', o.state USING ERRCODE = 'KN409'; END IF;
  IF n.id = o.id OR n.kind = 'question' OR n.state <> 'valid' THEN RAISE EXCEPTION 'what takes its place has to be another entry that is valid and not a question' USING ERRCODE = 'KN422'; END IF;
  IF NOT public.covers(n.visible_to, n.team_id, o) THEN RAISE EXCEPTION 'entry % is limited: not everybody who sees entry % could read it', n.id, o.id USING ERRCODE = 'KN409'; END IF;
  UPDATE public.entries SET replaced_by = n.id WHERE id = o.id;
END $$;
CREATE FUNCTION restore_entry(entry bigint) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE e public.entries := public.take(entry);
BEGIN
  IF e.team_id <> public.team() THEN RAISE EXCEPTION 'only its own team may bring an entry back' USING ERRCODE = 'KN403'; END IF;
  IF e.state IN ('valid','doubtful') THEN RAISE EXCEPTION 'this entry is not gone' USING ERRCODE = 'KN409'; END IF;
  UPDATE public.entries SET removed_at = NULL, removed_why = NULL, replaced_by = NULL WHERE id = entry;
EXCEPTION WHEN unique_violation THEN RAISE EXCEPTION 'the same sentence lives already in another entry' USING ERRCODE = 'KN409';
END $$;
-- A person of the team that owns the entry does not accept the objections. Only those that the person has read, not one that came a moment ago.
CREATE FUNCTION settle(entry bigint, read_wording text, read_at timestamptz) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE e public.entries := public.take(entry); many int;
BEGIN
  IF NOT public.may('remove') OR e.team_id <> public.team() THEN RAISE EXCEPTION 'only a person of the team that owns the entry may dismiss an objection' USING ERRCODE = 'KN403'; END IF;
  IF e.wording <> read_wording THEN RAISE EXCEPTION 'somebody changed this entry meanwhile, read it again' USING ERRCODE = 'KN409'; END IF;
  UPDATE public.sightings SET result = 'dismissed' WHERE entry_id = entry AND wording = e.wording AND result = 'contradicted' AND seen_at <= read_at;
  GET DIAGNOSTICS many = ROW_COUNT;
  IF many = 0 THEN RAISE EXCEPTION 'there is no open objection that you have read' USING ERRCODE = 'KN409'; END IF;
  INSERT INTO public.changes (entry_id, client_id, before, after) VALUES (entry, current_setting('app.client'), jsonb_build_object('objections', many), jsonb_build_object('dismissed', many));
END $$;

-- The search by words. Rare words count more: an error code says more than "the page shows".
-- PostgreSQL does not use the index of the words behind row level security, so the rights are applied right here.
-- A word in more than 5,000 entries says nothing and would take most of the time, so it is left out, unless there is no other.
CREATE FUNCTION by_words(question text, many int) RETURNS TABLE (id bigint, share real) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  WITH me AS MATERIALIZED (SELECT public.team() t),
  asked AS MATERIALIZED (SELECT lexeme, ('''' || replace(replace(lexeme, '\', '\\'), '''', '''''') || '''')::tsquery q FROM unnest(public.words_of(question))),
  hits AS MATERIALIZED (SELECT a.lexeme, h.id, h.size FROM me CROSS JOIN asked a CROSS JOIN LATERAL (SELECT e.id, length(e.text) size FROM public.entries e WHERE e.words @@ a.q
    AND e.removed_at IS NULL AND e.replaced_by IS NULL AND (e.visible_to IS NULL OR e.team_id = me.t OR me.t = ANY (e.visible_to)) LIMIT 5001) h),
  counted AS MATERIALIZED (SELECT a.lexeme, count(h.id) n FROM asked a LEFT JOIN hits h USING (lexeme) GROUP BY a.lexeme),
  -- The size of the whole table is an estimate of PostgreSQL. A small one is counted, only what this team sees.
  living AS MATERIALIZED (SELECT CASE WHEN c.reltuples > 10000 THEN c.reltuples ELSE (SELECT count(*) FROM me JOIN public.entries e ON e.removed_at IS NULL AND e.replaced_by IS NULL
    AND (e.visible_to IS NULL OR e.team_id = me.t OR me.t = ANY (e.visible_to))) END n FROM pg_class c WHERE c.oid = 'public.entries'::regclass),
  weight AS MATERIALIZED (SELECT c.lexeme, ln(1 + l.n / greatest(c.n, 1)) w FROM counted c CROSS JOIN living l WHERE c.n <= 5000 OR NOT EXISTS (SELECT 1 FROM counted r WHERE r.n BETWEEN 1 AND 5000))
  SELECT h.id, (sum(w.w) / (SELECT sum(w) FROM weight))::real FROM hits h JOIN weight w USING (lexeme)
  GROUP BY h.id, h.size ORDER BY sum(w.w) / ln(100 + h.size) DESC, h.id DESC LIMIT many $$;

-- Really delete, for passwords and personal data. Not for the service. Also what a crash may have left in Mem0 without our knowing.
CREATE FUNCTION forget(entry bigint) RETURNS boolean LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
DECLARE t regclass;
BEGIN
  PERFORM pg_advisory_xact_lock(7201);  -- the worker is not in the middle of sending it to Mem0
  FOR t IN SELECT c.oid FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'payload' WHERE c.relnamespace = 'mem0'::regnamespace AND c.relkind = 'r' LOOP
    EXECUTE format('DELETE FROM %s WHERE payload ->> ''entry'' = $1', t) USING entry::text;
  END LOOP;
  PERFORM public.gone(entry);
  UPDATE public.entries SET replaced_by = NULL, removed_at = now(), removed_why = 'what replaced it was deleted' WHERE replaced_by = entry;
  DELETE FROM public.entries WHERE id = entry;
  RETURN FOUND;
END $$;

-- Rights
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;
GRANT EXECUTE ON FUNCTION enter(text, text), team(), may(text), words_of(text), wording_of(text, jsonb), replace_entry(bigint, bigint), restore_entry(bigint), settle(bigint, text, timestamptz), by_words(text, int) TO service;
GRANT SELECT ON settings, teams, clients, client_teams, entries, sightings, changes TO service;
GRANT INSERT (kind, text, about, team_id, applies_to, visible_to, check_after, created_by) ON entries TO service;
GRANT UPDATE (text, applies_to, check_after, removed_at, removed_why, memory_id, memory_wording) ON entries TO service;  -- never the team, who sees it, or how sure
GRANT INSERT (entry_id, team_id, wording, result, proof, link, quote, checked, visible_to, version, environment) ON sightings TO service;
GRANT UPDATE (result, quote, checked, visible_to, version, environment, seen_at) ON sightings TO service;
GRANT INSERT (question, found, by_meaning) ON searches TO service;
ALTER TABLE entries ENABLE ROW LEVEL SECURITY; ALTER TABLE sightings ENABLE ROW LEVEL SECURITY; ALTER TABLE changes ENABLE ROW LEVEL SECURITY;
CREATE POLICY see ON entries FOR SELECT TO service USING ((SELECT team()) IS NOT NULL AND (visible_to IS NULL OR team_id = (SELECT team()) OR (SELECT team()) = ANY (visible_to)));
CREATE POLICY add ON entries FOR INSERT TO service WITH CHECK (team_id = (SELECT team()));
CREATE POLICY edit ON entries FOR UPDATE TO service USING (team_id = (SELECT team())) WITH CHECK (team_id = (SELECT team()));
-- What belongs to an entry is visible only with the entry.
CREATE POLICY see ON sightings FOR SELECT TO service USING ((SELECT team()) IS NOT NULL AND (visible_to IS NULL OR team_id = (SELECT team()) OR (SELECT team()) = ANY (visible_to)) AND EXISTS (SELECT 1 FROM entries e WHERE e.id = entry_id));
CREATE POLICY add ON sightings FOR INSERT TO service WITH CHECK (team_id = (SELECT team()));
CREATE POLICY again ON sightings FOR UPDATE TO service USING (team_id = (SELECT team()) AND client_id = current_setting('app.client')) WITH CHECK (team_id = (SELECT team()));
CREATE POLICY see ON changes FOR SELECT TO service USING ((SELECT team()) IS NOT NULL AND EXISTS (SELECT 1 FROM entries e WHERE e.id = entry_id));
