-- =====================================================================
-- 0019_retencao.sql - Cancelamento com análise de retenção.
--
-- Papel de grupo 'retention' (setor de Retenção): recebe o card de cancelamento (sem ele, vai para 'attendance').
-- Tipo de saída 'retention_analysis': mensagem do fluxo 21 com os dados da API de análise de retenção
-- (company_config.retention_api_url), logo depois do card, para o setor decidir se vale reter ou só cancelar.
-- =====================================================================
BEGIN;

ALTER TABLE wa_groups DROP CONSTRAINT IF EXISTS wa_groups_roles_check;
ALTER TABLE wa_groups ADD CONSTRAINT wa_groups_roles_check CHECK (
  cardinality(roles) > 0 AND roles <@ ARRAY['support','registration','outsourced','alert','attendance','events','assistant','retention']::text[]);

ALTER TABLE outbox DROP CONSTRAINT IF EXISTS outbox_type_check;
ALTER TABLE outbox ADD CONSTRAINT outbox_type_check CHECK (type = ANY (ARRAY['reply','reception_notice','registration_group_notice',
  'registration_consultant_notice','outsourced_notice','alert','human_card','assistant_reply','retention_analysis']));

INSERT INTO schema_migrations (version, description)
VALUES ('0019', 'retenção: papel de grupo retention e saída retention_analysis (fluxo 21)')
ON CONFLICT DO NOTHING;
COMMIT;
