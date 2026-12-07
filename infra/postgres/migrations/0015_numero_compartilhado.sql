-- =====================================================================
-- 0015_numero_compartilhado.sql - Um número de WhatsApp (instância da Evolution) pode atender várias empresas.
--
-- Antes: companies.instance era UNIQUE e o fluxo 01 achava a empresa só pela instância.
-- Agora: várias empresas podem ter a mesma instância; a empresa da mensagem sai do GRUPO (wa_groups)
-- cadastrado numa das empresas daquela instância (no 1:1, do número liberado em wa_groups kind='direct').
-- O envio não muda: cada fluxo lê c.instance da empresa do lote/ticket, que é a instância compartilhada.
-- Regra: um mesmo grupo (ou número 1:1) não pode estar ativo em duas empresas da mesma instância
-- (trigger abaixo), senão não daria para saber de quem é a mensagem.
-- =====================================================================
BEGIN;

ALTER TABLE companies DROP CONSTRAINT IF EXISTS companies_instance_key;
CREATE INDEX IF NOT EXISTS ix_companies_instance ON companies (instance) WHERE active;
COMMENT ON COLUMN companies.instance IS 'Instância da Evolution (número de WhatsApp). Pode ser a mesma em várias empresas: a empresa da mensagem sai do grupo.';

-- Slug da empresa dona da mensagem: pela instância e, se ela atende várias empresas, pelo grupo/número.
CREATE OR REPLACE FUNCTION resolve_company_slug(p_instance text, p_chat text, p_alt text DEFAULT NULL)
RETURNS text LANGUAGE sql STABLE AS $$
  WITH cs AS (SELECT c.id, c.slug FROM companies c WHERE c.instance = p_instance AND c.active),
  cand AS (SELECT DISTINCT CASE WHEN v ~ '^[0-9]+$' THEN v || '@s.whatsapp.net' ELSE v END AS jid
             FROM unnest(ARRAY[nullif(btrim(p_chat), ''), nullif(btrim(p_alt), '')]) v WHERE v IS NOT NULL)
  SELECT CASE WHEN (SELECT count(*) FROM cs) = 1 THEN (SELECT slug FROM cs)
         ELSE (SELECT cs.slug FROM cs JOIN wa_groups g ON g.company_id = cs.id AND g.active
                WHERE (g.kind = 'group' AND g.group_jid = p_chat)
                   OR (g.kind = 'direct' AND (g.group_jid IN (SELECT jid FROM cand) OR g.alt_jid IN (SELECT jid FROM cand)))
                ORDER BY cs.id LIMIT 1) END;
$$;

-- Um grupo/número ativo não pode pertencer a duas empresas que usam a mesma instância.
CREATE OR REPLACE FUNCTION wa_groups_unico_por_instancia() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_outra text;
BEGIN
  IF NOT NEW.active THEN RETURN NEW; END IF;
  SELECT c2.name INTO v_outra
    FROM companies c1
    JOIN companies c2 ON c2.instance = c1.instance AND c2.id <> c1.id AND c2.active
    JOIN wa_groups g ON g.company_id = c2.id AND g.active
                    AND (g.group_jid = NEW.group_jid OR (NEW.alt_jid IS NOT NULL AND g.alt_jid = NEW.alt_jid))
   WHERE c1.id = NEW.company_id
   LIMIT 1;
  IF v_outra IS NOT NULL THEN
    RAISE EXCEPTION 'o grupo/número % já está ativo na empresa % (mesmo número de WhatsApp)', NEW.group_jid, v_outra
      USING ERRCODE = 'unique_violation';
  END IF;
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS trg_wa_groups_unico_por_instancia ON wa_groups;
CREATE TRIGGER trg_wa_groups_unico_por_instancia BEFORE INSERT OR UPDATE OF group_jid, alt_jid, active, company_id ON wa_groups
  FOR EACH ROW EXECUTE FUNCTION wa_groups_unico_por_instancia();

INSERT INTO schema_migrations (version, description)
VALUES ('0015', 'número de WhatsApp compartilhado entre empresas: instance sem UNIQUE, resolve_company_slug, trigger de grupo único por instância')
ON CONFLICT DO NOTHING;
COMMIT;

-- UNDO: DROP TRIGGER trg_wa_groups_unico_por_instancia ON wa_groups; DROP FUNCTION wa_groups_unico_por_instancia(), resolve_company_slug(text, text, text);
--       DROP INDEX ix_companies_instance; ALTER TABLE companies ADD CONSTRAINT companies_instance_key UNIQUE (instance);  (só se não houver instância repetida)
