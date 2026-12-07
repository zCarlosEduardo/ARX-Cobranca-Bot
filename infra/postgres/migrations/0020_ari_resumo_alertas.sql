-- =====================================================================
-- 0020_ari_resumo_alertas.sql - O assistente (Ari) avisa os gestores no privado sem precisar perguntar.
--
-- assistant_users.notify: recebe o resumo do dia (18h, seg-sex) e os alertas proativos (padrão: sim).
-- Destinatário = usuário do assistente ativo com conversa 1:1 liberada (wa_groups kind 'direct', papel 'assistant').
-- assistant_daily_text(empresas, dia): texto do resumo (pedidos, resolvidos pelo bot, equipe, cancelamentos,
--   aguardando agora, tempo da 1ª resposta, assuntos).
-- assistant_daily_summary(): enfileira o resumo para cada destinatário (uma vez por dia).
-- assistant_proactive_alerts(): a cada 5 min, em horário de atendimento:
--   - pedido esperando a equipe há 30+ min (uma vez por pedido);
--   - pico de cancelamentos no dia (>= 5 e >= 2x a média diária dos últimos 30 dias; uma vez por dia).
-- Chamados pelo fluxo 22.
-- =====================================================================
BEGIN;

ALTER TABLE assistant_users ADD COLUMN IF NOT EXISTS notify boolean NOT NULL DEFAULT true;
-- grupo de teste (replay com SGA, 0021): fica fora do resumo e dos alertas
ALTER TABLE wa_groups ADD COLUMN IF NOT EXISTS sandbox boolean NOT NULL DEFAULT false;
COMMENT ON COLUMN assistant_users.notify IS 'Recebe no privado o resumo do dia (18h) e os alertas proativos do assistente';

CREATE OR REPLACE FUNCTION assistant_recipients()
RETURNS TABLE (user_id bigint, company_id bigint, empresas bigint[], jid text, group_id bigint, mode text, nome text)
LANGUAGE sql STABLE AS $$
  SELECT DISTINCT ON (au.id) au.id, g.company_id,
         CASE au.scope WHEN 'all' THEN (SELECT array_agg(c.id ORDER BY c.id) FROM companies c WHERE c.active) ELSE ARRAY[au.company_id] END,
         g.group_jid, g.id, g.mode, au.name
    FROM assistant_users au
    JOIN wa_groups g ON g.kind = 'direct' AND 'assistant' = ANY (g.roles) AND g.active
                    AND (g.group_jid = au.jid OR (au.lid IS NOT NULL AND g.alt_jid = au.lid))
    JOIN companies gc ON gc.id = g.company_id AND gc.active
   WHERE au.active AND au.notify
   ORDER BY au.id, g.id;
$$;

