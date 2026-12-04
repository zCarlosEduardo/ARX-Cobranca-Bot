-- Seed de DESENVOLVIMENTO: empresa Ancore + configuracao inicial. Sem token do SGA e sem grupos (precisam dos dados reais).
-- Valores marcados "CONFIRMAR" dependem de decisao do Carlos.
INSERT INTO companies (slug, name, instance, storage_bucket)
VALUES ('ancore', 'Ancore', 'ancore', 'midias')
ON CONFLICT (slug) DO NOTHING;

INSERT INTO company_config (company_id, key, value)
SELECT c.id, k.key, k.value::jsonb FROM companies c,
 (VALUES
  ('evolution_url',            '"http://evolution:8080"'),
  ('daily_code_url',           '"https://codigododia.arxadm.com.br/"'),
  ('outsourcing_after_days',   '60'),    -- CONFIRMADO (Innovare): boleto vai para a terceirizada apos 60 dias do vencimento
  ('new_contract_after_days',  '90'),    -- CONFIRMADO pelo Carlos (04/12/2026)
  ('boleto_lookback_days',     '365'),
  ('awaiting_data_expire_min', '45'),
  ('ticket_window_hours',      '72'),
  ('lookup_memory_min',        '120'),
  ('notice_enabled',           'false'),
  ('registration_auto_apply',  'false')
 ) AS k(key, value)
WHERE c.slug = 'ancore'
ON CONFLICT DO NOTHING;

-- Tempo (minutos/horas). Valores padrao tambem estao no codigo; ajuste por empresa aqui.
INSERT INTO company_config (company_id, key, value)
SELECT c.id, k.key, k.value::jsonb FROM companies c,
 (VALUES
  ('lookup_same_min',       '10'),  -- ate 10 min: usa o associado da ultima consulta sem perguntar
  ('lookup_ask_min',        '60'),  -- 10 a 60 min: pergunta se e o mesmo; acima disso: pergunta qual associado
  ('ticket_close_min',      '30'),  -- ticket respondido e encerrado apos 30 min
  ('inspection_expire_hours','24')  -- revistoria sem material expira em 24 h
 ) AS k(key, value)
WHERE c.slug = 'ancore'
ON CONFLICT DO NOTHING;

-- Regras de inadimplencia da Ancore (outras empresas podem nao ter: sem a chave vale o comportamento anterior)
INSERT INTO company_config (company_id, key, value)
SELECT c.id, k.key, k.value FROM companies c, (VALUES ('auto_activate_no_open_boleto', 'true'::jsonb), ('outsourcing_after_inspection', 'true'::jsonb)) AS k(key, value)
WHERE c.slug = 'ancore'
ON CONFLICT (company_id, key) DO UPDATE SET value = EXCLUDED.value;
