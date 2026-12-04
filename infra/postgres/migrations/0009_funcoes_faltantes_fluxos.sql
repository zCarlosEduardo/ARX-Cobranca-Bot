-- =====================================================================
-- 0009 - Funcoes chamadas pelos workflows 07 e 11 que nao existiam em 0001-0008.
--   log_ticket_event   : grava diagnostico (ex.: consulta ao SGA) em ticket_events sem dado pessoal.
--                        O CHECK de ticket_events.type nao aceita 'sga_lookup', entao entra como 'note'
--                        e o tipo original vai em detail.kind.
--   purge_message_text : LGPD, apaga o texto/legenda de mensagens ja tratadas e antigas (padrao 90 dias).
--   purge_lookup_values: LGPD, limpa o resultado da consulta ao SGA (CPF/placa) de tickets encerrados.
-- =====================================================================
BEGIN;

CREATE OR REPLACE FUNCTION log_ticket_event(p_company bigint, p_ticket bigint, p_kind text, p_detail jsonb DEFAULT '{}'::jsonb)
RETURNS void LANGUAGE sql AS $$
  INSERT INTO ticket_events (company_id, ticket_id, type, author, detail)
  SELECT p_company, p_ticket, 'note', 'system', COALESCE(p_detail, '{}'::jsonb) || jsonb_build_object('kind', p_kind)
  WHERE EXISTS (SELECT 1 FROM tickets WHERE id = p_ticket AND company_id = p_company);
$$;

CREATE OR REPLACE FUNCTION purge_message_text(p_limit integer DEFAULT 10000, p_days integer DEFAULT 90)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE n integer;
BEGIN
  UPDATE messages SET text = NULL, caption = NULL
   WHERE id IN (SELECT id FROM messages
                 WHERE handled_at IS NOT NULL
                   AND (text IS NOT NULL OR caption IS NOT NULL)
                   AND created_at < now() - make_interval(days => p_days)
                 LIMIT p_limit);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

CREATE OR REPLACE FUNCTION purge_lookup_values(p_limit integer DEFAULT 10000, p_days integer DEFAULT 90)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE n integer;
BEGIN
  UPDATE tickets SET sga_lookup = NULL
   WHERE id IN (SELECT id FROM tickets
                 WHERE sga_lookup IS NOT NULL AND closed_at < now() - make_interval(days => p_days)
                 LIMIT p_limit);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

GRANT EXECUTE ON FUNCTION log_ticket_event(bigint,bigint,text,jsonb), purge_message_text(integer,integer), purge_lookup_values(integer,integer) TO bot_app;
INSERT INTO schema_migrations (version, description) VALUES ('0009', 'funcoes dos fluxos 07 e 11') ON CONFLICT DO NOTHING;
COMMIT;
