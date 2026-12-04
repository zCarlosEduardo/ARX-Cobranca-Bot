-- Grupos de TESTE da Ancore (instancia da Evolution: "Carlos"). Todos em modo ativo: o bot responde de verdade.
UPDATE companies SET instance = 'Carlos' WHERE slug = 'ancore';
INSERT INTO wa_groups (company_id, group_jid, name, roles, mode)
SELECT c.id, v.jid, v.nome, v.roles, 'active'
FROM companies c, (VALUES
  ('120363432603969561@g.us', 'Solicitações (teste)', ARRAY['support']),
  ('120363431335018385@g.us', 'Alerta de erros (teste)', ARRAY['alert']),
  ('120363413273686388@g.us', 'Encaminhamentos: terceirizada, cadastro, atendimento (teste)', ARRAY['registration','outsourced','attendance'])
) AS v(jid, nome, roles)
WHERE c.slug = 'ancore'
  AND NOT EXISTS (SELECT 1 FROM wa_groups w WHERE w.company_id = c.id AND w.group_jid = v.jid);
