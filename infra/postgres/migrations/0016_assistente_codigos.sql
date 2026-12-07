-- =====================================================================
-- 0016_assistente_codigos.sql - O assistente de dados (Ari) passa a ver o histórico do código do dia.
-- O fluxo 17 agora lê o site todo dia (gatilho agendado), então daily_codes vira histórico: dá para
-- conferir "qual foi o código do dia 05/12?" e se o associado mandou o código certo.
-- (O código não é por empresa: é o mesmo site para todas.)
-- =====================================================================
BEGIN;

CREATE OR REPLACE VIEW assist_codigos_do_dia AS
  SELECT d.day AS dia, d.code AS codigo, (d.fetched_at AT TIME ZONE 'America/Sao_Paulo') AS lido_em
    FROM daily_codes d;
GRANT SELECT ON assist_codigos_do_dia TO assistente_ro;

INSERT INTO schema_migrations (version, description)
VALUES ('0016', 'assistente: view assist_codigos_do_dia (histórico do código do dia)')
ON CONFLICT DO NOTHING;
COMMIT;
