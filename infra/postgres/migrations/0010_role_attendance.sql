-- 0010 - Papel 'attendance' em wa_groups. O fluxo 13 (aviso de revistoria) e o ramo de encaminhamento do 03
-- procuram o grupo com esse papel, mas o CHECK so aceitava support/registration/outsourced/alert.
BEGIN;
ALTER TABLE wa_groups DROP CONSTRAINT wa_groups_roles_check;
ALTER TABLE wa_groups ADD CONSTRAINT wa_groups_roles_check
  CHECK (cardinality(roles) > 0 AND roles <@ ARRAY['support','registration','outsourced','alert','attendance']::text[]);
INSERT INTO schema_migrations (version, description) VALUES ('0010', 'papel attendance em wa_groups') ON CONFLICT DO NOTHING;
COMMIT;