CREATE OR REPLACE FUNCTION assistant_daily_text(p_empresas bigint[], p_dia date DEFAULT (now() AT TIME ZONE 'America/Sao_Paulo')::date)
RETURNS text LANGUAGE sql STABLE AS $$
  WITH lim AS (SELECT (p_dia::timestamp AT TIME ZONE 'America/Sao_Paulo') AS ini, ((p_dia + 1)::timestamp AT TIME ZONE 'America/Sao_Paulo') AS fim),
  t AS (
    SELECT t.*, (SELECT min(COALESCE(o.sent_at, o.created_at)) FROM outbox o
                  WHERE o.company_id = t.company_id AND o.ticket_id = t.id AND o.type = 'reply' AND o.state IN ('sent', 'simulated')) AS resp_em,
           (SELECT min(m.message_timestamp) FROM ticket_messages tm JOIN messages m ON m.company_id = tm.company_id AND m.id = tm.message_id
             WHERE tm.company_id = t.company_id AND tm.ticket_id = t.id) AS pedido_em
      FROM tickets t, lim WHERE t.company_id = ANY (p_empresas) AND t.created_at >= lim.ini AND t.created_at < lim.fim AND t.position < 99
        AND NOT EXISTS (SELECT 1 FROM wa_groups sg WHERE sg.company_id = t.company_id AND sg.id = t.group_id AND sg.sandbox)),
  por AS (
    SELECT c.id, c.name, count(t.id) AS pedidos,
           count(t.id) FILTER (WHERE t.human_reason IS NULL AND t.state IN ('replied', 'finished')) AS bot,
           count(t.id) FILTER (WHERE t.human_reason IS NOT NULL) AS equipe,
           count(t.id) FILTER (WHERE t.intent = 'cancellation') AS cancel,
           (SELECT count(*) FROM tickets a WHERE a.company_id = c.id AND a.state = 'awaiting_human' AND a.created_at > now() - interval '3 days' AND NOT EXISTS (SELECT 1 FROM wa_groups sg WHERE sg.company_id = a.company_id AND sg.id = a.group_id AND sg.sandbox)) AS aguardando,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM t.resp_em - t.pedido_em))
             FILTER (WHERE t.resp_em IS NOT NULL AND t.pedido_em IS NOT NULL AND t.resp_em > t.pedido_em) AS resp_seg,
           (SELECT string_agg(x.rotulo || ' ' || x.n, ', ' ORDER BY x.n DESC) FROM (
              SELECT CASE t2.intent WHEN 'payment_slip' THEN 'boleto' WHEN 'status_inquiry' THEN 'situação' WHEN 'cancellation' THEN 'cancelamento'
                                    WHEN 'registration_change' THEN 'cadastro' WHEN 'due_date_change' THEN 'vencimento' WHEN 'refund' THEN 'reembolso'
                                    WHEN 'new_contract' THEN 'novo contrato' WHEN 'payment_not_posted' THEN 'pagamento não baixado' ELSE 'outros' END AS rotulo,
                     count(*) AS n
                FROM t t2 WHERE t2.company_id = c.id GROUP BY 1 ORDER BY 2 DESC LIMIT 5) x) AS assuntos
      FROM companies c LEFT JOIN t ON t.company_id = c.id
     WHERE c.id = ANY (p_empresas)
     GROUP BY c.id, c.name)
  SELECT 'Resumo de hoje (' || to_char(p_dia, 'DD/MM') || '):' || E'\n'
      || COALESCE((SELECT string_agg(
           '*' || p.name || '*: ' || p.pedidos || ' pedido(s); ' || p.bot || ' resolvido(s) pelo bot'
           || CASE WHEN p.pedidos > 0 THEN ' (' || round(100.0 * p.bot / p.pedidos) || '%)' ELSE '' END
           || '; ' || p.equipe || ' para a equipe; ' || p.cancel || ' cancelamento(s)'
           || CASE WHEN p.aguardando > 0 THEN '; ' || p.aguardando || ' aguardando a equipe agora' ELSE '' END || '.'
           || CASE WHEN p.resp_seg IS NOT NULL THEN ' 1ª resposta em ' || CASE WHEN p.resp_seg < 90 THEN round(p.resp_seg) || ' s' ELSE round(p.resp_seg / 60.0) || ' min' END || ' (mediana).' ELSE '' END
           || CASE WHEN p.assuntos IS NOT NULL THEN E'\n  Assuntos: ' || p.assuntos || '.' ELSE '' END,
           E'\n' ORDER BY p.pedidos DESC, p.name) FROM por p WHERE p.pedidos > 0 OR p.aguardando > 0), 'Nenhum pedido hoje.')
      || COALESCE(E'\n' || 'Sem movimento: ' || (SELECT string_agg(p.name, ', ' ORDER BY p.name) FROM por p WHERE p.pedidos = 0 AND p.aguardando = 0) || '.', '')
      || E'\n' || 'Quer detalhes? É só me perguntar.';
$$;

CREATE OR REPLACE FUNCTION assistant_daily_summary() RETURNS integer LANGUAGE sql AS $$
  WITH r AS (SELECT * FROM assistant_recipients()),
  e AS (SELECT enqueue_outbox(r.company_id, r.jid, 'assistant_reply', assistant_daily_text(r.empresas),
                              'ari:resumo:' || r.user_id || ':' || to_char(now() AT TIME ZONE 'America/Sao_Paulo', 'YYYYMMDD'),
                              r.mode, r.group_id) AS id FROM r)
  SELECT count(*)::int FROM e;
$$;

