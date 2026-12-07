-- =====================================================================
-- 0014_assistente.sql - Assistente de dados ("Ari"): responde perguntas sobre o banco, no privado de
-- números autorizados ou no grupo quando uma pessoa autorizada chama pelo nome ("Ari, quantos ...").
--
-- Segurança (a IA escreve o SQL, então nada aqui confia nele):
--   * a IA só enxerga as views assist_* (sem company_sga, sem payload bruto, textos com mask_pii);
--   * as views filtram pela lista de empresas da pessoa (setting assist.companies, posto pela função);
--   * assistant_query() roda como o papel assistente_ro (NOLOGIN, só SELECT nas views), aceita um único
--     SELECT/WITH, bloqueia escrita, funções fora da lista, catálogo do Postgres e consultas caras (EXPLAIN),
--     e devolve no máximo 200 linhas.
-- Configuração: company_config.assistant_name (padrão 'Ari'); quem pode perguntar: assistant_users;
-- conversa no privado: wa_groups kind='direct' com roles = {assistant}.
-- =====================================================================
BEGIN;

-- 1) papéis e tipos novos ------------------------------------------------
ALTER TABLE wa_groups DROP CONSTRAINT wa_groups_roles_check;
ALTER TABLE wa_groups ADD CONSTRAINT wa_groups_roles_check CHECK (
  cardinality(roles) > 0 AND roles <@ ARRAY['support','registration','outsourced','alert','attendance','events','assistant']);
ALTER TABLE wa_groups DROP CONSTRAINT wa_groups_jid_kind_check;
ALTER TABLE wa_groups ADD CONSTRAINT wa_groups_jid_kind_check CHECK (
     (kind = 'group'  AND group_jid LIKE '%@g.us' AND alt_jid IS NULL)
  OR (kind = 'direct' AND group_jid ~ '^[0-9]{10,15}@s\.whatsapp\.net$'
      AND (alt_jid IS NULL OR alt_jid ~ '^[0-9]+@lid$')
      AND (roles = ARRAY['support'] OR roles = ARRAY['assistant'])));
ALTER TABLE outbox DROP CONSTRAINT outbox_type_check;
ALTER TABLE outbox ADD CONSTRAINT outbox_type_check CHECK (type = ANY (ARRAY['reply','reception_notice','registration_group_notice',
  'registration_consultant_notice','outsourced_notice','alert','human_card','assistant_reply']));

