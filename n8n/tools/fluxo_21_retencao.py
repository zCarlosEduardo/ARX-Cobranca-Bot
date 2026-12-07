"""Cancelamento com análise de retenção (fluxo 21) e ajustes no 03.

03:
  - o tema da IA vira a intenção do pedido (cancelamento -> cancellation, vencimento -> due_date_change, ...):
    antes tudo ficava 'other' e o Ari não conseguia contar cancelamentos;
  - card de cancelamento vai para o grupo com papel 'retention' (Retenção); sem ele, para 'attendance'.
21 (a cada minuto): pedidos de cancelamento com card enviado e sem análise, da empresa que tem
  company_config.retention_api_url: POST na API de análise (sistema do colega), com placa/CPF/CNPJ achados nas
  mensagens, e manda a análise no mesmo grupo do card (saída retention_analysis). Se a API falhar, tenta de novo
  no minuto seguinte; depois de 10 min manda um aviso de que a análise não veio. Sem URL configurada: só o card.
  Token opcional: variável RETENTION_API_TOKEN (Authorization: Bearer).
Uso: python n8n/tools/fluxo_21_retencao.py n8n/workflows
"""
import json, os, sys

sys.path.insert(0, os.path.dirname(__file__))
from ajustes_cobertura import _uid, _nos, _sub, _ligar, _code, _pg, ID_00  # noqa: E402

ID_21 = "q21AnaliseRetenc"

PENDENTES = """SELECT t.id AS ticket_id, t.short_code, t.company_id, c.name AS empresa, c.slug, b.mode,
       floor(extract(epoch FROM now() - t.created_at) / 60)::int AS idade_min,
       COALESCE(pa.display_name, '') AS consultor, COALESCE(og.name, '') AS grupo,
       api.url AS api_url, k.group_id AS dest_group_id, k.destination_jid AS dest_jid,
       (SELECT string_agg(COALESCE(m.text, m.caption, ''), E'\\n' ORDER BY m.message_timestamp, m.id)
          FROM ticket_messages tm JOIN messages m ON m.company_id = tm.company_id AND m.id = tm.message_id
         WHERE tm.company_id = t.company_id AND tm.ticket_id = t.id) AS mensagens,
       substring(k.text from 'Resumo: ([^\\n]*)') AS resumo
FROM tickets t
JOIN companies c ON c.id = t.company_id AND c.active
JOIN batches b ON b.company_id = t.company_id AND b.id = t.batch_id
JOIN LATERAL (SELECT cc.value #>> '{}' AS url FROM company_config cc
               WHERE cc.company_id = t.company_id AND cc.key = 'retention_api_url') api ON nullif(btrim(api.url), '') IS NOT NULL
JOIN LATERAL (SELECT o.group_id, o.destination_jid, o.text FROM outbox o
               WHERE o.company_id = t.company_id AND o.ticket_id = t.id AND o.type = 'human_card' AND o.state IN ('sent', 'simulated', 'pending', 'reserved')
               ORDER BY o.id DESC LIMIT 1) k ON true
LEFT JOIN wa_groups og ON og.company_id = t.company_id AND og.id = t.group_id
LEFT JOIN participants pa ON pa.company_id = t.company_id AND pa.id = t.participant_id
WHERE t.intent = 'cancellation' AND t.created_at > now() - interval '1 day'
  AND NOT EXISTS (SELECT 1 FROM outbox x WHERE x.company_id = t.company_id AND x.key = 'retention:' || t.id)
ORDER BY t.id LIMIT 10;"""

MONTAR_PEDIDO = """// Corpo enviado à API de análise de retenção. Identificadores achados nas mensagens do pedido.
const r = $json;
const txt = String(r.mensagens || '');
const placa = ((txt.toUpperCase().match(/\\b[A-Z]{3}-?\\d[A-Z0-9]\\d{2}\\b/) || [])[0] || '').replace('-', '') || null;
const nums = (txt.match(/(?<!\\d)\\d{2,3}\\.?\\d{3}\\.?\\d{3}[\\/.-]?\\d{0,4}-?\\d{2}(?!\\d)/g) || []).map(x => x.replace(/\\D/g, ''));
const cpf = nums.find(n => n.length === 11) || null;
const cnpj = nums.find(n => n.length === 14) || null;
return { json: { ...r, associado: { placa, cpf, cnpj },
  body: { origem: 'cobranca-bot', tipo: 'cancelamento',
          empresa: { id: Number(r.company_id), slug: r.slug, nome: r.empresa },
          associado: { placa, cpf, cnpj },
          pedido: { id: Number(r.ticket_id), codigo: r.short_code, consultor: r.consultor, grupo: r.grupo,
                    resumo: r.resumo || null, mensagens: txt.slice(0, 2000) } } } };"""

