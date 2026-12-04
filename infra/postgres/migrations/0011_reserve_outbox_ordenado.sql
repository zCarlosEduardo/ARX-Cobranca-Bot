-- 0011 - reserve_outbox para varios workers ao mesmo tempo, sem perder a ordem e sem rajada de envios.
--  * No maximo UMA mensagem por destino (grupo) por vez, e so quando nao ha outra do mesmo destino em envio:
--    a ordem dentro do grupo e preservada mesmo com varios workers.
--  * No maximo p_per_company mensagens por empresa (numero de WhatsApp) por rodada: evita rajada e risco de bloqueio.
--  * Grupos e empresas diferentes seguem em paralelo. SKIP LOCKED continua evitando envio duplicado.
BEGIN;
DROP FUNCTION IF EXISTS reserve_outbox(integer);
CREATE OR REPLACE FUNCTION reserve_outbox(p_qty integer DEFAULT 20, p_per_company integer DEFAULT 6)
RETURNS SETOF outbox LANGUAGE sql AS $$
  WITH first_per_dest AS (
    SELECT DISTINCT ON (o.company_id, o.destination_jid) o.id, o.company_id, o.send_at
      FROM outbox o
     WHERE o.state = 'pending' AND o.send_at <= now()
       AND NOT EXISTS (SELECT 1 FROM outbox r WHERE r.company_id = o.company_id AND r.destination_jid = o.destination_jid AND r.state = 'reserved')
     ORDER BY o.company_id, o.destination_jid, o.send_at, o.id),
  ranked AS (
    SELECT id, row_number() OVER (PARTITION BY company_id ORDER BY send_at, id) AS rn FROM first_per_dest),
  pick AS (SELECT id FROM ranked WHERE rn <= p_per_company ORDER BY rn, id LIMIT p_qty)
  UPDATE outbox o SET state = 'reserved', reserved_at = now(), attempts = o.attempts + 1
   WHERE o.id IN (SELECT x.id FROM outbox x WHERE x.id IN (SELECT id FROM pick) AND x.state = 'pending' FOR UPDATE SKIP LOCKED)
  RETURNING o.*;
$$;
GRANT EXECUTE ON FUNCTION reserve_outbox(integer, integer) TO bot_app;
INSERT INTO schema_migrations (version, description) VALUES ('0011', 'reserve_outbox ordenado por destino e limitado por empresa') ON CONFLICT DO NOTHING;
COMMIT;