-- 2) quem pode perguntar ---------------------------------------------------
CREATE TABLE IF NOT EXISTS assistant_users (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id  bigint NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  jid         text CHECK (jid IS NULL OR jid ~ '^[0-9]{10,15}@s\.whatsapp\.net$'),
  lid         text CHECK (lid IS NULL OR lid ~ '^[0-9]+@lid$'),
  name        text,
  scope       text NOT NULL DEFAULT 'company' CHECK (scope IN ('company', 'all')),   -- all = todas as empresas ativas
  active      boolean NOT NULL DEFAULT true,
  created_at  timestamptz NOT NULL DEFAULT now(),
  CHECK (jid IS NOT NULL OR lid IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_assistant_users_jid ON assistant_users (company_id, jid) WHERE jid IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_assistant_users_lid ON assistant_users (company_id, lid) WHERE lid IS NOT NULL;
COMMENT ON TABLE assistant_users IS 'Pessoas autorizadas a perguntar ao assistente de dados (privado ou chamando pelo nome no grupo)';

-- empresas que a pessoa enxerga (vazio = não autorizada)
CREATE OR REPLACE FUNCTION assistant_scope(p_company bigint, p_participant bigint)
RETURNS bigint[] LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN bool_or(u.scope = 'all') THEN (SELECT array_agg(c.id ORDER BY c.id) FROM companies c WHERE c.active)
              WHEN count(u.id) > 0 THEN ARRAY[p_company] ELSE ARRAY[]::bigint[] END
    FROM participants pa
    JOIN assistant_users u ON u.company_id = pa.company_id AND u.active
                          AND ((u.jid IS NOT NULL AND u.jid = pa.jid) OR (u.lid IS NOT NULL AND u.lid = pa.lid))
   WHERE pa.company_id = p_company AND pa.id = p_participant;
$$;

-- 3) views que a IA pode ler ---------------------------------------------
CREATE OR REPLACE FUNCTION assist_empresas_permitidas() RETURNS bigint[] LANGUAGE sql STABLE AS $$
  SELECT coalesce(string_to_array(nullif(current_setting('assist.companies', true), ''), ',')::bigint[], ARRAY[]::bigint[]);
$$;

CREATE OR REPLACE VIEW assist_empresas AS
  SELECT c.id AS company_id, c.name AS empresa, c.slug
    FROM companies c WHERE c.id = ANY (assist_empresas_permitidas());

CREATE OR REPLACE VIEW assist_grupos AS
  SELECT g.id AS group_id, g.company_id, c.name AS empresa, g.name AS grupo, g.kind AS tipo, g.roles AS papeis, g.mode AS modo, g.active AS ativo
    FROM wa_groups g JOIN companies c ON c.id = g.company_id
   WHERE g.company_id = ANY (assist_empresas_permitidas());

CREATE OR REPLACE VIEW assist_pedidos AS
  SELECT t.id AS pedido_id, t.short_code AS codigo, t.company_id, c.name AS empresa, t.group_id, g.name AS grupo,
         pa.display_name AS consultor,
         CASE t.intent WHEN 'payment_slip' THEN 'boleto' WHEN 'status_inquiry' THEN 'situacao' WHEN 'payment_not_posted' THEN 'pagamento_nao_baixado'
                       WHEN 'due_date_change' THEN 'vencimento' WHEN 'new_contract' THEN 'novo_contrato' WHEN 'refund' THEN 'reembolso'
                       WHEN 'cancellation' THEN 'cancelamento' WHEN 'registration_change' THEN 'alteracao_cadastro' ELSE 'outro' END AS tipo_pedido,
         CASE t.state WHEN 'new' THEN 'novo' WHEN 'awaiting_data' THEN 'aguardando_dados' WHEN 'querying' THEN 'consultando'
                      WHEN 'awaiting_sga' THEN 'aguardando_sga' WHEN 'awaiting_inspection' THEN 'aguardando_revistoria'
                      WHEN 'awaiting_human' THEN 'com_a_equipe' WHEN 'replied' THEN 'respondido' WHEN 'finished' THEN 'concluido'
                      WHEN 'expired' THEN 'expirado' WHEN 'cancelled' THEN 'cancelado' ELSE 'erro' END AS situacao,
         t.result AS resultado, t.human_reason AS motivo_equipe, t.missing AS faltando,
         CASE t.destination WHEN 'registration' THEN 'cadastro' ELSE 'cobranca' END AS destino,
         t.identifier_type AS tipo_identificador, t.identifier_last AS final_identificador,
         (t.created_at AT TIME ZONE 'America/Sao_Paulo') AS criado_em,
         (t.closed_at AT TIME ZONE 'America/Sao_Paulo') AS fechado_em,
         round(extract(epoch FROM (t.closed_at - t.created_at)) / 60.0, 1) AS minutos_ate_fechar
    FROM tickets t
    JOIN companies c ON c.id = t.company_id
    JOIN wa_groups g ON g.company_id = t.company_id AND g.id = t.group_id
    LEFT JOIN participants pa ON pa.company_id = t.company_id AND pa.id = t.participant_id
   WHERE t.company_id = ANY (assist_empresas_permitidas());

CREATE OR REPLACE VIEW assist_mensagens AS
  SELECT m.id AS mensagem_id, m.company_id, c.name AS empresa, m.group_id, g.name AS grupo, pa.display_name AS autor,
         CASE m.author_type WHEN 'member' THEN 'consultor' WHEN 'attendant' THEN 'equipe' ELSE 'robo' END AS tipo_autor,
         m.type AS tipo_mensagem, mask_pii(left(coalesce(m.text, m.caption, ''), 500)) AS texto,
         (m.created_at AT TIME ZONE 'America/Sao_Paulo') AS criado_em
    FROM messages m
    JOIN companies c ON c.id = m.company_id
    JOIN wa_groups g ON g.company_id = m.company_id AND g.id = m.group_id
    LEFT JOIN participants pa ON pa.company_id = m.company_id AND pa.id = m.participant_id
   WHERE m.company_id = ANY (assist_empresas_permitidas());

CREATE OR REPLACE VIEW assist_respostas AS
  SELECT o.id AS resposta_id, o.company_id, c.name AS empresa, o.group_id, g.name AS grupo, o.ticket_id AS pedido_id,
         CASE o.type WHEN 'reply' THEN 'resposta_ao_consultor' WHEN 'reception_notice' THEN 'aviso_de_recebimento'
                     WHEN 'outsourced_notice' THEN 'aviso_terceirizada' WHEN 'human_card' THEN 'card_equipe'
                     WHEN 'registration_group_notice' THEN 'aviso_cadastro' WHEN 'registration_consultant_notice' THEN 'resposta_cadastro'
                     WHEN 'alert' THEN 'alerta_tecnico' ELSE o.type END AS tipo,
         CASE o.state WHEN 'simulated' THEN 'simulada' WHEN 'sent' THEN 'enviada' WHEN 'failed' THEN 'falhou'
                      WHEN 'discarded' THEN 'descartada' ELSE 'na_fila' END AS situacao,
         (o.media IS NOT NULL) AS com_anexo, mask_pii(left(coalesce(o.text, ''), 500)) AS texto,
         (o.created_at AT TIME ZONE 'America/Sao_Paulo') AS criado_em, (o.sent_at AT TIME ZONE 'America/Sao_Paulo') AS enviado_em
    FROM outbox o
    JOIN companies c ON c.id = o.company_id
    LEFT JOIN wa_groups g ON g.company_id = o.company_id AND g.id = o.group_id
   WHERE o.company_id = ANY (assist_empresas_permitidas()) AND o.type <> 'assistant_reply';

CREATE OR REPLACE VIEW assist_revistorias AS
  SELECT i.id AS revistoria_id, i.company_id, c.name AS empresa, i.ticket_id AS pedido_id, i.media_kind AS tipo_midia, i.status AS situacao,
         i.reviewed_at IS NOT NULL AS revisada, (i.created_at AT TIME ZONE 'America/Sao_Paulo') AS criado_em
    FROM inspections i JOIN companies c ON c.id = i.company_id
   WHERE i.company_id = ANY (assist_empresas_permitidas());

-- 4) papel só-leitura e a porta única -----------------------------------
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'assistente_ro') THEN CREATE ROLE assistente_ro NOLOGIN; END IF;
END $$;
GRANT USAGE ON SCHEMA public TO assistente_ro;
GRANT SELECT ON assist_empresas, assist_grupos, assist_pedidos, assist_mensagens, assist_respostas, assist_revistorias TO assistente_ro;
GRANT EXECUTE ON FUNCTION assist_empresas_permitidas(), mask_pii(text) TO assistente_ro;