MONTAR_ANALISE = """// Texto para o setor de Retenção. Lê campos comuns (recomendacao, pontuacao, resumo, motivos) e mostra o resto
// como "Campo: valor", para funcionar com o formato que a API do colega tiver.
const pedidos = $('Montar pedido de análise').all();
const out = [];
for (const [i, it] of $input.all().entries()) {
const r = pedidos[i].json;
const st = Number(it.json.statusCode || 0);
let b = it.json.body;
if (typeof b === 'string') { try { b = JSON.parse(b); } catch (e) { /* texto puro */ } }
const ok = st >= 200 && st < 300 && b && (typeof b === 'object' || typeof b === 'string');
if (!ok && Number(r.idade_min) < 10) continue;            // tenta de novo no próximo minuto
const ref = 'pedido #' + r.short_code + (r.associado.placa ? ' (placa ' + r.associado.placa + ')' : '');
const lbl = k => { const s = String(k).replace(/_/g, ' '); return s.charAt(0).toUpperCase() + s.slice(1); };
const fmt = v => (v && typeof v === 'object') ? JSON.stringify(v).slice(0, 300) : String(v);
const linhas = [];
if (!ok) {
  linhas.push('Análise de retenção do ' + ref + ': o sistema de análise não respondeu' + (st ? ' (erro ' + st + ')' : '') + '. Confiram direto nele antes de decidir.');
} else if (typeof b === 'string') {
  linhas.push('Análise de retenção do ' + ref + ':', b.slice(0, 3000));
} else {
  const dado = (b.data && typeof b.data === 'object' && !Array.isArray(b.data)) ? b.data : b;
  const usados = new Set();
  const pick = (...ks) => { for (const k of ks) if (dado[k] != null && dado[k] !== '') { usados.add(k); return dado[k]; } return null; };
  linhas.push('Análise de retenção do ' + ref + ':');
  const rec = pick('recomendacao', 'recomendação', 'recommendation', 'decisao', 'decisão', 'sugestao');
  const score = pick('pontuacao', 'pontuação', 'score', 'nota');
  const resumo = pick('resumo', 'summary', 'analise', 'análise', 'parecer');
  const motivos = pick('motivos', 'reasons', 'fatores', 'pontos');
  if (rec) linhas.push('Recomendação: ' + fmt(rec));
  if (score != null) linhas.push('Pontuação: ' + fmt(score));
  if (resumo) linhas.push(fmt(resumo));
  if (Array.isArray(motivos) && motivos.length) linhas.push('Motivos:\\n' + motivos.slice(0, 10).map(m => '- ' + fmt(m)).join('\\n'));
  for (const [k, v] of Object.entries(dado)) {
    if (usados.has(k) || v == null || v === '' || linhas.length > 30) continue;
    if (typeof v === 'object' && !Array.isArray(v)) {
      for (const [k2, v2] of Object.entries(v).slice(0, 15)) if (v2 != null && v2 !== '') linhas.push(lbl(k2) + ': ' + fmt(v2));
    } else linhas.push(lbl(k) + ': ' + fmt(v));
  }
}
out.push({ json: { ...r, texto: linhas.join('\\n').slice(0, 3500) } });
}
return out;"""

ENFILEIRAR = """SELECT enqueue_outbox($1::bigint, $2::text, 'retention_analysis', $3::text, 'retention:' || $4::text, $5::text,
                      $6::bigint, $4::bigint) AS outbox_id;"""


