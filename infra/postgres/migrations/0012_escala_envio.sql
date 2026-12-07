-- 0012 - Escala para 100+ grupos por numero de WhatsApp.
--  1. reserve_outbox com orcamento por empresa (numero):
--       * no maximo p_per_company mensagens em envio ao mesmo tempo (conta as ja reservadas por outras rodadas);
--       * no maximo p_per_minute mensagens por janela de 60 s (enviadas + reservadas).
--     Uma trava (advisory lock) serializa a reserva: rodadas sobrepostas do fluxo 05 nao estouram o limite.
--     Continua: uma mensagem por destino por vez (ordem no grupo) e SKIP LOCKED.
--  2. Tipo 'human_card' no outbox (o card para a equipe era gravado como 'registration_group_notice').
--  3. Indices para as consultas que varrem o outbox por tipo (aviso de recebimento, trava 24h) e para o ritmo.
--  4. purge_old_data apaga outbox ja finalizado com mais de p_outbox_days dias (antes crescia para sempre).
BEGIN;

-- 2. tipo do card
ALTER TABLE outbox DROP CONSTRAINT IF EXISTS outbox_type_check;
ALTER TABLE outbox ADD CONSTRAINT outbox_type_check CHECK (type IN
  ('reply','reception_notice','registration_group_notice','registration_consultant_notice','outsourced_notice','alert','human_card'));

-- 3. indices
CREATE INDEX IF NOT EXISTS ix_outbox_type    ON outbox (company_id, type, created_at);
CREATE INDEX IF NOT EXISTS ix_outbox_sent    ON outbox (company_id, sent_at) WHERE state = 'sent';
CREATE INDEX IF NOT EXISTS ix_outbox_reserved ON outbox (company_id) WHERE state = 'reserved';
CREATE INDEX IF NOT EXISTS ix_outbox_purge   ON outbox (created_at) WHERE state IN ('sent','simulated','discarded','failed');

-- 1. reserva com orcamento por numero
DROP FUNCTION IF EXISTS reserve_outbox(integer, integer);
CREATE OR REPLACE FUNCTION reserve_outbox(p_qty integer DEFAULT 20, p_per_company integer DEFAULT 6, p_per_minute integer DEFAULT 30)
RETURNS SETOF outbox LANGUAGE plpgsql AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('reserve_outbox'));
  RETURN QUERY
  WITH first_per_dest AS (
    SELECT DISTINCT ON (o.company_id, o.destination_jid) o.id, o.company_id, o.send_at
      FROM outbox o
     WHERE o.state = 'pending' AND o.send_at <= now()
       AND NOT EXISTS (SELECT 1 FROM outbox r WHERE r.company_id = o.company_id AND r.destination_jid = o.destination_jid AND r.state = 'reserved')
     ORDER BY o.company_id, o.destination_jid, o.send_at, o.id),
  carga AS (
    SELECT x.company_id, sum(x.em_envio)::int AS em_envio, sum(x.ultimo_min)::int AS ultimo_min
      FROM (SELECT r.company_id, count(*) AS em_envio, count(*) AS ultimo_min
              FROM outbox r WHERE r.state = 'reserved' GROUP BY r.company_id
            UNION ALL
            SELECT s.company_id, 0, count(*)
              FROM outbox s WHERE s.state = 'sent' AND s.sent_at > now() - interval '60 seconds' GROUP BY s.company_id) x
     GROUP BY x.company_id),
  ranked AS (
    SELECT f.id, row_number() OVER (PARTITION BY f.company_id ORDER BY f.send_at, f.id) AS rn,
           GREATEST(0, LEAST(p_per_company - COALESCE(c.em_envio, 0), p_per_minute - COALESCE(c.ultimo_min, 0))) AS livre
      FROM first_per_dest f LEFT JOIN carga c ON c.company_id = f.company_id),
  pick AS (SELECT id FROM ranked WHERE rn <= livre ORDER BY rn, id LIMIT p_qty)
  UPDATE outbox o SET state = 'reserved', reserved_at = now(), attempts = o.attempts + 1
   WHERE o.id IN (SELECT x.id FROM outbox x WHERE x.id IN (SELECT id FROM pick) AND x.state = 'pending' FOR UPDATE SKIP LOCKED)
  RETURNING o.*;
END $$;
GRANT EXECUTE ON FUNCTION reserve_outbox(integer, integer, integer) TO bot_app;

-- 4. retencao do outbox
DROP FUNCTION IF EXISTS purge_old_data(integer, integer, integer);
CREATE OR REPLACE FUNCTION purge_old_data(p_payload_days integer DEFAULT 30, p_lookup_days integer DEFAULT 90,
                                          p_limit integer DEFAULT 10000, p_outbox_days integer DEFAULT 30)
 RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE a integer; b integer; c integer; d integer;
BEGIN
  DELETE FROM message_payloads WHERE message_id IN
    (SELECT message_id FROM message_payloads WHERE created_at < now() - make_interval(days => p_payload_days) LIMIT p_limit);
  GET DIAGNOSTICS a = ROW_COUNT;
  UPDATE tickets SET sga_lookup = NULL WHERE id IN
    (SELECT id FROM tickets WHERE sga_lookup IS NOT NULL AND closed_at < now() - make_interval(days => p_lookup_days) LIMIT p_limit);
  GET DIAGNOSTICS b = ROW_COUNT;
  DELETE FROM conversation_summaries WHERE id IN
    (SELECT id FROM conversation_summaries WHERE expires_at < now() LIMIT p_limit);
  GET DIAGNOSTICS c = ROW_COUNT;
  DELETE FROM outbox WHERE id IN
    (SELECT id FROM outbox WHERE state IN ('sent','simulated','discarded','failed')
        AND created_at < now() - make_interval(days => p_outbox_days) LIMIT p_limit);
  GET DIAGNOSTICS d = ROW_COUNT;
  RETURN jsonb_build_object('payloads_deleted', a, 'lookups_cleared', b, 'summaries_deleted', c, 'outbox_deleted', d);
END $$;
GRANT EXECUTE ON FUNCTION purge_old_data(integer, integer, integer, integer) TO bot_app;

INSERT INTO schema_migrations (version, description)
VALUES ('0012', 'reserve_outbox com orcamento por numero, tipo human_card, indices e purga do outbox') ON CONFLICT DO NOTHING;
COMMIT;