CREATE OR REPLACE FUNCTION assistant_query(p_sql text, p_companies bigint[])
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  v_sql   text := btrim(coalesce(p_sql, ''));
  v_limpo text;
  v_fn    text;
  v_plano jsonb;
  v_custo numeric;
  v_rows  jsonb;
  v_ok_fn text[] := ARRAY['count','sum','avg','min','max','round','coalesce','nullif','greatest','least','date_trunc','extract',
    'date_part','to_char','now','lower','upper','trim','btrim','length','left','right','substring','replace','concat',
    'string_agg','array_agg','percentile_cont','percentile_disc','mode','age','abs','ceil','floor','cast','make_interval',
    'make_date','justify_interval','row_number','rank','dense_rank','lag','lead','first_value','last_value','ntile',
    'bool_or','bool_and','split_part','position','strpos','date','timezone','numeric','decimal','varchar','char','array_length',
    'cardinality','unnest','generate_series','filter','over','in','exists','any','all','as','values','not','and','or','on',
    'using','from','join','select','where','case','when','then','else','is','between','like','ilike','within','group','by',
    'partition','order','having','union','except','intersect','lateral','interval','to_date','to_number','initcap','array','row',
    'distinct','limit','offset','with','end','asc','desc','nulls','first','last','sign','trunc','power','sqrt','mod','div'];
