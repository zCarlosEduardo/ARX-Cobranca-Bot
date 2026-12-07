-- =====================================================================
-- 0018_lembrete_card.sql - Lembrete do card humano.
--
-- A equipe responde em ~1-6 min (mediana do histórico); o prazo de 120 min era alto demais para avisar.
-- remind_human_cards(): para cada card (outbox human_card) cujo pedido continua 'awaiting_human' sem resposta da
-- equipe, manda no MESMO grupo do card, citando o card:
--   1º lembrete aos human_card_reminder_min (padrão 10) minutos; 2º aos 3x esse tempo (padrão 30).
-- Só em horário de atendimento (seg-sex, 08h-18h de Brasília): card das 17:55 é lembrado às 08:00 do dia útil seguinte.
-- Chamado pelo fluxo 07 a cada minuto.
-- =====================================================================
BEGIN;

CREATE OR REPLACE FUNCTION em_horario_atendimento(p_em timestamptz DEFAULT now()) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT extract(isodow FROM l) BETWEEN 1 AND 5 AND l::time >= '08:00' AND l::time < '18:00'
    FROM (SELECT p_em AT TIME ZONE 'America/Sao_Paulo' AS l) x;
$$;

CREATE OR REPLACE FUNCTION remind_human_cards() RETURNS integer LANGUAGE plpgsql AS $$
DECLARE v_n integer := 0;
BEGIN
  IF NOT em_horario_atendimento() THEN RETURN 0; END IF;
  WITH cfg AS (
    SELECT c.id AS company_id,
           GREATEST(COALESCE((SELECT (cc.value #>> '{}')::int FROM company_config cc WHERE cc.company_id = c.id AND cc.key = 'human_card_reminder_min'), 10), 1) AS m
      FROM companies c WHERE c.active),
  cards AS (
    SELECT DISTINCT ON (o.ticket_id) o.id, o.company_id, o.group_id, o.destination_jid, o.ticket_id, o.mode, o.wa_message_id,
           COALESCE(o.sent_at, o.created_at) AS em, cfg.m
      FROM outbox o JOIN cfg ON cfg.company_id = o.company_id
     WHERE o.type = 'human_card' AND o.state IN ('sent', 'simulated') AND o.ticket_id IS NOT NULL
       AND COALESCE(o.sent_at, o.created_at) > now() - interval '2 days'
     ORDER BY o.ticket_id, o.id DESC),
  alvo AS (
    SELECT k.*, CASE WHEN now() - k.em >= make_interval(mins => 3 * k.m) THEN 2 ELSE 1 END AS nivel,
           floor(extract(epoch FROM now() - k.em) / 60)::int AS min
      FROM cards k JOIN tickets t ON t.company_id = k.company_id AND t.id = k.ticket_id
     WHERE t.state = 'awaiting_human'
       AND now() - k.em >= make_interval(mins => k.m)
       AND NOT EXISTS (SELECT 1 FROM ticket_events e WHERE e.company_id = k.company_id AND e.ticket_id = k.ticket_id
                         AND e.type IN ('attendant_reply', 'forwarded') AND e.created_at > k.em)),
  env AS (
    SELECT enqueue_outbox(a.company_id, a.destination_jid, 'alert',
             CASE a.nivel WHEN 1 THEN 'Lembrete: este pedido está há ' || a.min || ' min esperando alguém da equipe. Quem puder, responda citando o card.'
                          ELSE 'Ainda sem resposta há ' || a.min || ' min. O consultor está aguardando: por favor, alguém assuma este pedido.' END,
             'human_card_reminder:' || a.ticket_id || ':' || a.nivel, a.mode, a.group_id, a.ticket_id, NULL, a.wa_message_id) AS id
      FROM alvo a
     WHERE NOT EXISTS (SELECT 1 FROM outbox x WHERE x.company_id = a.company_id AND x.key = 'human_card_reminder:' || a.ticket_id || ':' || a.nivel))
  SELECT count(*) INTO v_n FROM env;
  RETURN v_n;
END $$;

INSERT INTO schema_migrations (version, description)
VALUES ('0018', 'lembrete do card humano aos 10 e 30 min (remind_human_cards, em_horario_atendimento)')
ON CONFLICT DO NOTHING;
COMMIT;