def fluxo_21():
    agenda = {"parameters": {"rule": {"interval": [{"field": "minutes", "minutesInterval": 1}]}},
              "id": _uid("21/agenda"), "name": "A cada minuto", "type": "n8n-nodes-base.scheduleTrigger",
              "typeVersion": 1.2, "position": [0, 0]}
    pend = _pg("Cancelamentos sem análise", PENDENTES, None, [220, 0])
    montar = _code("Montar pedido de análise", MONTAR_PEDIDO, [440, 0])
    api = {"parameters": {"method": "POST", "url": "={{ $json.api_url }}", "sendHeaders": True,
                          "headerParameters": {"parameters": [{"name": "={{ $env.RETENTION_API_TOKEN ? 'Authorization' : 'X-Origem' }}",
                                                               "value": "={{ $env.RETENTION_API_TOKEN ? 'Bearer ' + $env.RETENTION_API_TOKEN : 'cobranca-bot' }}"}]},
                          "sendBody": True, "specifyBody": "json", "jsonBody": "={{ JSON.stringify($json.body) }}",
                          "options": {"response": {"response": {"fullResponse": True, "neverError": True, "responseFormat": "autodetect"}},
                                      "timeout": 20000}},
           "id": _uid("21/api"), "name": "API de análise de retenção", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
           "position": [660, 0], "onError": "continueRegularOutput", "alwaysOutputData": True}
    analise = _code("Montar análise", MONTAR_ANALISE, [880, 0], each=False)
    enf = _pg("Enviar análise ao setor", ENFILEIRAR,
              "={{ [$json.company_id, $json.dest_jid, $json.texto, $json.ticket_id, $json.mode, $json.dest_group_id] }}", [1100, 0])
    d = {"id": ID_21, "name": "21 - Analise de retencao", "active": False, "pinData": {},
         "nodes": [agenda, pend, montar, api, analise, enf], "connections": {},
         "settings": {"executionOrder": "v1", "timezone": "America/Sao_Paulo", "saveManualExecutions": False,
                      "saveDataErrorExecution": "all", "saveDataSuccessfulExecution": "none", "errorWorkflow": ID_00}}
    _ligar(d, "A cada minuto", "Cancelamentos sem análise")
    _ligar(d, "Cancelamentos sem análise", "Montar pedido de análise")
    _ligar(d, "Montar pedido de análise", "API de análise de retenção")
    _ligar(d, "API de análise de retenção", "Montar análise")
    _ligar(d, "Montar análise", "Enviar análise ao setor")
    return d


def ajustar_03(d):
    nos = _nos(d)
    vp = nos["Validar decisões"]["parameters"]
    if "TEMA_INTENT" not in vp["jsCode"]:
        js = _sub(vp["jsCode"], "const INTENT_DB = {",
                  "const TEMA_INTENT = { tema_cancelamento: 'cancellation', tema_vencimento: 'due_date_change', tema_reembolso: 'refund',\n"
                  "  tema_novo_contrato: 'new_contract', tema_pagamento_nao_baixado: 'payment_not_posted' };\nconst INTENT_DB = {", "03/intent")
        js = _sub(js, "intent: INTENT_DB[o.intencao] || null,", "intent: TEMA_INTENT[motivo] || INTENT_DB[o.intencao] || null,", "03/intent")
        vp["jsCode"] = js
    cp = nos["Card para a equipe (resumo)"]["parameters"]
    q = cp["query"]
    if "tema_cancelamento" not in q:
        q = _sub(q, "             OR ('registration' = ANY(wg.roles) AND p.d->>'reason' = 'tema_termo_filiacao'))\n",
                 "             OR ('registration' = ANY(wg.roles) AND p.d->>'reason' = 'tema_termo_filiacao')\n"
                 "             OR ('retention' = ANY(wg.roles) AND p.d->>'reason' = 'tema_cancelamento'))\n", "03/card")
        q = _sub(q, "               ('registration' = ANY(wg.roles) AND p.d->>'reason' = 'tema_termo_filiacao') DESC, wg.id LIMIT 1),",
                 "               ('registration' = ANY(wg.roles) AND p.d->>'reason' = 'tema_termo_filiacao') DESC,\n"
                 "               ('retention' = ANY(wg.roles) AND p.d->>'reason' = 'tema_cancelamento') DESC, wg.id LIMIT 1),", "03/card")
        q = _sub(q, "WHEN p.d->>'reason' = 'tema_termo_filiacao' THEN",
                 "WHEN p.d->>'reason' = 'tema_cancelamento' THEN 'Pedido de CANCELAMENTO. Vejam se vale reter (a análise de retenção vem logo abaixo, se configurada).' "
                 "WHEN p.d->>'reason' = 'tema_termo_filiacao' THEN", "03/card")
        cp["query"] = q


if __name__ == "__main__":
    pasta = sys.argv[1]
    caminho = os.path.join(pasta, "03-processar-lote-ia.json")
    d = json.load(open(caminho, encoding="utf-8"))
    antes = json.dumps(d, sort_keys=True)
    ajustar_03(d)
    if json.dumps(d, sort_keys=True) != antes:
        with open(caminho, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=2)
        print("ajustado 03-processar-lote-ia.json")
    d = fluxo_21()
    with open(os.path.join(pasta, "21-analise-de-retencao.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=2)
    print("ok 21-analise-de-retencao", len(d["nodes"]), "nos")