BEGIN
  v_sql := regexp_replace(v_sql, ';\s*$', '');
  -- tira os literais antes de olhar palavras (texto entre aspas não conta)
  v_limpo := lower(regexp_replace(v_sql, '''([^'']|'''')*''', '''''', 'g'));
  IF v_limpo !~ '^\s*(select|with)\M' THEN RETURN jsonb_build_object('ok', false, 'erro', 'só consultas SELECT'); END IF;
  IF v_limpo ~ ';|--|/\*|\$' THEN RETURN jsonb_build_object('ok', false, 'erro', 'uma única consulta, sem comentários'); END IF;
  -- palavras proibidas fora de apelidos entre aspas ("código do dia" não é o comando DO);
  -- catálogo e funções de configuração são barrados em qualquer lugar, com ou sem aspas
  IF regexp_replace(v_limpo, '"[^"]*"', '""', 'g') ~ '\m(insert|update|delete|merge|drop|alter|create|grant|revoke|truncate|copy|call|do|execute|prepare|listen|notify|vacuum|lock|set|reset|refresh|comment|into|security)\M'
     OR v_limpo ~ '(pg_\w*|information_schema|current_setting|set_config)' THEN
    RETURN jsonb_build_object('ok', false, 'erro', 'comando ou objeto não permitido');
  END IF;
  -- apelidos entre aspas são aceitos; para conferir funções, as aspas saem ("f"(x) conta como f(x))
  FOR v_fn IN SELECT DISTINCT (regexp_matches(replace(v_limpo, '"', ''), '([a-z_][a-z0-9_]*)\s*\(', 'g'))[1] LOOP
    IF NOT v_fn = ANY (v_ok_fn) AND v_fn !~ '^assist_' THEN
      RETURN jsonb_build_object('ok', false, 'erro', 'função não permitida: ' || v_fn);
    END IF;
  END LOOP;

  PERFORM set_config('assist.companies', coalesce(array_to_string(p_companies, ','), ''), true);
  BEGIN
    EXECUTE 'EXPLAIN (FORMAT JSON) ' || v_sql INTO v_plano;
    v_custo := (v_plano -> 0 -> 'Plan' ->> 'Total Cost')::numeric;
    IF v_custo > 5000000 THEN
      RETURN jsonb_build_object('ok', false, 'erro', 'consulta pesada demais; agregue ou filtre por período');
    END IF;
    EXECUTE format('SELECT coalesce(jsonb_agg(q), ''[]''::jsonb) FROM (SELECT * FROM (%s) s LIMIT 200) q', v_sql) INTO v_rows;
  EXCEPTION WHEN others THEN
    RETURN jsonb_build_object('ok', false, 'erro', left(SQLERRM, 300));
  END;
  RETURN jsonb_build_object('ok', true, 'linhas', jsonb_array_length(v_rows), 'rows', v_rows);
END $$;
ALTER FUNCTION assistant_query(text, bigint[]) OWNER TO assistente_ro;
REVOKE ALL ON FUNCTION assistant_query(text, bigint[]) FROM PUBLIC;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bot_app') THEN GRANT EXECUTE ON FUNCTION assistant_query(text, bigint[]) TO bot_app; END IF;
END $$;

INSERT INTO schema_migrations (version, description)
VALUES ('0014', 'assistente de dados: assistant_users, views assist_*, assistant_query (somente leitura), papel assistant e outbox assistant_reply')
ON CONFLICT DO NOTHING;
COMMIT;

-- Autorizar uma pessoa (exemplo):
--   INSERT INTO assistant_users (company_id, jid, name, scope) VALUES (3, '5562999990000@s.whatsapp.net', 'Fulana', 'company');
-- Liberar o privado dessa pessoa com o assistente:
--   INSERT INTO wa_groups (company_id, group_jid, name, roles, kind, mode)
--   VALUES (3, '5562999990000@s.whatsapp.net', 'Fulana (assistente)', ARRAY['assistant'], 'direct', 'active');
-- UNDO: DROP FUNCTION assistant_query(text, bigint[]); DROP VIEW assist_*; DROP FUNCTION assist_empresas_permitidas(), assistant_scope(bigint, bigint);
--       DROP TABLE assistant_users; DROP ROLE assistente_ro; e voltar os CHECKs de wa_groups/outbox.
