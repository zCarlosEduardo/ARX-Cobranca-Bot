"""Cobertura dos pedidos que o bot nao tratava (docs/12 secao 12). Depende da migracao 0013.

1. Codigo do dia: fluxo 17 le o site uma vez por dia e guarda em daily_codes. O 03 ganha a acao
   `codigo_do_dia` (responde so o codigo, nunca o site) e o 11 passa a usar o 17 na revistoria.
2. CPF x CNPJ: CNPJ (14 digitos, com digito verificador) vira identificador proprio; o 06 consulta o SGA
   pelo mesmo caminho do CPF.
3. Evento/guincho: tema `evento` no humano. O card sai URGENTE no grupo com papel `events` (ou `attendance`),
   com quem pediu e os dados coletados; a resposta ao consultor e da IA.
4. Outra associacao: "esse e da Protegercar" encerra o pedido aberto (cancelar_pedido) ou e ignorado.
5. Pedido antigo: o contexto traz o HISTORICO DO ASSOCIADO (90 dias, pela placa/CPF/CNPJ ou pela mensagem
   citada). Nova acao `responder` (responde com base no historico; vira `saudacao` no roteamento).
   Se depende da equipe, vai para humano no ticket antigo, com resumo.
6. Audio e imagem: fluxo 18 roda antes do 03 ler o lote. Audio e transcrito; imagem e descrita e
   classificada (revistoria, comprovante, boleto, print...). Foto de revistoria vai para o sistema terceiro
   configurado em company_config.inspection_vendor_webhook (se houver).

Uso direto: python -I n8n/tools/ajustes_cobertura.py n8n/workflows    (idempotente)"""
import json, os, sys, uuid

ID_17, ID_18 = "q17CodigoDoDia01", "q18EntenderMidia"
ID_00 = "hGwryb4Wx8GIuiC0"
CRED_PG = {"postgres": {"id": "63ndrBWF2TyrXS6B", "name": "Postgres account"}}
CRED_OPENAI = {"httpBearerAuth": {"id": "4WeEKAxENGqEtUmv", "name": "API GPT Jorge"}}
CRED_EVO = {"httpHeaderAuth": {"id": "mrUahWM22GqqzF3F", "name": "Evolution apikey"}}
MARCA = "/* cobertura-v1 */"


def _uid(seed):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "cobranca-bot/cobertura/" + seed))


def _nos(d):
    return {n["name"]: n for n in d["nodes"]}


def _sub(texto, a, b, rotulo):
    assert a in texto, "trecho nao encontrado em " + rotulo + ": " + a[:70]
    return texto.replace(a, b, 1)


def _ligar(d, origem, destino, saida=0):
    con = d["connections"].setdefault(origem, {"main": []})["main"]
    while len(con) <= saida:
        con.append([])
    con[saida] = [{"node": destino, "type": "main", "index": 0}]


def _exec(nome, wid, wnome, entradas, pos, wait=True, mode=None):
    schema = [{"id": k, "displayName": k, "required": False, "defaultMatch": False, "display": True,
               "canBeUsedToMatch": True, "type": "number", "removed": False} for k in entradas]
    p = {"workflowId": {"__rl": True, "value": wid, "mode": "list", "cachedResultUrl": "/workflow/" + wid, "cachedResultName": wnome},
         "workflowInputs": {"mappingMode": "defineBelow", "value": entradas, "matchingColumns": list(entradas), "schema": schema,
                            "attemptToConvertTypes": True, "convertFieldsToString": False},
         "options": {"waitForSubWorkflow": wait}}
    if mode:
        p["mode"] = mode
    return {"parameters": p, "id": _uid(nome), "name": nome, "type": "n8n-nodes-base.executeWorkflow", "typeVersion": 1.2, "position": pos}


def _code(nome, js, pos, each=True):
    p = {"jsCode": js}
    if each:
        p["mode"] = "runOnceForEachItem"
    return {"parameters": p, "id": _uid(nome), "name": nome, "type": "n8n-nodes-base.code", "typeVersion": 2, "position": pos}


def _pg(nome, query, repl, pos, **extra):
    n = {"parameters": {"operation": "executeQuery", "query": query, "options": {"queryReplacement": repl} if repl else {}},
         "id": _uid(nome), "name": nome, "type": "n8n-nodes-base.postgres", "typeVersion": 2.8, "position": pos, "credentials": CRED_PG}
    n.update(extra)
    return n