CREATE OR REPLACE FUNCTION assistant_proactive_alerts() RETURNS integer LANGUAGE plpgsql AS $$
DECLARE v_n integer := 0; v_k integer;
BEGIN
  IF NOT em_horario_atendimento() THEN RETURN 0; END IF;

  -- pedido esperando a equipe há 30+ min (desde o card)
  WITH r AS (SELECT * FROM assistant_recipients()),
  p AS (
    SELECT t.id, t.company_id, t.short_code, c.name AS empresa, COALESCE(g.name, 'grupo') AS grupo,
           CASE t.intent WHEN 'cancellation' THEN 'cancelamento' WHEN 'payment_slip' THEN 'boleto' WHEN 'status_inquiry' THEN 'situação'
                         WHEN 'registration_change' THEN 'cadastro' WHEN 'due_date_change' THEN 'vencimento' ELSE 'outro assunto' END AS assunto,
           floor(extract(epoch FROM now() - k.em) / 60)::int AS min
      FROM tickets t
      JOIN companies c ON c.id = t.company_id AND c.active
      LEFT JOIN wa_groups g ON g.company_id = t.company_id AND g.id = t.group_id
      JOIN LATERAL (SELECT COALESCE(o.sent_at, o.created_at) AS em FROM outbox o
                     WHERE o.company_id = t.company_id AND o.ticket_id = t.id AND o.type = 'human_card' AND o.state IN ('sent', 'simulated')
                     ORDER BY o.id LIMIT 1) k ON true
     WHERE t.state = 'awaiting_human' AND k.em < now() - interval '30 minutes' AND k.em > now() - interval '1 day'
       AND NOT EXISTS (SELECT 1 FROM wa_groups sg WHERE sg.company_id = t.company_id AND sg.id = t.group_id AND sg.sandbox)
       AND NOT EXISTS (SELECT 1 FROM ticket_events e WHERE e.company_id = t.company_id AND e.ticket_id = t.id
                         AND e.type IN ('attendant_reply', 'forwarded') AND e.created_at > k.em)),
  e AS (SELECT enqueue_outbox(r.company_id, r.jid, 'assistant_reply',
                 'Atenção: o pedido #' || p.short_code || ' da ' || p.empresa || ' (' || p.grupo || ', ' || p.assunto
                 || ') está há ' || p.min || ' min esperando alguém da equipe.',
                 'ari:card:' || p.id || ':' || r.user_id, r.mode, r.group_id) AS id
          FROM p JOIN r ON p.company_id = ANY (r.empresas)
         WHERE NOT EXISTS (SELECT 1 FROM outbox x WHERE x.company_id = r.company_id AND x.key = 'ari:card:' || p.id || ':' || r.user_id))
  SELECT count(*) INTO v_k FROM e;
  v_n := v_n + v_k;

  -- pico de cancelamentos no dia
  WITH r AS (SELECT * FROM assistant_recipients()),
  lim AS (SELECT ((now() AT TIME ZONE 'America/Sao_Paulo')::date)::timestamp AT TIME ZONE 'America/Sao_Paulo' AS ini),
  c AS (
    SELECT co.id, co.name,
           (SELECT count(*) FROM tickets t, lim WHERE t.company_id = co.id AND t.intent = 'cancellation' AND t.created_at >= lim.ini AND NOT EXISTS (SELECT 1 FROM wa_groups sg WHERE sg.company_id = t.company_id AND sg.id = t.group_id AND sg.sandbox)) AS hoje,
           (SELECT count(*) / 30.0 FROM tickets t, lim WHERE t.company_id = co.id AND t.intent = 'cancellation'
               AND t.created_at >= lim.ini - interval '30 days' AND t.created_at < lim.ini) AS media
      FROM companies co WHERE co.active),
  pico AS (SELECT * FROM c WHERE c.hoje >= 5 AND c.hoje >= 2 * c.media),
  e AS (SELECT enqueue_outbox(r.company_id, r.jid, 'assistant_reply',
                 'Atenção: ' || pico.hoje || ' pedidos de cancelamento hoje na ' || pico.name
                 || ' (média de ' || replace(round(pico.media, 1)::text, '.', ',') || ' por dia nos últimos 30 dias).',
                 'ari:pico_cancel:' || pico.id || ':' || to_char(now() AT TIME ZONE 'America/Sao_Paulo', 'YYYYMMDD') || ':' || r.user_id,
                 r.mode, r.group_id) AS id
          FROM pico JOIN r ON pico.id = ANY (r.empresas)
         WHERE NOT EXISTS (SELECT 1 FROM outbox x WHERE x.company_id = r.company_id
                             AND x.key = 'ari:pico_cancel:' || pico.id || ':' || to_char(now() AT TIME ZONE 'America/Sao_Paulo', 'YYYYMMDD') || ':' || r.user_id))
  SELECT count(*) INTO v_k FROM e;
  RETURN v_n + v_k;
END $$;

INSERT INTO schema_migrations (version, description)
VALUES ('0020', 'assistente: resumo diário às 18h e alertas proativos no privado (assistant_users.notify)')
ON CONFLICT DO NOTHING;
COMMIT;
