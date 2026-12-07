-- =====================================================================
-- 0017_saude_backup.sql - Monitoramento de saúde (fluxo 20) e registro do backup diário.
--
-- ops_status: último estado de cada verificação ("backup", "issue:<codigo>").
-- health_check(whatsapp jsonb): recebe o estado das instâncias da Evolution (lido pelo fluxo 20), confere a
--   fila e o backup, abre/fecha problemas em ops_status e enfileira alertas no(s) grupo(s) com papel 'alert':
--   problema novo -> alerta; problema que continua -> lembrete a cada 60 min; resolvido -> aviso de normalizado.
--   Devolve os alertas desta rodada (para o webhook externo, útil quando o próprio WhatsApp caiu).
-- =====================================================================
BEGIN;

CREATE TABLE IF NOT EXISTS ops_status (
  key         text PRIMARY KEY,
  ok          boolean NOT NULL,
  detail      text,
  since       timestamptz NOT NULL DEFAULT now(),   -- desde quando está neste estado
  notified_at timestamptz,                          -- último alerta enviado
  updated_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE ops_status IS 'Estado das verificações de operação (backup, problemas abertos do monitoramento)';
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bot_app') THEN GRANT SELECT, INSERT, UPDATE ON ops_status TO bot_app; END IF;
END $$;

-- chamado pelo serviço de backup ao terminar
CREATE OR REPLACE FUNCTION record_backup(p_ok boolean, p_detail text) RETURNS void LANGUAGE sql AS $$
  INSERT INTO ops_status (key, ok, detail, since, updated_at) VALUES ('backup', p_ok, left(p_detail, 500), now(), now())
  ON CONFLICT (key) DO UPDATE SET ok = EXCLUDED.ok, detail = EXCLUDED.detail, updated_at = now(),
     since = CASE WHEN ops_status.ok = EXCLUDED.ok THEN ops_status.since ELSE now() END;
$$;

CREATE OR REPLACE FUNCTION health_check(p_whatsapp jsonb DEFAULT '[]')
RETURNS TABLE (codigo text, situacao text, mensagem text) LANGUAGE plpgsql AS $$
DECLARE
  r record; v_prev ops_status%ROWTYPE; v_msg text; v_sit text;
  v_local timestamp := now() AT TIME ZONE 'America/Sao_Paulo';
BEGIN
  CREATE TEMP TABLE IF NOT EXISTS _hc (codigo text PRIMARY KEY, detalhe text) ON COMMIT DROP;
  TRUNCATE _hc;

  -- WhatsApp desconectado (estado lido na Evolution pelo fluxo 20)
  INSERT INTO _hc
  SELECT 'whatsapp:' || (w->>'instancia'), 'WhatsApp da instância "' || (w->>'instancia') || '" está ' || coalesce(w->>'estado', 'sem resposta')
         || ' (o bot não recebe nem envia mensagens por esse número).'
    FROM jsonb_array_elements(coalesce(p_whatsapp, '[]')) w
   WHERE coalesce(w->>'estado', '') <> 'open'
  ON CONFLICT DO NOTHING;

  INSERT INTO _hc SELECT 'lotes_parados', count(*) || ' lote(s) sem concluir há mais de 5 min (fila de IA travada?).'
    FROM batches WHERE state IN ('pending', 'processing') AND created_at < now() - interval '5 minutes' HAVING count(*) > 0;
  INSERT INTO _hc SELECT 'envios_parados', count(*) || ' mensagem(ns) na fila de envio há mais de 5 min.'
    FROM outbox WHERE state IN ('pending', 'reserved') AND coalesce(send_at, created_at) < now() - interval '5 minutes' HAVING count(*) > 0;
  INSERT INTO _hc SELECT 'envios_falhando', count(*) || ' mensagem(ns) falharam no envio na última hora.'
    FROM outbox WHERE state = 'failed' AND updated_at > now() - interval '1 hour' HAVING count(*) >= 3;
  INSERT INTO _hc SELECT 'sga_parado', count(*) || ' consulta(s) ao SGA esperando há mais de 15 min (Hinova fora?).'
    FROM tickets WHERE state IN ('querying', 'awaiting_sga') AND updated_at < now() - interval '15 minutes' HAVING count(*) > 0;
  INSERT INTO _hc SELECT 'lotes_em_erro', count(*) || ' lote(s) foram para erro na última hora.'
    FROM batches WHERE state = 'error' AND updated_at > now() - interval '1 hour' HAVING count(*) > 0;
  -- backup: precisa de um ok nas últimas 26 h (só cobra se o serviço de backup já rodou alguma vez)
  INSERT INTO _hc SELECT 'backup', 'Backup do banco ' || CASE WHEN NOT b.ok THEN 'falhou: ' || coalesce(b.detail, '?') ELSE 'não roda há mais de 26 h.' END
    FROM ops_status b WHERE b.key = 'backup' AND (NOT b.ok OR b.updated_at < now() - interval '26 hours');
  -- código do dia: depois das 8h já devia estar guardado (fluxo 17 agendado)
  IF extract(hour FROM v_local) >= 8 AND NOT EXISTS (SELECT 1 FROM daily_codes WHERE day = v_local::date) THEN
    INSERT INTO _hc VALUES ('codigo_do_dia', 'O código do dia de hoje ainda não foi lido do site (fluxo 17).');
  END IF;

  -- abre / lembra
  FOR r IN SELECT * FROM _hc LOOP
    SELECT * INTO v_prev FROM ops_status WHERE key = 'issue:' || r.codigo;
    IF NOT FOUND OR v_prev.ok THEN
      v_sit := 'novo';
      INSERT INTO ops_status (key, ok, detail, since, notified_at) VALUES ('issue:' || r.codigo, false, r.detalhe, now(), now())
      ON CONFLICT (key) DO UPDATE SET ok = false, detail = EXCLUDED.detail, since = now(), notified_at = now(), updated_at = now();
    ELSIF v_prev.notified_at < now() - interval '60 minutes' THEN
      v_sit := 'continua';
      UPDATE ops_status SET detail = r.detalhe, notified_at = now(), updated_at = now() WHERE key = 'issue:' || r.codigo;
    ELSE
      UPDATE ops_status SET detail = r.detalhe, updated_at = now() WHERE key = 'issue:' || r.codigo;
      CONTINUE;
    END IF;
    v_msg := CASE v_sit WHEN 'novo' THEN 'Alerta de operação: ' ELSE 'Continua (desde ' || to_char(v_prev.since AT TIME ZONE 'America/Sao_Paulo', 'HH24:MI') || '): ' END || r.detalhe;
    codigo := r.codigo; situacao := v_sit; mensagem := v_msg; RETURN NEXT;
  END LOOP;

  -- fecha o que normalizou
  FOR r IN SELECT o.key, o.since FROM ops_status o
            WHERE o.key LIKE 'issue:%' AND NOT o.ok AND NOT EXISTS (SELECT 1 FROM _hc WHERE 'issue:' || _hc.codigo = o.key) LOOP
    UPDATE ops_status SET ok = true, since = now(), updated_at = now() WHERE key = r.key;
    codigo := substr(r.key, 7); situacao := 'resolvido';
    mensagem := 'Normalizado: ' || substr(r.key, 7) || ' (estava com problema desde ' || to_char(r.since AT TIME ZONE 'America/Sao_Paulo', 'DD/MM HH24:MI') || ').';
    RETURN NEXT;
  END LOOP;
END $$;

-- Enfileira os alertas da rodada em todos os grupos de alerta ativos (sempre 'active': alerta técnico não é sombra).
CREATE OR REPLACE FUNCTION health_notify(p_alertas jsonb) RETURNS integer LANGUAGE sql AS $$
  WITH a AS (SELECT x->>'codigo' AS codigo, x->>'situacao' AS situacao, x->>'mensagem' AS mensagem FROM jsonb_array_elements(coalesce(p_alertas, '[]')) x),
  e AS (
    SELECT enqueue_outbox(g.company_id, g.group_jid, 'alert', a.mensagem,
             'health:' || a.codigo || ':' || a.situacao || ':' || to_char(now(), 'YYYYMMDDHH24MI'), 'active', g.id) AS id
      FROM a JOIN wa_groups g ON 'alert' = ANY (g.roles) AND g.active
      JOIN companies c ON c.id = g.company_id AND c.active)
  SELECT count(*)::int FROM e;
$$;

INSERT INTO schema_migrations (version, description)
VALUES ('0017', 'monitoramento: ops_status, health_check, health_notify, record_backup')
ON CONFLICT DO NOTHING;
COMMIT;
