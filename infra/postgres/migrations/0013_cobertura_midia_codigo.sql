-- 0013 - Cobertura dos pedidos que o bot ainda nao tratava (ver docs/12 secao 12).
--  1. Papel de grupo 'events': recebe o card urgente de evento/guincho (sem ele, vai para 'attendance').
--  2. Identificador 'cnpj' nos tickets (associado pessoa juridica).
--  3. messages.media_analysis: transcricao do audio ou leitura da imagem (fluxo 18). O texto entendido
--     tambem vai para messages.text (quando vazio), para o contexto, os cards e os resumos enxergarem.
--  4. daily_codes: o codigo do dia, lido do site uma vez por dia (fluxo 17). O bot repassa so o codigo.
--  5. purge_message_text tambem apaga media_analysis (pode conter a fala transcrita).
BEGIN;

ALTER TABLE wa_groups DROP CONSTRAINT wa_groups_roles_check;
ALTER TABLE wa_groups ADD CONSTRAINT wa_groups_roles_check
  CHECK (cardinality(roles) > 0 AND roles <@ ARRAY['support','registration','outsourced','alert','attendance','events']::text[]);

ALTER TABLE tickets DROP CONSTRAINT tickets_identifier_type_check;
ALTER TABLE tickets ADD CONSTRAINT tickets_identifier_type_check CHECK (identifier_type IN ('cpf','plate','cnpj'));

ALTER TABLE messages ADD COLUMN IF NOT EXISTS media_analysis jsonb;

CREATE TABLE IF NOT EXISTS daily_codes (
  day        date PRIMARY KEY,                 -- dia em America/Sao_Paulo
  code       text NOT NULL CHECK (code ~ '^[A-Za-z0-9\-]{1,12}$'),
  fetched_at timestamptz NOT NULL DEFAULT now()
);
GRANT SELECT, INSERT, UPDATE ON daily_codes TO bot_app;

CREATE OR REPLACE FUNCTION purge_message_text(p_limit integer DEFAULT 10000, p_days integer DEFAULT 90)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE n integer;
BEGIN
  UPDATE messages SET text = NULL, caption = NULL, media_analysis = NULL
   WHERE id IN (SELECT id FROM messages
                 WHERE handled_at IS NOT NULL
                   AND (text IS NOT NULL OR caption IS NOT NULL OR media_analysis IS NOT NULL)
                   AND created_at < now() - make_interval(days => p_days)
                 LIMIT p_limit);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

INSERT INTO schema_migrations (version, description)
VALUES ('0013', 'papel events, identificador cnpj, media_analysis, daily_codes') ON CONFLICT DO NOTHING;
COMMIT;