def _se(nome, expr, pos):
    return {"parameters": {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                                          "conditions": [{"id": _uid(nome + "/c"), "leftValue": expr,
                                                          "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                                          "combinator": "and"}, "options": {}},
            "id": _uid(nome), "name": nome, "type": "n8n-nodes-base.if", "typeVersion": 2.2, "position": pos}


# ---------------------------------------------------------------- 03: prompt
PROMPT_ACOES_NOVAS = """- codigo_do_dia: a pessoa pede o código do dia ("me manda o código do dia", "qual o código de hoje?"), sem enviar fotos ou vídeo. resposta = null: o sistema responde só com o código. Nunca escreva o site nem link.
- responder: a pessoa pergunta algo que você consegue responder SÓ com o que está no contexto, principalmente sobre um pedido antigo que aparece no HISTÓRICO DO ASSOCIADO com resposta ("já tiveram retorno?", "foi feito o cancelamento desse?"). Responda o que o histórico mostra (o que foi respondido e quando), sem inventar e sem prometer nada novo. Se o histórico não tiver a resposta, ou se o pedido antigo ainda depende da equipe, NÃO use responder: use humano com o ticket_id do pedido antigo (se houver) e um resumo_equipe dizendo que o consultor está cobrando retorno do pedido de tal data. Se não houver histórico e faltar o associado, use pedir_dados e peça a placa, o CPF ou o CNPJ.
"""

PROMPT_REGRAS_NOVAS = """
Identificadores: CPF (pessoa) aparece como [CPF final NN] e CNPJ (empresa, 14 dígitos) como [CNPJ final NN]. O CNPJ vale como identificador do associado, igual ao CPF: com ele dá para consultar. Nunca confunda um com o outro.
Áudio e imagem: o áudio chega transcrito ("[áudio transcrito] ...") e deve ser tratado como texto. A imagem chega com uma descrição ("[imagem: ...]"): foto do veículo é material de revistoria; comprovante, boleto ou print de sistema são informação do pedido (use para entender, nunca repita valores ou dados pessoais na resposta).
Outra associação: o grupo atende só a {empresa}. Se a pessoa avisa que o associado ou o veículo é de OUTRA associação ("esse é da Protegercar", "não é da {empresa}", "me enganei de associação"), use cancelar_pedido no pedido aberto dele, com uma resposta curta e gentil; se não houver pedido aberto, use ignorar. Nunca consulte associado de outra associação.
Evento: acidente, batida, colisão, roubo, furto, incêndio, alagamento, pane, guincho ou reboque é URGENTE: humano com tema evento. Na resposta, diga que acionou a equipe com prioridade e, se faltar, peça na mesma frase a placa (ou CPF) e onde o veículo está. Em resumo_equipe escreva o que aconteceu, o associado ou placa, o local e o contato, se informados.
"""


def ajustar_03_prompt(d):
    n = _nos(d)["Preparar prompt"]
    js = n["parameters"]["jsCode"]
    if MARCA in js:
        return
    r = "03/Preparar prompt"
    js = MARCA + "\n" + js
    js = _sub(js, "const RE_CPF = /\\d{3}\\.?\\d{3}\\.?\\d{3}-?\\d{2}/g;",
              "const RE_CNPJ = /(?<!\\d)\\d{2}\\.?\\d{3}\\.?\\d{3}\\/?\\d{4}-?\\d{2}(?!\\d)/g;\n"
              "const RE_CPF = /(?<![\\d\\/])\\d{3}\\.?\\d{3}\\.?\\d{3}-?\\d{2}(?![\\d\\/])/g;", r)
    js = _sub(js, ".replace(RE_CPF, m => '[CPF final '",
              ".replace(RE_CNPJ, m => '[CNPJ final ' + m.replace(/\\D/g, '').slice(-2) + ']').replace(RE_CPF, m => '[CPF final '", r)
    # achados: CNPJ conta como identificador
    js = _sub(js, "  const reCpf = /(?<!\\d)\\d{3}\\.?\\d{3}\\.?\\d{3}-?\\d{2}(?!\\d)/g;\n  const cpf = reCpf.test(semEm);",
              "  const cnpj = /(?<!\\d)\\d{2}\\.?\\d{3}\\.?\\d{3}\\/?\\d{4}-?\\d{2}(?!\\d)/.test(semEm);\n"
              "  const reCpf = /(?<!\\d)\\d{3}\\.?\\d{3}\\.?\\d{3}-?\\d{2}(?!\\d)/g;\n  const cpf = reCpf.test(semEm) || cnpj;", r)
    js = _sub(js, "if (!placa && !cpf) falta.push('a placa ou o CPF do associado');",
              "if (!placa && !cpf) falta.push('a placa, o CPF ou o CNPJ do associado');", r)
    # historico do associado (pedido antigo)
    js = _sub(js, "const gc = (ctx.ctx && typeof ctx.ctx === 'object') ? ctx.ctx : {};",
              """const histA = Array.isArray(ctx.hist_assoc) ? ctx.hist_assoc : [];
const ESTADO_TXT = { finished: 'concluído', replied: 'respondido', cancelled: 'cancelado', expired: 'expirado', awaiting_human: 'com a equipe', awaiting_data: 'aguardando dados', awaiting_inspection: 'aguardando revistoria', querying: 'em consulta', awaiting_sga: 'aguardando o sistema', new: 'novo' };
const histTxt = histA.map(h => {
  tickets[String(h.id)] = { estado: h.estado, destino: h.destino, faltando: null, aberto: false, textos: h.textos || [], meu: false, historico: true };
  return 'ticket ' + h.id + ' | ' + h.quando + ' | assunto: ' + (h.intencao || '-') + ' | ' + (ESTADO_TXT[h.estado] || h.estado) + (h.resultado ? ' (' + h.resultado + ')' : '')
    + (h.tipo_id ? ' | ' + h.tipo_id + ' final ' + h.final_id : '') + ' | pediram: ' + (h.textos || []).map(x => '"' + mask(x) + '"').join(' / ')
    + (h.ultima_resposta ? ' | última resposta do robô: "' + mask(h.ultima_resposta) + '"' : '')
    + (h.resposta_equipe ? ' | última resposta da equipe: "' + mask(h.resposta_equipe) + '"' : '');
}).join('\\n') || '(nenhum)';
const gc = (ctx.ctx && typeof ctx.ctx === 'object') ? ctx.ctx : {};""", r)
    js = _sub(js, "'\\n\\nASSOCIADOS CONSULTADOS NO GRUPO (L1 = mais recente):\\n'",
              "'\\n\\nHISTÓRICO DO ASSOCIADO (pedidos anteriores do mesmo associado ou da mensagem citada, até 90 dias):\\n' + histTxt + '\\n\\nASSOCIADOS CONSULTADOS NO GRUPO (L1 = mais recente):\\n'", r)
    # regras e acoes
    js = _sub(js, "\nAs mensagens de um mesmo pedido podem vir separadas",
              PROMPT_REGRAS_NOVAS.replace("{empresa}", "${empresa}") + "As mensagens de um mesmo pedido podem vir separadas", r)
    js = _sub(js, "- enviar_revistoria: a pessoa envia fotos ou vídeo", PROMPT_ACOES_NOVAS + "- enviar_revistoria: a pessoa envia fotos ou vídeo", r)
    js = _sub(js, "cadastro_geral (dúvida de cadastro sem dado completo) ou outro.",
              "cadastro_geral (dúvida de cadastro sem dado completo), evento (acidente, roubo, pane, guincho: urgente) ou outro.", r)
    js = _sub(js, "pedido de boleto, segunda via ou situação de um associado, COM placa ou CPF no texto",
              "pedido de boleto, segunda via ou situação de um associado, COM placa, CPF ou CNPJ no texto", r)
    js = _sub(js, "\nSobre boleto novo:",
              """
13) Outra associação
Consultor: "Bom dia boleto por gentileza" (encaminha um vídeo)
Atendente: "Poderia nos encaminhar CPF ou nome completo?"
Consultor: "Perdão, esse é da Protegercar"
Atendente: "Sem problemas."
-> cancelar_pedido no pedido aberto, resposta curta. Nunca consulte.

14) Pedido antigo
Consultor: "Esse CNPJ: um tempo atrás pedimos a alteração da data de um dos veículos. Conseguem informar por que não foi alterado?"
-> Olhe o HISTÓRICO DO ASSOCIADO. Com a resposta lá: responder. Sem resposta ou ainda com a equipe: humano, com resumo do que foi pedido e quando.

Sobre boleto novo:""", r)
    n["parameters"]["jsCode"] = js


# ---------------------------------------------------------------- 03: validacao
def ajustar_03_validar(d):
    n = _nos(d)["Validar decisões"]
    js = n["parameters"]["jsCode"]
    if MARCA in js:
        return
    r = "03/Validar decisões"
    js = MARCA + "\n" + js
    js = _sub(js, "'enviar_revistoria', 'cancelar_pedido'];", "'enviar_revistoria', 'cancelar_pedido', 'codigo_do_dia', 'responder'];", r)
    js = _sub(js, "const RE_CPF = /(?<!\\d)\\d{3}\\.?\\d{3}\\.?\\d{3}-?\\d{2}(?!\\d)/g;",
              "const RE_CNPJ = /(?<!\\d)\\d{2}\\.?\\d{3}\\.?\\d{3}\\/?\\d{4}-?\\d{2}(?!\\d)/g;\n"
              "const RE_CPF = /(?<![\\d\\/])\\d{3}\\.?\\d{3}\\.?\\d{3}-?\\d{2}(?![\\d\\/])/g;", r)
    js = _sub(js, "const nrm = s =>",
              """const cnpjOk = c => {
  if (c.length !== 14 || /^(\\d)\\1{13}$/.test(c)) return false;
  const dv = k => { const w = k === 12 ? [5,4,3,2,9,8,7,6,5,4,3,2] : [6,5,4,3,2,9,8,7,6,5,4,3,2]; let s = 0; for (let i = 0; i < k; i++) s += +c[i] * w[i]; const r = s % 11; return r < 2 ? 0 : 11 - r; };
  return dv(12) === +c[12] && dv(13) === +c[13];
};
const nrm = s =>""", r)
    js = _sub(js, "  cadastro_geral: { reason: 'consulta_humano', texto:",
              "  evento: { reason: 'consulta_humano', texto: null },\n  cadastro_geral: { reason: 'consulta_humano', texto:", r)
    js = _sub(js, """  const semEmail = t.replace(RE_EMAIL, ' ');
  const cpfs = uniq([...semEmail.matchAll(RE_CPF)].map(m => m[0].replace(/\\D/g, '')));
  const semCpf = semEmail.replace(RE_CPF, ' ');""",
              """  const semEmail0 = t.replace(RE_EMAIL, ' ');
  const cnpjs = uniq([...semEmail0.matchAll(RE_CNPJ)].map(m => m[0].replace(/\\D/g, '')));
  const semEmail = semEmail0.replace(RE_CNPJ, ' ');
  const cpfs = uniq([...semEmail.matchAll(RE_CPF)].map(m => m[0].replace(/\\D/g, '')));
  const semCpf = semEmail.replace(RE_CPF, ' ');""", r)
    js = _sub(js, "  return { emails, cpfs, placas, tels };", "  return { emails, cpfs, placas, tels, cnpjs };", r)
    # resposta da IA nao pode trazer CNPJ
    js = _sub(js, "|| new RegExp(RE_CPF.source).test(r) ||", "|| new RegExp(RE_CPF.source).test(r) || new RegExp(RE_CNPJ.source).test(r) ||", r)
    # pedir_dados: CNPJ conta como identificador
    js = _sub(js, "        const temId = x2.placas.length >= 1 || x2.cpfs.length >= 1;",
              "        const temId = x2.placas.length >= 1 || x2.cpfs.length >= 1 || x2.cnpjs.length >= 1;", r)
    js = _sub(js, "      if (!x0.placas.length && !x0.cpfs.length &&", "      if (!x0.placas.length && !x0.cpfs.length && !x0.cnpjs.length &&", r)
    # consultar: CNPJ valido vira identificador
    js = _sub(js, """        const cpfsOk = x.cpfs.filter(cpfOk), cpfsRuins = x.cpfs.filter(c => !cpfOk(c));
        const ids = [...x.placas.map(v => ({ type: 'plate', value: v })), ...cpfsOk.map(v => ({ type: 'cpf', value: v }))];""",
              """        const cpfsOk = x.cpfs.filter(cpfOk), cpfsRuins = x.cpfs.filter(c => !cpfOk(c));
        const cnpjsOk = x.cnpjs.filter(cnpjOk), cnpjsRuins = x.cnpjs.filter(c => !cnpjOk(c));
        const ids = [...x.placas.map(v => ({ type: 'plate', value: v })), ...cpfsOk.map(v => ({ type: 'cpf', value: v })), ...cnpjsOk.map(v => ({ type: 'cnpj', value: v }))];""", r)
    js = _sub(js, "          respostaFixa = cpfsRuins.length ? 'Esse CPF não parece válido. Pode conferir os números e enviar de novo?'",
              "          respostaFixa = cnpjsRuins.length ? 'Esse CNPJ não parece válido. Pode conferir os números e enviar de novo?'\n"
              "            : cpfsRuins.length ? 'Esse CPF não parece válido. Pode conferir os números e enviar de novo?'", r)
    js = _sub(js, "            : 'Para consultar, informe a placa ou o CPF do associado.');",
              "            : 'Para consultar, informe a placa, o CPF ou o CNPJ do associado.');", r)
    js = _sub(js, "        const temId = x.placas.length === 1 || x.cpfs.length === 1;",
              "        const temId = x.placas.length === 1 || x.cpfs.length === 1 || x.cnpjs.length === 1;", r)
    # novas acoes
    js = _sub(js, "    if (acao === 'cancelar_pedido') {",
              """    if (acao === 'responder') {
      // resposta com base no historico: sai pelo caminho da saudacao (so texto). Sem texto, a equipe decide.
      if (!p.resposta || !String(p.resposta).trim()) { acao = 'humano'; motivo = 'responder_sem_texto'; }
      else { acao = 'saudacao'; motivo = 'resposta_historico'; }
    }
    if (acao === 'codigo_do_dia') { p.resposta = null; intencao = null; tid = null; }
    if (acao === 'cancelar_pedido') {""", r)
    # pedido antigo: humano/complemento no ticket do historico e permitido; cancelar nao
    js = _sub(js, "      if (!t || !['awaiting_data', 'awaiting_inspection', 'awaiting_human', 'new'].includes(t.estado)) {",
              "      if (!t || t.historico || !['awaiting_data', 'awaiting_inspection', 'awaiting_human', 'new'].includes(t.estado)) {", r)
    n["parameters"]["jsCode"] = js


# ---------------------------------------------------------------- 03: contexto com historico
def ajustar_03_contexto(d):
    n = _nos(d)["Montar contexto"]
    q = n["parameters"]["query"]
    if "hist_assoc" in q:
        return
    r = "03/Montar contexto"
    q = _sub(q, "OR (t.id IN (SELECT id FROM cited) AND t.updated_at > now() - make_interval(hours => win.h))))",
             "OR (t.id IN (SELECT id FROM cited) AND t.updated_at > now() - make_interval(hours => win.h)))\n"
             "    AND t.id NOT IN (SELECT id FROM hist_t))", r)
    q = _sub(q, "win AS (",
             r"""ids AS (
  SELECT DISTINCT x.tp, x.v FROM (
    SELECT 'cnpj' AS tp, regexp_replace(r[1], '\D', '', 'g') AS v
      FROM hist h, regexp_matches(COALESCE(h.texto, ''), '(?<![0-9])([0-9]{2}\.?[0-9]{3}\.?[0-9]{3}/?[0-9]{4}-?[0-9]{2})(?![0-9])', 'g') r
    UNION ALL
    SELECT 'cpf', regexp_replace(r[1], '\D', '', 'g')
      FROM hist h, regexp_matches(COALESCE(h.texto, ''), '(?<![0-9./])([0-9]{3}\.?[0-9]{3}\.?[0-9]{3}-?[0-9]{2})(?![0-9/])', 'g') r
    UNION ALL
    SELECT 'plate', replace(upper(r[1]), '-', '')
      FROM hist h, regexp_matches(COALESCE(h.texto, ''), '(?<![A-Za-z0-9])([A-Za-z]{3}-?[0-9][A-Za-z0-9][0-9]{2})(?![A-Za-z0-9])', 'g') r) x
  WHERE NULLIF($5::text, '') IS NOT NULL),
hist_t AS (
  SELECT t.id FROM tickets t
  WHERE t.company_id = $1::bigint AND t.batch_id <> $2::bigint AND t.created_at > now() - interval '90 days'
    AND (t.identifier_hmac IN (SELECT encode(hmac($1::bigint::text || ':' || ids.tp || ':' || ids.v, $5::text, 'sha256'), 'hex') FROM ids)
         OR (t.id IN (SELECT id FROM cited) AND t.updated_at <= now() - interval '4 hours'))
  ORDER BY t.id DESC LIMIT 6),
ha AS (
  SELECT t.id, to_char(t.created_at AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY') AS quando, t.intent AS intencao, t.destination AS destino,
         t.state AS estado, t.result AS resultado, t.identifier_type AS tipo_id, t.identifier_last AS final_id,
         (SELECT COALESCE(jsonb_agg(z.tx), '[]'::jsonb) FROM (
            SELECT left(COALESCE(m.text, m.caption), 200) AS tx FROM ticket_messages tm JOIN messages m ON m.company_id = tm.company_id AND m.id = tm.message_id
             WHERE tm.company_id = t.company_id AND tm.ticket_id = t.id AND COALESCE(m.text, m.caption) IS NOT NULL
             ORDER BY m.message_timestamp, m.id LIMIT 3) z) AS textos,
         (SELECT left(o.text, 300) FROM outbox o WHERE o.company_id = t.company_id AND o.ticket_id = t.id AND o.type = 'reply'
             AND o.state IN ('sent', 'simulated') ORDER BY o.id DESC LIMIT 1) AS ultima_resposta,
         (SELECT left(COALESCE(m.text, m.caption), 300) FROM ticket_events e JOIN messages m ON m.company_id = e.company_id AND m.id = e.message_id
           WHERE e.company_id = t.company_id AND e.ticket_id = t.id AND e.type = 'attendant_reply' ORDER BY e.id DESC LIMIT 1) AS resposta_equipe
  FROM tickets t WHERE t.id IN (SELECT id FROM hist_t)),
win AS (""", r)
    q = _sub(q, "       (SELECT COALESCE(jsonb_agg(to_jsonb(lk) ORDER BY lk.id DESC), '[]'::jsonb) FROM lk) AS lookups_ctx;",
             "       (SELECT COALESCE(jsonb_agg(to_jsonb(lk) ORDER BY lk.id DESC), '[]'::jsonb) FROM lk) AS lookups_ctx,\n"
             "       (SELECT COALESCE(jsonb_agg(to_jsonb(ha) ORDER BY ha.id DESC), '[]'::jsonb) FROM ha) AS hist_assoc;", r)
    n["parameters"]["query"] = q
    n["parameters"]["options"]["queryReplacement"] = (
        "={{ [$json.company_id, $json.batch_id, $json.group_id, $json.participant_id, $env.IDENTIFIER_HMAC_KEY ?? ''] }}")


# ---------------------------------------------------------------- 03: card urgente de evento
def ajustar_03_card(d):
    n = _nos(d)["Card para a equipe (resumo)"]
    q = n["parameters"]["query"]
    if "tema_evento" in q:
        return
    r = "03/Card"
    q = _sub(q, "WHERE wg.company_id = (p.d->>'company_id')::bigint AND wg.active AND 'attendance' = ANY(wg.roles) ORDER BY wg.id LIMIT 1),",
             "WHERE wg.company_id = (p.d->>'company_id')::bigint AND wg.active\n"
             "        AND ('attendance' = ANY(wg.roles) OR ('events' = ANY(wg.roles) AND p.d->>'reason' = 'tema_evento'))\n"
             "      ORDER BY ('events' = ANY(wg.roles) AND p.d->>'reason' = 'tema_evento') DESC, wg.id LIMIT 1),", r)
    q = _sub(q, "p_text := 'Pessoal, preciso de uma ajuda com um pedido.' || E'\\n'",
             "p_text := CASE WHEN p.d->>'reason' = 'tema_evento' THEN 'URGENTE: evento / guincho. Por favor, assumam agora.' "
             "ELSE 'Pessoal, preciso de uma ajuda com um pedido.' END || E'\\n'", r)
    n["parameters"]["query"] = q


# ---------------------------------------------------------------- 03: acao codigo_do_dia e fluxo 18 antes do lote
RESPOSTA_CODIGO = """// Resposta ao consultor com o código do dia (nunca o site). Sem código: avisa e a equipe é alertada pelo card.
const dec = $('Para cada decisão').item.json;
const r = $json;
const reply = r.codigo_ok && r.codigo_dia
  ? 'O código do dia de hoje é ' + r.codigo_dia + '.'
  : 'Não consegui pegar o código do dia agora. Já pedi para a equipe te passar.';
return { json: { ...dec, reply, reason: r.codigo_ok ? null : 'erro_codigo_dia' } };"""


def ajustar_03_fluxos(d):
    nos = _nos(d)
    if "Código do dia (fluxo 17)" in nos:
        return
    # Qual ação?: nova saida antes do fallback (ignorar)
    sw = nos["Qual ação?"]
    regras = sw["parameters"]["rules"]["values"]
    modelo = json.loads(json.dumps(regras[-1]))
    modelo["outputKey"] = "código do dia"
    for c in modelo["conditions"]["conditions"]:
        c["rightValue"] = "codigo_do_dia"
        c["id"] = _uid("regra-codigo")
    regras.append(modelo)
    saidas = d["connections"]["Qual ação?"]["main"]
    fallback = saidas[len(regras) - 1]               # o fallback estava no indice antigo de len(regras)-1
    saidas[len(regras) - 1] = [{"node": "Código do dia (fluxo 17)", "type": "main", "index": 0}]
    saidas.append(fallback)
    x, y = sw["position"]
    d["nodes"].append(_exec("Código do dia (fluxo 17)", ID_17, "17 - Codigo do dia", {"origem": "=03"}, [x + 260, y + 900], mode="each"))
    d["nodes"][-1]["parameters"]["workflowInputs"]["schema"][0]["type"] = "string"
    d["nodes"].append(_code("Resposta com o código do dia", RESPOSTA_CODIGO, [x + 520, y + 900]))
    _ligar(d, "Código do dia (fluxo 17)", "Resposta com o código do dia")
    _ligar(d, "Resposta com o código do dia", "Tem resposta para o consultor?")
    # fluxo 18 (entender audio/imagem) antes de carregar o lote
    ent = nos["Entrada"]
    ex, ey = ent["position"]
    n18 = _exec("Entender mídias (fluxo 18)", ID_18, "18 - Entender midia", {"batch_id": "={{ $json.batch_id }}"}, [ex + 120, ey - 200])
    n18["alwaysOutputData"] = True
    n18["onError"] = "continueRegularOutput"
    d["nodes"].append(n18)
    _ligar(d, "Entrada", "Entender mídias (fluxo 18)")
    _ligar(d, "Entender mídias (fluxo 18)", "Carregar lote")
    _ligar(d, "Entender mídias (fluxo 18)", "Carregar lote", 1)   # o 18 nunca pode deixar o lote sem seguir
    nos["Carregar lote"]["parameters"]["options"]["queryReplacement"] = "={{ [$('Entrada').first().json.batch_id] }}"


# ---------------------------------------------------------------- 06: CNPJ pelo caminho do CPF
def ajustar_06_cnpj(d):
    n = _nos(d)["Validar entrada"]
    js = n["parameters"]["jsCode"]
    if "cnpjOk" in js:
        return
    r = "06/Validar entrada"
    js = _sub(js, "const t = String(e.lookup_type || '').toLowerCase().trim();",
              """const cnpjOk = c => {
  if (c.length !== 14 || /^(\\d)\\1{13}$/.test(c)) return false;
  const dv = k => { const w = k === 12 ? [5,4,3,2,9,8,7,6,5,4,3,2] : [6,5,4,3,2,9,8,7,6,5,4,3,2]; let s = 0; for (let i = 0; i < k; i++) s += +c[i] * w[i]; const r = s % 11; return r < 2 ? 0 : 11 - r; };
  return dv(12) === +c[12] && dv(13) === +c[13];
};
const t0 = String(e.lookup_type || '').toLowerCase().trim();
const documento = t0 === 'cnpj' ? 'cnpj' : (t0 === 'cpf' ? 'cpf' : null);
const t = t0 === 'cnpj' ? 'cnpj' : t0;""", r)
    js = _sub(js, "} else if (tipo === 'cpf') {",
              "} else if (tipo === 'cnpj') {\n  valor = valor.replace(/\\D/g, '').padStart(14, '0');\n  ok = cnpjOk(valor);\n} else if (tipo === 'cpf') {", r)
    # o resto do 06 so conhece placa e cpf: o CNPJ segue pelo caminho do CPF (mesma rota do SGA)
    js = _sub(js, "return { json: { intencao: e.intent === 'payment_slip' ? 'boleto' : 'situacao', tipo, valor,",
              "return { json: { intencao: e.intent === 'payment_slip' ? 'boleto' : 'situacao', tipo: tipo === 'cnpj' ? 'cpf' : tipo, documento, valor,", r)
    n["parameters"]["jsCode"] = js


# ---------------------------------------------------------------- 11: codigo do dia pelo cache (fluxo 17)
EXTRAIR_11 = """// Código do dia vem do fluxo 17 (lido do site uma vez por dia e guardado em daily_codes).
const c = $('Gravar revistoria').item.json;
const r = $json;
return { json: { ...c, codigo_ok: !!(r.codigo_ok && r.codigo_dia), codigo_dia: r.codigo_dia || null, codigo_erro: r.codigo_ok ? null : (r.codigo_erro || 'codigo_indisponivel') } };"""


def ajustar_11_codigo(d):
    nos = _nos(d)
    ant = nos.get("Ler código do dia")
    if not ant or ant["type"].endswith("executeWorkflow"):
        return
    novo = _exec("Ler código do dia", ID_17, "17 - Codigo do dia", {"origem": "=11"}, ant["position"], mode="each")
    novo["parameters"]["workflowInputs"]["schema"][0]["type"] = "string"
    d["nodes"][d["nodes"].index(ant)] = novo
    nos["Extrair código do dia"]["parameters"]["jsCode"] = EXTRAIR_11


# ---------------------------------------------------------------- 17: codigo do dia
EXTRAIR_17 = """// Lê o "código do dia" do site (HTML simples). Sem a data de hoje => erro (nunca repassar código velho).
const r = $json;
const html = String(r.body || r.data || '');
const falha = (e) => ({ json: { ok: false, code: '', erro: e } });
if (!html || (r.statusCode && r.statusCode >= 400)) return falha('http_' + (r.statusCode || 'sem_resposta'));
const m = html.match(/aria-label="C[óo]digo do dia:\\s*([^"]+)"/i);
const codigo = m ? m[1].trim() : '';
if (!/^[A-Za-z0-9\\-]{1,12}$/.test(codigo)) return falha('codigo_nao_encontrado');
const hoje = new Intl.DateTimeFormat('pt-BR', { timeZone: 'America/Sao_Paulo', day: '2-digit', month: '2-digit', year: 'numeric' }).format(new Date());
const bloco = (html.match(/date-badge[^>]*>([\\s\\S]{0,200}?)<\\//i) || [])[1] || html;
const dt = (bloco.match(/(\\d{2})\\/(\\d{2})\\/(\\d{4})/) || html.match(/(\\d{2})\\/(\\d{2})\\/(\\d{4})/) || []);
if (!dt[0]) return falha('data_nao_encontrada');
if (dt[0] !== hoje) return falha('data_diferente_de_hoje');
return { json: { ok: true, code: codigo, erro: '' } };"""

GUARDAR_17 = """WITH x AS (SELECT $1::boolean AS ok, NULLIF($2::text, '') AS code, NULLIF($3::text, '') AS erro),
ins AS (
  INSERT INTO daily_codes (day, code)
  SELECT (now() AT TIME ZONE 'America/Sao_Paulo')::date, x.code FROM x WHERE x.ok AND x.code IS NOT NULL
  ON CONFLICT (day) DO UPDATE SET code = EXCLUDED.code, fetched_at = now()
  RETURNING code)
SELECT x.ok AS codigo_ok, COALESCE((SELECT code FROM ins), x.code) AS codigo_dia, x.erro AS codigo_erro, 'site' AS origem FROM x;"""


def fluxo_17():
    gat = {"parameters": {"workflowInputs": {"values": [{"name": "origem"}]}}, "id": _uid("17/entrada"), "name": "Entrada",
           "type": "n8n-nodes-base.executeWorkflowTrigger", "typeVersion": 1.1, "position": [0, 0]}
    cache = _pg("Código de hoje (cache)",
                "SELECT code FROM daily_codes WHERE day = (now() AT TIME ZONE 'America/Sao_Paulo')::date;", None, [220, 0],
                alwaysOutputData=True)
    tem = _se("Tem no cache?", "={{ !!$json.code }}", [440, 0])
    saida_cache = _code("Saída (cache)", "return { json: { codigo_ok: true, codigo_dia: $json.code, codigo_erro: null, origem: 'cache' } };", [660, -120])
    site = {"parameters": {"url": "https://codigododia.arxadm.com.br/",
                           "options": {"response": {"response": {"fullResponse": True, "neverError": True, "responseFormat": "text"}}, "timeout": 10000}},
            "id": _uid("17/site"), "name": "Ler o site do código", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
            "position": [660, 120], "retryOnFail": True, "maxTries": 2, "waitBetweenTries": 2000}
    extrair = _code("Extrair código", EXTRAIR_17, [880, 120])
    guardar = _pg("Guardar código do dia", GUARDAR_17, "={{ [$json.ok, $json.code, $json.erro] }}", [1100, 120])
    # Todo dia (de hora em hora, 06h-20h): guarda o código mesmo sem ninguém pedir, para o histórico do assistente
    # ("qual foi o código do dia 05/12?"). Com o código do dia já guardado, para no cache.
    agenda = {"parameters": {"rule": {"interval": [{"field": "cronExpression", "expression": "5 6-20 * * *"}]}},
              "id": _uid("17/agenda"), "name": "Todo dia (guardar histórico)", "type": "n8n-nodes-base.scheduleTrigger",
              "typeVersion": 1.2, "position": [0, 160]}
    nos = [gat, agenda, cache, tem, saida_cache, site, extrair, guardar]
    d = {"id": ID_17, "name": "17 - Codigo do dia", "active": False, "pinData": {}, "nodes": nos, "connections": {},
         "settings": {"executionOrder": "v1", "timezone": "America/Sao_Paulo", "saveManualExecutions": False,
                      "saveDataErrorExecution": "all", "saveDataSuccessfulExecution": "none", "errorWorkflow": ID_00}}
    _ligar(d, "Entrada", "Código de hoje (cache)")
    _ligar(d, "Todo dia (guardar histórico)", "Código de hoje (cache)")
    _ligar(d, "Código de hoje (cache)", "Tem no cache?")
    _ligar(d, "Tem no cache?", "Saída (cache)", 0)
    _ligar(d, "Tem no cache?", "Ler o site do código", 1)
    _ligar(d, "Ler o site do código", "Extrair código")
    _ligar(d, "Extrair código", "Guardar código do dia")
    return d


# ---------------------------------------------------------------- 18: entender audio e imagem
MIDIAS_18 = """SELECT m.id AS message_id, m.type, m.wa_message_id, m.company_id, m.caption, m.text,
       co.instance AS instancia, g.group_jid, COALESCE(pa.display_name, '') AS quem,
       COALESCE((SELECT cc.value #>> '{}' FROM company_config cc WHERE cc.company_id = m.company_id AND cc.key = 'evolution_url'), 'http://evolution:8080') AS evo_url,
       (SELECT cc.value #>> '{}' FROM company_config cc WHERE cc.company_id = m.company_id AND cc.key = 'inspection_vendor_webhook') AS webhook
FROM messages m
JOIN companies co ON co.id = m.company_id
JOIN wa_groups g ON g.company_id = m.company_id AND g.id = m.group_id
LEFT JOIN participants pa ON pa.company_id = m.company_id AND pa.id = m.participant_id
WHERE m.batch_id = $1::bigint AND m.type IN ('audio', 'image') AND m.media_analysis IS NULL
ORDER BY m.id LIMIT 10;"""

PREPARAR_18 = """// Prepara a análise: áudio vira arquivo para transcrição; imagem vai para o modelo de visão.
const c = $('Mídias do lote').item.json;
const b = $json.body || {};
const b64 = b.base64 || b.data?.base64 || null;
const mime = b.mimetype || b.data?.mimetype || (c.type === 'audio' ? 'audio/ogg' : 'image/jpeg');
if (!b64 || ($json.statusCode && $json.statusCode >= 400)) return { json: { ...c, kind: 'falha', erro: 'download_' + ($json.statusCode || 'sem_resposta') } };
if (c.type === 'audio') {
  return { json: { ...c, kind: 'audio', mime }, binary: { audio: { data: b64, mimeType: mime.split(';')[0], fileName: 'audio.' + (/mpeg|mp3/.test(mime) ? 'mp3' : 'ogg') } } };
}
const prompt = 'Você ajuda o atendimento de cobrança de uma associação de proteção veicular. Classifique a imagem enviada por um consultor num grupo de WhatsApp. '
  + 'Responda só JSON: {"revistoria": true|false, "tipo": "veiculo"|"comprovante"|"boleto"|"print_sistema"|"documento"|"outro", "descricao": "até 160 caracteres, em português"}. '
  + 'revistoria = true só se for foto do veículo (exterior, interior, painel ou hodômetro) para vistoria. Na descrição não escreva CPF, telefone nem dados de cartão; '
  + 'para comprovante diga o tipo (Pix, boleto, cartão), o valor e a data se aparecerem; para print de sistema diga o que a tela mostra.'
  + (c.caption ? ' Legenda enviada junto: "' + String(c.caption).slice(0, 200) + '".' : '');
const req = { model: $env.VISION_MODEL || 'gpt-6-luna', max_completion_tokens: 300, response_format: { type: 'json_object' },
  messages: [{ role: 'user', content: [{ type: 'text', text: prompt }, { type: 'image_url', image_url: { url: 'data:' + mime.split(';')[0] + ';base64,' + b64, detail: 'low' } }] }] };
return { json: { ...c, kind: 'image', mime, req } };"""

MONTAR_18 = """// Junta o resultado (transcrição ou leitura da imagem) num texto curto para o contexto do 03.
const c = $('Preparar análise').item.json;
const r = $json;
let analise, texto = null, revistoria = false;
if (c.kind === 'audio') {
  const t = String(r.text || '').trim();
  analise = t ? { kind: 'audio', transcricao: t.slice(0, 2000), modelo: $env.TRANSCRIBE_MODEL || 'gpt-4o-transcribe' } : { kind: 'audio', erro: 'transcricao_vazia' };
  if (t) texto = '[áudio transcrito] ' + t.slice(0, 1500);
} else if (c.kind === 'image') {
  let j = null; try { j = JSON.parse(r.choices?.[0]?.message?.content || ''); } catch (e) { j = null; }
  if (j && typeof j === 'object') {
    revistoria = j.revistoria === true;
    const desc = String(j.descricao || '').replace(/\\s+/g, ' ').trim().slice(0, 200);
    analise = { kind: 'image', revistoria, tipo: String(j.tipo || 'outro'), descricao: desc };
    texto = '[imagem: ' + (revistoria ? 'foto do veículo para revistoria' : (desc || j.tipo || 'imagem')) + ']' + (c.caption ? ' ' + c.caption : '');
  } else analise = { kind: 'image', erro: 'leitura_falhou' };
} else analise = { kind: c.type, erro: c.erro || 'falha' };
return { json: { message_id: c.message_id, company_id: c.company_id, analise, texto, revistoria, webhook: c.webhook || null,
  group_jid: c.group_jid, quem: c.quem, wa_message_id: c.wa_message_id, mime: c.mime || null } };"""

GRAVAR_18 = """UPDATE messages SET media_analysis = $2::jsonb, text = COALESCE(text, NULLIF($3::text, ''))
WHERE id = $1::bigint
RETURNING id AS message_id;"""

VENDOR_18 = """={{ JSON.stringify({ origem: 'cobranca-bot', company_id: $('Montar análise').item.json.company_id,
  grupo: $('Montar análise').item.json.group_jid, solicitante: $('Montar análise').item.json.quem,
  message_id: $('Montar análise').item.json.message_id, wa_message_id: $('Montar análise').item.json.wa_message_id,
  mimetype: $('Montar análise').item.json.mime, descricao: $('Montar análise').item.json.analise.descricao,
  base64: $('Baixar mídia na Evolution').item.json.body?.base64 }) }}"""


def fluxo_18():
    gat = {"parameters": {"workflowInputs": {"values": [{"name": "batch_id", "type": "number"}]}}, "id": _uid("18/entrada"),
           "name": "Entrada", "type": "n8n-nodes-base.executeWorkflowTrigger", "typeVersion": 1.1, "position": [0, 0]}
    midias = _pg("Mídias do lote", MIDIAS_18, "={{ [$json.batch_id] }}", [220, 0])
    baixar = {"parameters": {"method": "POST", "url": "={{ $json.evo_url }}/chat/getBase64FromMediaMessage/{{ $json.instancia }}",
                             "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth", "sendBody": True, "specifyBody": "json",
                             "jsonBody": "={{ JSON.stringify({ message: { key: { id: $json.wa_message_id } }, convertToMp4: false }) }}",
                             "options": {"response": {"response": {"fullResponse": True, "neverError": True, "responseFormat": "json"}}, "timeout": 60000}},
              "id": _uid("18/baixar"), "name": "Baixar mídia na Evolution", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
              "position": [440, 0], "credentials": CRED_EVO, "onError": "continueRegularOutput"}
    prep = _code("Preparar análise", PREPARAR_18, [660, 0])
    tipo = {"parameters": {"rules": {"values": [
                {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                                "conditions": [{"leftValue": "={{ $json.kind }}", "rightValue": k, "operator": {"type": "string", "operation": "equals"},
                                                "id": _uid("18/tipo/" + k)}], "combinator": "and"}, "renameOutput": True, "outputKey": k}
                for k in ("audio", "image")]},
                           "options": {"fallbackOutput": "extra", "renameFallbackOutput": "falha"}},
            "id": _uid("18/tipo"), "name": "Tipo da mídia", "type": "n8n-nodes-base.switch", "typeVersion": 3.2, "position": [880, 0]}
    transc = {"parameters": {"method": "POST", "url": "https://api.openai.com/v1/audio/transcriptions",
                             "authentication": "genericCredentialType", "genericAuthType": "httpBearerAuth", "sendBody": True,
                             "contentType": "multipart-form-data",
                             "bodyParameters": {"parameters": [
                                 {"parameterType": "formBinaryData", "name": "file", "inputDataFieldName": "audio"},
                                 {"name": "model", "value": "={{ $env.TRANSCRIBE_MODEL || 'gpt-4o-transcribe' }}"},
                                 {"name": "language", "value": "pt"}]},
                             "options": {"timeout": 60000}},
              "id": _uid("18/transc"), "name": "Transcrever áudio", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
              "position": [1100, -120], "credentials": CRED_OPENAI, "retryOnFail": True, "maxTries": 2, "waitBetweenTries": 3000,
              "onError": "continueRegularOutput"}
    visao = {"parameters": {"method": "POST", "url": "https://api.openai.com/v1/chat/completions",
                            "authentication": "genericCredentialType", "genericAuthType": "httpBearerAuth", "sendBody": True, "specifyBody": "json",
                            "jsonBody": "={{ JSON.stringify($json.req) }}", "options": {"timeout": 60000}},
             "id": _uid("18/visao"), "name": "Ler imagem", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
             "position": [1100, 0], "credentials": CRED_OPENAI, "retryOnFail": True, "maxTries": 2, "waitBetweenTries": 3000,
             "onError": "continueRegularOutput"}
    montar = _code("Montar análise", MONTAR_18, [1320, 0])
    gravar = _pg("Gravar análise na mensagem", GRAVAR_18,
                 "={{ [$json.message_id, JSON.stringify($json.analise), $json.texto ?? ''] }}", [1540, 0])
    vai = _se("Revistoria com sistema terceiro?", "={{ !!($('Montar análise').item.json.revistoria && $('Montar análise').item.json.webhook) }}", [1760, 0])
    vendor = {"parameters": {"method": "POST", "url": "={{ $('Montar análise').item.json.webhook }}", "sendBody": True, "specifyBody": "json",
                             "jsonBody": VENDOR_18, "options": {"timeout": 30000}},
              "id": _uid("18/vendor"), "name": "Enviar ao sistema de revistoria", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
              "position": [1980, -80], "retryOnFail": True, "maxTries": 3, "waitBetweenTries": 3000, "onError": "continueRegularOutput"}
    # Saída única na saída 0: o Executar workflow do 03 repassa a saída em que o 18 terminou; terminar
    # no ramo "falso" do IF (saída 1) deixava o 03 sem item e o lote parado até o recover_stuck.
    fim = _code("Concluir (saída única)", "return [{ json: { ok: true, midias: $input.all().length } }];", [2200, 0], each=False)
    nos = [gat, midias, baixar, prep, tipo, transc, visao, montar, gravar, vai, vendor, fim]
    d = {"id": ID_18, "name": "18 - Entender midia", "active": False, "pinData": {}, "nodes": nos, "connections": {},
         "settings": {"executionOrder": "v1", "timezone": "America/Sao_Paulo", "saveManualExecutions": False,
                      "saveDataErrorExecution": "all", "saveDataSuccessfulExecution": "none", "errorWorkflow": ID_00}}
    _ligar(d, "Entrada", "Mídias do lote")
    _ligar(d, "Mídias do lote", "Baixar mídia na Evolution")
    _ligar(d, "Baixar mídia na Evolution", "Preparar análise")
    _ligar(d, "Preparar análise", "Tipo da mídia")
    _ligar(d, "Tipo da mídia", "Transcrever áudio", 0)
    _ligar(d, "Tipo da mídia", "Ler imagem", 1)
    _ligar(d, "Tipo da mídia", "Montar análise", 2)
    _ligar(d, "Transcrever áudio", "Montar análise")
    _ligar(d, "Ler imagem", "Montar análise")
    _ligar(d, "Montar análise", "Gravar análise na mensagem")
    _ligar(d, "Gravar análise na mensagem", "Revistoria com sistema terceiro?")
    _ligar(d, "Revistoria com sistema terceiro?", "Enviar ao sistema de revistoria", 0)
    _ligar(d, "Revistoria com sistema terceiro?", "Concluir (saída única)", 1)
    _ligar(d, "Enviar ao sistema de revistoria", "Concluir (saída única)")
    return d


# ---------------------------------------------------------------- novo contrato -> cobranca terceirizada
# Atraso acima de new_contract_after_days nao vai mais para a "equipe responsavel": vai direto para a
# cobranca terceirizada (sem revistoria), pelo mesmo caminho do encaminhar_terceirizada do 11, com
# motivo novo_contrato. O aviso ao grupo e a resposta ao consultor dizem que precisa de novo contrato.
def ajustar_06_novo_contrato(d):
    n = _nos(d)["Escolher boleto"]
    js = n["parameters"]["jsCode"]
    if "status: 'encaminhar_terceirizada', terceirizada: true, motivo: 'novo_contrato'" in js:
        return
    n["parameters"]["jsCode"] = _sub(js,
        "return [{ json: { ...base, status: 'humano', motivo: 'novo_contrato', dias_atraso: atraso, diag } }];",
        "// novo contrato: vai direto para a cobranca terceirizada (sem revistoria)\n"
        "    return [{ json: { ...base, status: 'encaminhar_terceirizada', terceirizada: true, motivo: 'novo_contrato',\n"
        "      dias_atraso: atraso, debito_vencimento: ref ? ref.data_vencimento : null, diag } }];",
        "06/Escolher boleto")


# Inadimplente pode estar assim ha anos (nunca pagou nem pediu inativacao). A busca de 365 dias nao via o
# boleto aberto antigo e o bot dizia "sem boleto aberto, ativa amanha". Agora: para inadimplente a busca volta
# inadimplente_lookback_days (padrao 3650 = 10 anos) e a ativacao automatica so vale se a API devolveu algum
# boleto (pago/cancelado) no periodo. Inadimplente sem nenhum boleto no historico vai para humano (sem_boleto).
def ajustar_06_historico_boletos(d):
    nos = _nos(d)
    n = nos["Buscar token"]
    q = n["parameters"]["query"]
    if "inadimplente_lookback_days" not in q:
        n["parameters"]["query"] = _sub(q, " AS lookback_days,",
            " AS lookback_days, COALESCE((SELECT (cc.value #>> '{}')::int FROM company_config cc WHERE cc.company_id = $2::bigint AND cc.key = 'inadimplente_lookback_days'), 3650) AS inadimplente_lookback_days,",
            "06/Buscar token")
    n = nos["Janelas"]
    js = n["parameters"]["jsCode"]
    if "inadimplente_lookback_days" not in js:
        r = "06/Janelas"
        js = _sub(js, "try { volta = Number($('Buscar token').first().json.lookback_days) || 365; } catch (e) {}\nvolta = Math.min(Math.max(volta, 90), 1825);",
                  "try { volta = Number($('Buscar token').first().json.lookback_days) || 365; } catch (e) {}\n"
                  "// inadimplente: o boleto aberto pode ter anos (nunca pagou nem pediu inativacao). Busca bem mais para tras.\n"
                  "if (base.inadimplente === true) { let vi = 3650; try { vi = Number($('Buscar token').first().json.inadimplente_lookback_days) || 3650; } catch (e) {} volta = Math.max(volta, vi); }\n"
                  "volta = Math.min(Math.max(volta, 90), 3650);", r)
        js = _sub(js, "while (fim > limite && out.length < 25) {", "while (fim > limite && out.length < 45) {", r)
        n["parameters"]["jsCode"] = js
    n = nos["Escolher boleto"]
    js = n["parameters"]["jsCode"]
    if "sem_historico_boletos" not in js:
        r = "06/Escolher boleto"
        js = _sub(js, "if (AUTO_ATIVA && base.inadimplente === true && abertos.length === 0 && falhou === 0)\n",
                  "// ...mas so se a API devolveu algum boleto (pago/cancelado) no periodo: sem nenhum boleto nao da para afirmar nada\n"
                  "if (base.inadimplente === true && abertos.length === 0 && falhou === 0 && todos.length === 0)\n"
                  "  return [{ json: { ...base, status: 'humano', motivo: 'sem_boleto', detalhe: 'sem_historico_boletos', diag } }];\n"
                  "if (AUTO_ATIVA && base.inadimplente === true && abertos.length === 0 && falhou === 0)\n", r)
        n["parameters"]["jsCode"] = js


# Pedido repetido ("Manda o boleto do associado AWT7J84" de novo) e pedido novo, nao cobranca de retorno do
# pedido antigo: consulta de novo. O 11 responde que ja foi encaminhado a terceirizada (trava 24h) ou com a
# situacao atual. Antes a IA via o pedido no historico e mandava para a equipe ("ja pedi a equipe...").
VALIDAR_REPETIDO = """    // pedido repetido com placa/CPF/CNPJ e pedido novo (consulta de novo), nao cobranca de retorno do antigo
    if (acao === 'humano' && !TEMAS[p.tema] && (!t || t.historico || !t.aberto)) {
      const txtR = cods.map(c => prep.msgs[c].texto || '').join(' ');
      const xr = extrair([txtR]);
      const nIds = xr.placas.length + xr.cpfs.filter(cpfOk).length + xr.cnpjs.filter(cnpjOk).length;
      if (nIds === 1 && /boleto|segunda via|2[ªa] via|situa[cç]|\\bativ|reativ/i.test(txtR)
          && !/retorno|resposta|ainda n[aã]o|cad[eê]|demora|cobrando|j[aá] (foi|teve|tiveram|veio)|novidade|previs[aã]o|reclam|comprovante|pag(ou|uei|amento)/i.test(txtR)) {
        acao = 'consultar'; intencao = /boleto|segunda via|2[ªa] via/i.test(txtR) ? 'boleto' : 'situacao';
        if (/\\b(ativ|reativ|liber)/i.test(txtR)) p.objetivo = 'ativar';
        tid = null; p.resposta = null; faltando = null; motivo = 'pedido_repetido';
      }
    }
    let consulta = null; let extras = [];"""


def ajustar_03_repetido(d):
    nos = _nos(d)
    n = nos["Validar decisões"]
    js = n["parameters"]["jsCode"]
    if "pedido_repetido" not in js:
        n["parameters"]["jsCode"] = _sub(js, "    let consulta = null; let extras = [];", VALIDAR_REPETIDO, "03/Validar decisões")
    n = nos["Preparar prompt"]
    js = n["parameters"]["jsCode"]
    if "Se a pessoa só repete o pedido" not in js:
        n["parameters"]["jsCode"] = _sub(js, "Sem resposta ou ainda com a equipe: humano, com resumo do que foi pedido e quando.",
            "Sem resposta ou ainda com a equipe: humano, com resumo do que foi pedido e quando.\n"
            "Se a pessoa só repete o pedido (\\\"Manda o boleto do associado [PLACA]\\\" de novo), é pedido novo: consultar, mesmo com pedido anterior no histórico. O sistema já sabe avisar se ele foi encaminhado.",
            "03/Preparar prompt")


# Resposta da IA com placa/CPF e descartada (seguranca). No humano isso deixava o consultor sem resposta
# ("Ja tiveram retorno do boleto do AWT7J84?" nunca foi respondido). Agora entra um texto pronto; se o pedido
# antigo foi para a cobranca terceirizada, o texto diz isso.
def ajustar_03_resposta_descartada(d):
    nos = _nos(d)
    n = nos["Preparar prompt"]
    js = n["parameters"]["jsCode"]
    if "resultado: h.resultado" not in js:
        n["parameters"]["jsCode"] = _sub(js,
            "  tickets[String(h.id)] = { estado: h.estado, destino: h.destino, faltando: null, aberto: false, textos: h.textos || [], meu: false, historico: true };",
            "  tickets[String(h.id)] = { estado: h.estado, destino: h.destino, faltando: null, aberto: false, textos: h.textos || [], meu: false, historico: true, resultado: h.resultado || null };",
            "03/Preparar prompt")
    n = nos["Validar decisões"]
    js = n["parameters"]["jsCode"]
    if "resposta_fallback" not in js:
        r = "03/Validar decisões"
        js = _sub(js, "{ r = ''; motivo = motivo || 'resposta_invalida'; }",
                  "{ r = ''; motivo = motivo || 'resposta_invalida'; }\n"
                  "    // humano sem resposta valida: o consultor nunca fica sem retorno (resposta_fallback)\n"
                  "    if (!r && o.acao === 'humano' && o.resposta) r = o.fallback || 'Já pedi à equipe responsável que verifique esse pedido e dê o retorno para você.';", r)
        js = _sub(js, "resumo, consulta, saudacao_junto: !!p.saudacao_junto, resumo_equipe: p.resumo_equipe });",
                  "resumo, consulta, saudacao_junto: !!p.saudacao_junto, resumo_equipe: p.resumo_equipe,\n"
                  "      fallback: (t && t.resultado === 'forwarded_outsourced') ? 'Esse pedido foi encaminhado à cobrança terceirizada, que dá o retorno. Já pedi à equipe que confira com eles e te atualize.' : null });", r)
        n["parameters"]["jsCode"] = js


# Boleto do mes (vencimento futuro) nao aparecia: as janelas terminavam hoje. A API aceita data futura
# (testado: fim 06/01/2027 traz o boleto de 10/12). A primeira janela agora termina em hoje+45.
# Inadimplente com boleto aberto so a vencer (nada vencido) continua "ativa amanha" (sem revistoria).
def ajustar_06_boleto_futuro(d):
    nos = _nos(d)
    n = nos["Janelas"]
    js = n["parameters"]["jsCode"]
    if "agora + 45*dia" not in js:
        n["parameters"]["jsCode"] = _sub(js, "let fim = agora;   // v4c: termina hoje (sem data futura)",
                                         "let fim = agora + 45*dia;   // inclui o boleto do mes, ainda a vencer (a API aceita data futura)", "06/Janelas")
    n = nos["Escolher boleto"]
    js = n["parameters"]["jsCode"]
    if "vencidosAbertos" not in js:
        r = "06/Escolher boleto"
        js = _sub(js, "if (AUTO_ATIVA && base.inadimplente === true && abertos.length === 0 && falhou === 0)\n",
                  "const vencidosAbertos = abertos.filter(b => dias(b) > 0);   // boleto so a vencer nao e debito\n"
                  "if (AUTO_ATIVA && base.inadimplente === true && vencidosAbertos.length === 0 && falhou === 0 && todos.length > 0)\n", r)
        n["parameters"]["jsCode"] = js


# Teste real 07/12 10:38-10:40:
#  - "Poderia validar novamente? acho que ele possui um boleto em aberto" virou complemento para a equipe:
#    agora consulta de novo o associado do pedido citado (ou o ultimo que esta pessoa consultou).
#  - "E me manda o de ontem tambem" (codigo do dia) foi para a equipe: so existe o codigo de hoje
#    (o de ontem nao vale e o de amanha ainda nao foi gerado). Responde isso, com o codigo de hoje.
#  - "Ja tiveram retorno?" de pedido que foi para a terceirizada: diz que esta com a cobranca terceirizada.
TXT_TERC_RETORNO = "Esse pedido foi encaminhado à cobrança terceirizada, que dá o retorno. Já pedi à equipe que confira com eles e te atualize."
TXT_COD_OUTRO = "Só existe o código de hoje: o dos dias anteriores não vale mais e o de amanhã ainda não foi gerado. Para a revistoria, use o código de hoje."
VALIDAR_CONTEXTO = """    // "validar novamente": consulta de novo o associado do pedido citado (ou o ultimo que esta pessoa consultou)
    let revalidar = false;
    const txtV = cods.map(c => prep.msgs[c].texto || '').join(' ');
    if (['humano', 'complemento', 'pedir_dados'].includes(acao) && !TEMAS[p.tema]
        && /(valid|verific|consult|confer|olh|chec)\\w*\\s+(novamente|de novo|outra vez|mais uma vez)|revalid|reconsult/i.test(txtV)) {
      const lks = Object.entries(prep.lookups || {});
      const alvo = (tid && lks.find(([k, v]) => Number(v.ticket_id) === tid))
        || lks.filter(([k, v]) => v.same_requester && v.faixa !== 'antiga').sort((a, b) => a[1].min_ago - b[1].min_ago)[0];
      if (alvo) {
        acao = 'consultar'; intencao = /boleto|segunda via|2[ªa] via/i.test(txtV) ? 'boleto' : 'situacao';
        p.ref_consulta = alvo[0]; tid = null; p.resposta = null; faltando = null; motivo = 'revalidar'; revalidar = true;
      }
    }
    // codigo do dia de outro dia: so existe o de hoje
    const falaCodigo = /c[óo]d(igo)?\\b/i.test(txtV) || /c[óo]digo/i.test(String(p.resposta || '') + ' ' + String(p.resumo_equipe || ''));
    if (acao !== 'consultar' && falaCodigo && /\\b(ontem|anteontem|amanh[ãa]|anterior|passad[oa]|da semana|outro dia|outros dias)\\b/i.test(txtV)) {
      const jaTemCodigo = pedidos.some(q => q !== p && q.acao === 'codigo_do_dia');
      tid = null; intencao = null; faltando = null; motivo = 'codigo_outro_dia';
      if (jaTemCodigo) { acao = 'saudacao'; p.resposta = %s; }
      else { acao = 'codigo_do_dia'; p.resposta = null; }
    }
    // cobranca de retorno de pedido que foi para a terceirizada: diz onde esta
    if (acao === 'humano' && t && t.resultado === 'forwarded_outsourced' && !TEMAS[p.tema]) p.resposta = %s;
    let consulta = null; let extras = [];""" % (json.dumps(TXT_COD_OUTRO, ensure_ascii=False).replace('"', "'"), json.dumps(TXT_TERC_RETORNO, ensure_ascii=False).replace('"', "'"))

PROMPT_CODIGO_OUTRO = "\nCódigo do dia é gerado ao acaso a cada dia: só existe o de HOJE. Se pedirem o de ontem, de outro dia ou o de amanhã, use codigo_do_dia (o sistema explica e manda só o de hoje). Nunca mande para a equipe.\nSe pedirem para validar ou consultar de novo (\\\"pode validar novamente?\\\"), use consultar com ref_consulta do associado consultado antes."


def ajustar_03_contexto_pedidos(d):
    nos = _nos(d)
    n = nos["Validar decisões"]
    js = n["parameters"]["jsCode"]
    if "codigo_outro_dia" not in js:
        r = "03/Validar decisões"
        js = _sub(js, "    let consulta = null; let extras = [];", VALIDAR_CONTEXTO, r)
        js = _sub(js, "else if (ids.length === 0 && ref && ref.faixa && ref.faixa !== 'recente'",
                  "else if (ids.length === 0 && ref && ref.faixa && ref.faixa !== 'recente' && !revalidar", r)
        n["parameters"]["jsCode"] = js
    n = nos["Resposta com o código do dia"]
    js = n["parameters"]["jsCode"]
    if "codigo_outro_dia" not in js:
        r = "03/Resposta com o código do dia"
        js = _sub(js, "  ? 'O código do dia de hoje é ' + r.codigo_dia + '.'",
                  "  ? (dec.reason === 'codigo_outro_dia' ? 'Só existe o código de hoje: o dos dias anteriores não vale mais e o de amanhã ainda não foi gerado. O código do dia de hoje é ' : 'O código do dia de hoje é ') + r.codigo_dia + '.'", r)
        js = _sub(js, "reason: r.codigo_ok ? null : 'erro_codigo_dia'", "reason: r.codigo_ok ? (dec.reason || null) : 'erro_codigo_dia'", r)
        n["parameters"]["jsCode"] = js
    n = nos["Preparar prompt"]
    js = n["parameters"]["jsCode"]
    if "só existe o de HOJE" not in js:
        n["parameters"]["jsCode"] = _sub(js, "Sobre boleto novo: o banco leva um tempo", PROMPT_CODIGO_OUTRO.lstrip("\n") + "\n\nSobre boleto novo: o banco leva um tempo", "03/Preparar prompt")


# A IA via so as mensagens da pessoa, nunca o que o robo respondeu: "me manda o proximo" (depois de "Ha mais
# 1 boleto(s) em aberto. Informe se deseja o proximo.") virou codigo do dia. Agora o contexto traz a CONVERSA
# (pessoa + robo, em ordem, ate 2h) e "proximo" pede o proximo boleto aberto do mesmo associado (goal next_slip).
SQL_CONV = """,
conv AS (
  SELECT * FROM (
    SELECT m.message_timestamp AS ts, 'pessoa' AS quem, left(COALESCE(m.text, m.caption, '[' || m.type || ']'), 300) AS texto
      FROM messages m
     WHERE m.company_id = $1::bigint AND m.group_id = $3::bigint AND m.participant_id = $4::bigint
       AND m.batch_id IS DISTINCT FROM $2::bigint AND m.message_timestamp > now() - interval '2 hours'
    UNION ALL
    SELECT COALESCE(o.sent_at, o.created_at), 'robo', CASE WHEN o.media IS NOT NULL THEN '[arquivo] ' ELSE '' END || left(o.text, 300)
      FROM outbox o
     WHERE o.company_id = $1::bigint AND o.group_id = $3::bigint AND o.type IN ('reply', 'registration_consultant_notice')
       AND o.state IN ('sent', 'simulated') AND COALESCE(o.text, '') !~ '^000201'
       AND COALESCE(o.sent_at, o.created_at) > now() - interval '2 hours'
       AND (o.batch_id IN (SELECT b2.id FROM batches b2 WHERE b2.company_id = $1::bigint AND b2.group_id = $3::bigint AND b2.participant_id = $4::bigint)
            OR o.ticket_id IN (SELECT t2.id FROM tickets t2 WHERE t2.company_id = $1::bigint AND t2.participant_id = $4::bigint))
  ) z ORDER BY ts DESC LIMIT 16)"""

PREP_CONV = """const convA = Array.isArray(ctx.conversa) ? ctx.conversa.slice().sort((a, b) => new Date(a.ts) - new Date(b.ts)) : [];
const conversaTxt = convA.length ? convA.map(x => '- ' + (x.quem === 'robo' ? 'robô (você)' : 'pessoa') + ': ' + corta(mask(x.texto), 300)).join('\\n') : recentes;
const ultimoRobo = (convA.filter(x => x.quem === 'robo').pop() || {}).texto || '';
let ctxTxt = """

PROMPT_CONV = """Respostas curtas ("me manda o próximo", "e o outro?", "pode mandar", "sim", "esse mesmo") continuam a CONVERSA ANTERIOR: leia o que o robô (você) respondeu por último antes de decidir. "Próximo" depois de "Há mais N boleto(s) em aberto" é consultar boleto do mesmo associado com objetivo proximo (ref_consulta do associado), nunca código do dia.
"""

VALIDAR_PROXIMO = """    // "me manda o proximo" depois de "Ha mais N boleto(s) em aberto": proximo boleto do mesmo associado
    if (acao !== 'consultar' && /\\b(pr[óo]xim[oa]|o outro|outro boleto|segundo boleto|o seguinte|os outros)\\b/i.test(txtV)
        && /boleto\\(s\\) em aberto|deseja o pr[óo]ximo/i.test(String(prep.ultimo_robo || ''))) {
      const lkp = Object.entries(prep.lookups || {}).filter(([k, v]) => v.same_requester && v.faixa !== 'antiga').sort((a, b) => a[1].min_ago - b[1].min_ago);
      if (lkp.length) { acao = 'consultar'; intencao = 'boleto'; p.ref_consulta = lkp[0][0]; p.objetivo = 'proximo'; tid = null; p.resposta = null; faltando = null; motivo = 'proximo_boleto'; }
    }
    if (acao === 'consultar' && p.objetivo === 'proximo') revalidar = true;
    // codigo do dia de outro dia: so existe o de hoje"""


def ajustar_conversa_e_proximo(d, pre):
    nos = _nos(d)
    if pre == "03":
        n = nos["Montar contexto"]
        q = n["parameters"]["query"]
        if "conv AS (" not in q:
            r = "03/Montar contexto"
            q = _sub(q, "  ORDER BY u.id DESC LIMIT 3)\n", "  ORDER BY u.id DESC LIMIT 3)" + SQL_CONV + "\n", r)
            q = _sub(q, " AS hist_assoc;", " AS hist_assoc,\n       (SELECT COALESCE(jsonb_agg(to_jsonb(conv) ORDER BY conv.ts), '[]'::jsonb) FROM conv) AS conversa;", r)
            n["parameters"]["query"] = q
        n = nos["Preparar prompt"]
        js = n["parameters"]["jsCode"]
        if "conversaTxt" not in js:
            r = "03/Preparar prompt"
            js = _sub(js, "let ctxTxt = ", PREP_CONV, r)
            js = _sub(js, "'\\n\\nMENSAGENS ANTERIORES DA MESMA PESSOA (ate 2h):\\n' + recentes",
                      "'\\n\\nCONVERSA ANTERIOR COM ESTA PESSOA (pessoa e robô, em ordem, até 2h; o robô é você):\\n' + conversaTxt", r)
            js = _sub(js, "return { json: { req, msgs, tickets, novas, lookups, padrao: padraoK } };",
                      "return { json: { req, msgs, tickets, novas, lookups, padrao: padraoK, ultimo_robo: ultimoRobo } };", r)
            js = _sub(js, "- objetivo: ativar, só se a pessoa quer ativar ou reativar o associado (senão null).",
                      "- objetivo: ativar, só se a pessoa quer ativar ou reativar o associado; proximo, se pede o próximo boleto em aberto depois de você avisar que há mais boletos (senão null).", r)
            js = _sub(js, "Sobre boleto novo: o banco leva um tempo", PROMPT_CONV + "\nSobre boleto novo: o banco leva um tempo", r)
            n["parameters"]["jsCode"] = js
        n = nos["Validar decisões"]
        js = n["parameters"]["jsCode"]
        if "proximo_boleto" not in js:
            r = "03/Validar decisões"
            js = _sub(js, "    // codigo do dia de outro dia: so existe o de hoje", VALIDAR_PROXIMO, r)
            js = _sub(js, "const goal = p.objetivo === 'ativar' ? { goal: 'activate' } : {};",
                      "const goal = p.objetivo === 'ativar' ? { goal: 'activate' } : (p.objetivo === 'proximo' ? { goal: 'next_slip' } : {});", r)
            n["parameters"]["jsCode"] = js
    if pre == "06":
        n = nos["Validar entrada"]
        js = n["parameters"]["jsCode"]
        if "next_slip" not in js:
            n["parameters"]["jsCode"] = _sub(js, "(e.goal === 'after_inspection' ? 'pos_revistoria' : '')",
                                             "(e.goal === 'after_inspection' ? 'pos_revistoria' : (e.goal === 'next_slip' ? 'proximo' : ''))", "06/Validar entrada")
        n = nos["Escolher boleto"]
        js = n["parameters"]["jsCode"]
        if "goal === 'proximo'" not in js:
            r = "06/Escolher boleto"
            js = _sub(js, "const b = abertos[0];\n", "const prox = base.goal === 'proximo' && abertos.length > 1;   // \"me manda o proximo\": o segundo mais novo\nconst b = prox ? abertos[1] : abertos[0];\n", r)
            js = _sub(js, "outros_abertos: abertos.length - 1, diag", "outros_abertos: abertos.length - (prox ? 2 : 1), diag", r)
            n["parameters"]["jsCode"] = js


# Na duvida, perguntar (pedir_dados com faltando "esclarecimento") em vez de chutar ou mandar para a equipe.
TXT_DUVIDA = "Não entendi bem: pode me dizer o que precisa e de qual associado (placa ou CPF)?"
PROMPT_DUVIDA_PEDIR = """
  Use pedir_dados também para TIRAR DÚVIDA: se você não entendeu o que a pessoa quer, ou não sabe de qual associado ou de qual pedido ela fala (a conversa não deixa claro), pergunte em uma frase curta e específica, oferecendo as opções que você vê ("É o boleto do associado do CPF final 91 que mandei agora há pouco ou de outro?"). Nesse caso faltando = "esclarecimento". Nunca chute e nunca mande para a equipe por dúvida sua."""


def ajustar_03_duvida(d):
    nos = _nos(d)
    n = nos["Preparar prompt"]
    js = n["parameters"]["jsCode"]
    if "TIRAR DÚVIDA" not in js:
        r = "03/Preparar prompt"
        js = _sub(js, "inclua em msgs também as mensagens antigas dele.", "inclua em msgs também as mensagens antigas dele." + PROMPT_DUVIDA_PEDIR, r)
        js = _sub(js, "- humano (apenas quando não for possível resolver): comprovante, negociação, cancelamento, reclamação, valor, ou qualquer coisa de que você não tenha certeza. intencao = outro (ou boleto/situacao, se o pedido for disso mas você não tiver certeza).",
                  "- humano (apenas quando não for possível resolver): comprovante, negociação, cancelamento, reclamação, valor. Use humano só quando você ENTENDEU o pedido e ele depende da equipe; se a dúvida é sua (o que a pessoa quer, qual associado, qual pedido), use pedir_dados e pergunte. intencao = outro (ou boleto/situacao, se o pedido for disso).", r)
        n["parameters"]["jsCode"] = js
    n = nos["Validar decisões"]
    js = n["parameters"]["jsCode"]
    if "TXT_DUVIDA" not in js:
        r = "03/Validar decisões"
        js = _sub(js, "    if (acao === 'pedir_dados' && !intencao) intencao = 'outro';",
                  "    if (acao === 'pedir_dados' && !intencao) intencao = 'outro';\n"
                  "    const TXT_DUVIDA = " + json.dumps(TXT_DUVIDA, ensure_ascii=False).replace('"', "'") + ";\n"
                  "    if (acao === 'pedir_dados' && !String(p.resposta || '').trim() && !respostaFixa) respostaFixa = TXT_DUVIDA;", r)
        js = _sub(js, "if (!r && o.acao === 'humano' && o.resposta) r = o.fallback || 'Já pedi à equipe responsável que verifique esse pedido e dê o retorno para você.';",
                  "if (!r && o.acao === 'humano' && o.resposta) r = o.fallback || 'Já pedi à equipe responsável que verifique esse pedido e dê o retorno para você.';\n"
                  "    if (!r && o.acao === 'pedir_dados' && o.resposta) r = " + json.dumps(TXT_DUVIDA, ensure_ascii=False).replace('"', "'") + ";", r)
        n["parameters"]["jsCode"] = js


# Agradecimento depois de uma resposta do robo nao fica no vacuo: "Disponha! Qualquer coisa, estamos a
# disposicao." (curto, varia). Sem resposta recente do robo a esta pessoa (conversa entre consultores) segue
# ignorado, e nunca responde duas vezes seguidas a agradecimentos.
VALIDAR_AGRADECE = """    // agradecimento a uma resposta do robo: cortesia curta (nao deixa no vacuo)
    const RE_OBRIGADO = /^\\W*(muit[oa]s?\\s+)?(obrigad[oa]s?|obg|brigad[oa]|valeu|vlw|agrade[çc]o|grat[oa]|show,?\\s*obrigad[oa]|perfeito,?\\s*obrigad[oa]|ok,?\\s*obrigad[oa]|top,?\\s*obrigad[oa])\\b[^?]{0,40}$/i;
    const txtA = cods.map(c => prep.msgs[c].texto || '').join(' ').trim();
    if (['ignorar', 'saudacao'].includes(acao) && RE_OBRIGADO.test(txtA)) {
      const roboRecente = prep.ultimo_robo && prep.ultimo_robo_min !== null && prep.ultimo_robo_min <= 60;
      const jaAgradeceu = /^(disponha|por nada|imagina|de nada)/i.test(String(prep.ultimo_robo || '').trim());
      if (roboRecente && !jaAgradeceu) {
        const CORTESIA = ['Disponha! Qualquer coisa, estamos à disposição.', 'Por nada! Posso ajudar em algo mais?', 'Imagina! Se precisar de mais alguma coisa, é só chamar.'];
        acao = 'saudacao'; intencao = null; tid = null; faltando = null; motivo = 'agradecimento';
        p.resposta = CORTESIA[Number(lote.batch_id || 0) % CORTESIA.length];
      } else if (acao === 'saudacao') { acao = 'ignorar'; motivo = 'agradecimento_sem_contexto'; }
    }
    let consulta = null; let extras = [];"""


def ajustar_03_agradecimento(d):
    nos = _nos(d)
    n = nos["Preparar prompt"]
    js = n["parameters"]["jsCode"]
    if "ultimo_robo_min" not in js:
        r = "03/Preparar prompt"
        js = _sub(js, "const ultimoRobo = (convA.filter(x => x.quem === 'robo').pop() || {}).texto || '';",
                  "const ultimoRobo = (convA.filter(x => x.quem === 'robo').pop() || {}).texto || '';\n"
                  "const ultR = convA.filter(x => x.quem === 'robo').pop();\n"
                  "const ultimoRoboMin = ultR ? Math.round((Date.now() - new Date(ultR.ts).getTime()) / 60000) : null;", r)
        js = _sub(js, "ultimo_robo: ultimoRobo } };", "ultimo_robo: ultimoRobo, ultimo_robo_min: ultimoRoboMin } };", r)
        js = _sub(js, "- ignorar: agradecimento (\"obrigado\", \"valeu\"), \"ok\", figurinha, risada, conversa entre pessoas. Nunca responda.",
                  "- ignorar: \"ok\", figurinha, risada, conversa entre pessoas. Nunca responda. Agradecimento (\"obrigado\", \"valeu\") a uma resposta sua: use saudacao com uma cortesia curta (\"Disponha! Qualquer coisa, estamos à disposição.\", \"Por nada! Posso ajudar em algo mais?\"); agradecimento entre consultores: ignorar.", r)
        js = _sub(js, "\"Obrigado\", \"ok\", \"valeu\", \"Mensagem apagada\", conversa entre consultores, figurinha. Silêncio (ignorar).",
                  "\"ok\", \"Mensagem apagada\", conversa entre consultores, figurinha. Silêncio (ignorar). \"Obrigado\" ou \"valeu\" depois de uma resposta sua: saudacao com cortesia curta (\"Disponha!\").", r)
        n["parameters"]["jsCode"] = js
    n = nos["Validar decisões"]
    js = n["parameters"]["jsCode"]
    if "RE_OBRIGADO" not in js:
        n["parameters"]["jsCode"] = _sub(js, "    let consulta = null; let extras = [];", VALIDAR_AGRADECE, "03/Validar decisões")


# Teste 11:24-11:30:
#  - "dados do associado da placa PDF0001, e o codigo do dia de ontem": dois pedidos na MESMA mensagem; cada
#    mensagem so podia entrar em uma decisao e a consulta se perdia. Agora a mensagem pode servir a acoes
#    diferentes, e se a IA so devolver o codigo, o codigo cria a consulta que faltou.
#  - Loop de agradecimento ("Somente, obrigado!", "ceto obrigado!"): qualquer agradecimento curto, sem pedido,
#    depois de uma cortesia do robo e ignorado.
#  - Varios associados na mesma mensagem: ate 6, um ticket para cada (antes, 3).
CRIA_CONSULTA = """      // a mesma mensagem tambem pede consulta (placa/CPF + dados/situacao/boleto): garante o pedido de consulta
      const xq = extrair([txtV]);
      if ((xq.placas.length || xq.cpfs.filter(cpfOk).length || xq.cnpjs.filter(cnpjOk).length) && /dados|situa[cç]|boleto|segunda via|2[ªa] via|\\bativ/i.test(txtV)
          && !pedidos.some(q => q !== p && q.acao === 'consultar' && (q.msgs || []).some(c => cods.includes(c))) && pedidos.length < 8)
        pedidos.push({ msgs: cods.slice(), acao: 'consultar', intencao: /boleto|segunda via|2[ªa] via/i.test(txtV) ? 'boleto' : 'situacao', ticket_id: null, resposta: null, _sintetico: true });
      const jaTemCodigo = pedidos.some(q => q !== p && q.acao === 'codigo_do_dia');"""


def ajustar_03_varios_pedidos(d):
    n = _nos(d)["Validar decisões"]
    js = n["parameters"]["jsCode"]
    r = "03/Validar decisões"
    if "usadosAcao" not in js:
        js = _sub(js, "const usados = new Set();", "const usados = new Set(); const usadosAcao = {};   // a mesma mensagem pode ter pedidos de acoes diferentes", r)
        js = _sub(js, "const cods = (Array.isArray(p.msgs) ? p.msgs : []).filter((c, i, a) => prep.msgs[c] && !usados.has(c) && a.indexOf(c) === i);",
                  "const cods = (Array.isArray(p.msgs) ? p.msgs : []).filter((c, i, a) => prep.msgs[c] && a.indexOf(c) === i\n"
                  "      && (!usados.has(c) || (usadosAcao[c] && !usadosAcao[c].has(String(p.acao)) && !['ignorar', 'saudacao'].includes(String(p.acao)))));", r)
        js = _sub(js, "cods.forEach(c => usados.add(c));", "cods.forEach(c => { usados.add(c); (usadosAcao[c] = usadosAcao[c] || new Set()).add(String(p.acao)); });", r)
        js = _sub(js, "      const jaTemCodigo = pedidos.some(q => q !== p && q.acao === 'codigo_do_dia');", CRIA_CONSULTA, r)
        js = _sub(js, "if (ids.length >= 1 && ids.length <= 3)", "if (ids.length >= 1 && ids.length <= 6)", r)
    if "ehObrigado" not in js:
        js = _sub(js, "    if (['ignorar', 'saudacao'].includes(acao) && RE_OBRIGADO.test(txtA)) {",
                  "    const xa = extrair([txtA]);\n"
                  "    const ehObrigado = RE_OBRIGADO.test(txtA) || (/obrigad|brigad|valeu|vlw|agrade[çc]|\\bgrat[oa]\\b/i.test(txtA) && !/\\?/.test(txtA) && txtA.length <= 80\n"
                  "      && !xa.placas.length && !xa.cpfs.length && !/boleto|situa[cç]|c[óo]digo|manda|envia|preciso|quero/i.test(txtA));\n"
                  "    if (['ignorar', 'saudacao'].includes(acao) && ehObrigado) {", r)
        js = _sub(js, "const jaAgradeceu = /^(disponha|por nada|imagina|de nada)/i.test(String(prep.ultimo_robo || '').trim());",
                  "const jaAgradeceu = /^(disponha|por nada|imagina|de nada)|disposi[çc][ãa]o|algo mais\\?|s[óo] chamar/i.test(String(prep.ultimo_robo || '').trim());", r)
    n["parameters"]["jsCode"] = js


def ajustar_11_novo_contrato(d):
    nos = _nos(d)
    r = "11/Montar aviso à terceirizada"
    n = nos["Montar aviso à terceirizada"]
    js = n["parameters"]["jsCode"]
    if "novo_contrato" not in js:
        js = _sub(js, "const g = (c.pacote && c.pacote.aviso_grupo) || {};",
                  "const g = (c.pacote && c.pacote.aviso_grupo) || {};\n"
                  "const novo = !!(c.pacote && c.pacote.motivo === 'novo_contrato');", r)
        js = _sub(js, "  'Solicitação de boleto de associado inadimplente',",
                  "  novo ? 'Associado inadimplente que precisa de NOVO CONTRATO (pedido de ' + (c.pacote.objetivo === 'ativar' ? 'ativação' : 'boleto') + ')'\n"
                  "       : 'Solicitação de boleto de associado inadimplente',", r)
        js = _sub(js, "  'A revistoria do veículo foi aprovada.',",
                  "  novo ? (g.dias_atraso ? 'Débito mais antigo em aberto há ' + g.dias_atraso + ' dias.' : null) : 'A revistoria do veículo foi aprovada.',", r)
        n["parameters"]["jsCode"] = js

    r = "11/Preparar redação"
    n = nos["Preparar redação"]
    js = n["parameters"]["jsCode"]
    if "encaminhado_novo_contrato" not in js:
        js = _sub(js, "  ativacao_automatica:",
                  "  encaminhado_novo_contrato: 'Informe que, pelo tempo do débito em aberto, o caso exige um novo contrato e por isso o pedido (de ativação, se objetivo for ativar; senão, de boleto) foi encaminhado à cobrança terceirizada, que dará o retorno. Não fale em revistoria. Não diga valores nem datas.',\n"
                  "  ativacao_automatica:", r)
        js = _sub(js, "encaminhado: 'Informe que a revistoria foi aprovada e que, como o débito é mais antigo, o pedido foi encaminhado à terceirizada, que dará retorno.",
                  "encaminhado: 'Informe que a revistoria foi aprovada e que, como o débito é mais antigo, o pedido foi encaminhado à cobrança terceirizada, que dará retorno.", r)
        js = _sub(js, "ja_encaminhado: 'Informe que o pedido deste associado já havia sido encaminhado à terceirizada",
                  "ja_encaminhado: 'Informe que o pedido deste associado já havia sido encaminhado à cobrança terceirizada", r)
        js = _sub(js, "'\\nOrientação: ' + GUIA[variante] +",
                  "'\\nOrientação: ' + ((variante === 'encaminhado' && p.motivo === 'novo_contrato') ? GUIA.encaminhado_novo_contrato : GUIA[variante]) +", r)
        n["parameters"]["jsCode"] = js

    js = n["parameters"]["jsCode"]
    if "ja_encaminhado_novo_contrato" not in js:
        js = _sub(js, "  ativacao_automatica:",
                  "  ja_encaminhado_novo_contrato: 'Informe que, pelo tempo do débito em aberto, este caso exige um novo contrato e que o pedido deste associado já foi encaminhado à cobrança terceirizada, que dará o retorno. Não fale em revistoria. Não diga valores nem datas.',\n"
                  "  ativacao_automatica:", r)
        js = _sub(js, "((variante === 'encaminhado' && p.motivo === 'novo_contrato') ? GUIA.encaminhado_novo_contrato : GUIA[variante])",
                  "((p.motivo === 'novo_contrato' && GUIA[variante + '_novo_contrato']) ? GUIA[variante + '_novo_contrato'] : GUIA[variante])", r)
        n["parameters"]["jsCode"] = js

    r = "11/Extrair texto"
    n = nos["Extrair texto"]
    js = n["parameters"]["jsCode"]
    if "encaminhado: " not in js:
        js = _sub(js, "  novo_contrato: 'Pelo tempo em aberto, este caso exige novo contrato. O pedido foi encaminhado ao atendimento, que dará o retorno.',",
                  "  novo_contrato: 'Pelo tempo em aberto, este caso exige novo contrato. O pedido foi encaminhado à cobrança terceirizada, que dará o retorno.',", r)
        js = _sub(js, "} else if (c.variante === 'humano' && c.pacote && MOTIVO_TXT[c.pacote.motivo]) {",
                  "} else if (c.variante === 'encaminhado' && c.pacote && c.pacote.motivo === 'novo_contrato') {\n  DET = MOTIVO_TXT.novo_contrato;\n"
                  "} else if (c.variante === 'humano' && c.pacote && MOTIVO_TXT[c.pacote.motivo]) {", r)
        js = _sub(js, "const FALLBACK = {\n",
                  "const FALLBACK = {\n  encaminhado: 'Pedido encaminhado à cobrança terceirizada, que dará o retorno.',\n"
                  "  ja_encaminhado: 'Este pedido já tinha sido encaminhado à cobrança terceirizada, que dará o retorno.',\n", r)
        # o texto pronto do motivo (DET) vale mais que o generico: antes o FALLBACK o sobrescrevia
        js = _sub(js, "\nif (invalido && FALLBACK[c.variante]) {", "\nelse if (invalido && FALLBACK[c.variante]) {", r)
        n["parameters"]["jsCode"] = js
    js = n["parameters"]["jsCode"]
    if "c.variante === 'ja_encaminhado' && c.pacote" not in js:
        js = _sub(js, "} else if (c.variante === 'encaminhado' && c.pacote && c.pacote.motivo === 'novo_contrato') {\n  DET = MOTIVO_TXT.novo_contrato;\n",
                  "} else if (c.variante === 'encaminhado' && c.pacote && c.pacote.motivo === 'novo_contrato') {\n  DET = MOTIVO_TXT.novo_contrato;\n"
                  "} else if (c.variante === 'ja_encaminhado' && c.pacote && c.pacote.motivo === 'novo_contrato') {\n"
                  "  DET = 'Pelo tempo em aberto, este caso exige novo contrato. O pedido já foi encaminhado à cobrança terceirizada, que dará o retorno.';\n", r)
        n["parameters"]["jsCode"] = js


def ajustar_03_saida_18(d):
    """O 18 pode terminar na saída 1 (ramo falso de um IF): as duas saídas seguem para Carregar lote."""
    con = d["connections"].get("Entender mídias (fluxo 18)", {}).get("main", [])
    if len(con) < 2 or not con[1]:
        _ligar(d, "Entender mídias (fluxo 18)", "Carregar lote", 1)


def gravar_novos(dst):
    for slug, d in (("17-codigo-do-dia", fluxo_17()), ("18-entender-midia", fluxo_18())):
        with open(os.path.join(dst, slug + ".json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=2)
        print("ok", slug, len(d["nodes"]), "nos")


def aplicar(pre, d):
    if pre == "03":
        ajustar_03_prompt(d); ajustar_03_validar(d); ajustar_03_contexto(d); ajustar_03_card(d); ajustar_03_fluxos(d); ajustar_03_repetido(d); ajustar_03_resposta_descartada(d); ajustar_03_contexto_pedidos(d); ajustar_conversa_e_proximo(d, "03"); ajustar_03_duvida(d); ajustar_03_agradecimento(d); ajustar_03_varios_pedidos(d); ajustar_03_saida_18(d)
    if pre == "06":
        ajustar_06_cnpj(d); ajustar_06_novo_contrato(d); ajustar_06_historico_boletos(d); ajustar_06_boleto_futuro(d); ajustar_conversa_e_proximo(d, "06")
    if pre == "11":
        ajustar_11_codigo(d); ajustar_11_novo_contrato(d)


if __name__ == "__main__":
    pasta = sys.argv[1]
    for f in sorted(os.listdir(pasta)):
        pre = f[:2]
        if not f.endswith(".json") or pre not in ("03", "06", "11"):
            continue
        caminho = os.path.join(pasta, f)
        d = json.load(open(caminho, encoding="utf-8"))
        antes = json.dumps(d, ensure_ascii=False, sort_keys=True)
        aplicar(pre, d)
        if json.dumps(d, ensure_ascii=False, sort_keys=True) != antes:
            with open(caminho, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(d, fh, ensure_ascii=False, indent=2)
            print("ajustado", f)
    gravar_novos(pasta)
