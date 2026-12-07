"""Le os workflows exportados do n8n (pasta WorkFlow), aplica padronizacao e correcoes e grava em n8n/workflows/.
Uso: python -I n8n/tools/padronizar.py <pasta_origem> <pasta_destino>
Idempotente: roda sempre a partir do original."""
import json, re, sys, glob, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ajustes_tempo import ajustar_03_tempo, ajustar_07_fechar
from ajustes_pessoa import ajustar_03_pessoa
from ajustes_revistoria import ajustar_06_regras, ajustar_06_download, ajustar_11_regras
import ajustes_escala
import ajustes_cobertura

SRC, DST = sys.argv[1], sys.argv[2]
os.makedirs(DST, exist_ok=True)
ID_00 = "hGwryb4Wx8GIuiC0"
NOMES = {  # prefixo -> (nome padrao, arquivo)
    "00": ("00 - Tratamento de erros", "00-tratamento-de-erros"),
    "01": ("01 - Entrada", "01-entrada"),
    "02": ("02 - Fechar lotes", "02-fechar-lotes"),
    "03": ("03 - Processar lote (IA)", "03-processar-lote-ia"),
    "04": ("04 - Resposta da equipe", "04-resposta-da-equipe"),
    "05": ("05 - Enviar saidas", "05-enviar-saidas"),
    "06": ("06 - Consultar associado (SGA)", "06-consultar-associado"),
    "07": ("07 - Manutencao", "07-manutencao"),
    "11": ("11 - Responder consulta", "11-responder-consulta"),
    "12": ("12 - Alteracao de cadastro", "12-alteracao-de-cadastro"),
    "13": ("13 - Revistoria (upload)", "13-revistoria-upload"),
    "14": ("14 - Resumos de conversa", "14-resumos-de-conversa"),
}
# fluxos com polling ou que passam token do SGA: nao guardar execucoes bem-sucedidas
SEM_HISTORICO_OK = {"01", "02", "04", "05", "06", "07"}
NOME_POR_ID = {}

def jtxt(x): return json.dumps(x, ensure_ascii=False)

def ajustar_03(d):
    nd = {n["name"]: n for n in d["nodes"]}
    # 1) contexto por GRUPO, nao por pessoa
    q = nd["Montar contexto"]["parameters"]["query"]
    q = q.replace("AND t.group_id = $3::bigint AND t.participant_id = $4::bigint AND t.state IN ('awaiting_data', 'awaiting_inspection')",
                  "AND t.group_id = $3::bigint AND t.state IN ('awaiting_data', 'awaiting_inspection')")
    q = q.replace("ORDER BY t.id DESC LIMIT 5),\ncited AS", """ORDER BY t.id DESC LIMIT 8),
recent_t AS (
  SELECT t.id FROM tickets t
  WHERE t.company_id = $1::bigint AND t.group_id = $3::bigint
    AND t.state IN ('replied', 'finished', 'awaiting_human', 'cancelled')
    AND t.updated_at > now() - interval '4 hours'
  ORDER BY t.updated_at DESC LIMIT 8),
cited AS""")
    q = q.replace("(SELECT COALESCE(jsonb_agg(COALESCE(m.text, m.caption) ORDER BY m.message_timestamp, m.id), '[]'::jsonb)",
                  "(SELECT split_part(COALESCE(pp.display_name, '?'), ' ', 1) FROM participants pp WHERE pp.id = t.participant_id) AS quem,\n         (t.participant_id = $4::bigint) AS meu,\n         (SELECT COALESCE(jsonb_agg(COALESCE(m.text, m.caption) ORDER BY m.message_timestamp, m.id), '[]'::jsonb)", 1)
    q = q.replace("(t.id IN (SELECT id FROM open_t)\n         OR (t.id IN (SELECT id FROM cited)",
                  "(t.id IN (SELECT id FROM open_t) OR t.id IN (SELECT id FROM recent_t)\n         OR (t.id IN (SELECT id FROM cited)")
    q = q.replace("left(COALESCE(m.text, m.caption), 300)", "left(COALESCE(m.text, m.caption), 600)")
    assert "recent_t AS" in q and "AS quem" in q and "participant_id = $4::bigint AND t.state IN" not in q
    nd["Montar contexto"]["parameters"]["query"] = q

    # 2) prompt
    js = nd["Preparar prompt"]["parameters"]["jsCode"]
    def sub(a, b):
        nonlocal js
        assert a in js, a[:60]
        js = js.replace(a, b, 1)
    sub("$env.CTX_MAX_CHARS ?? 4500", "$env.CTX_MAX_CHARS ?? 20000")
    sub("corta(mask(gc.participant_summary.text), 700)", "corta(mask(gc.participant_summary.text), 1500)")
    sub("corta(mask(gc.group_summary.text), 700)", "corta(mask(gc.group_summary.text), 1500)")
    sub("'- ' + corta(mask(x.text), 200)", "'- ' + corta(mask(x.text), 500)")
    sub("': ' + corta(mask(x.text), 200)).join", "': ' + corta(mask(x.text), 500)).join")
    sub("tickets[String(t.id)] = { estado: t.estado, destino: t.destino, faltando: t.faltando, aberto: !!t.aberto, textos: t.textos || [] };",
        "tickets[String(t.id)] = { estado: t.estado, destino: t.destino, faltando: t.faltando, aberto: !!t.aberto, textos: t.textos || [], meu: !!t.meu };")
    sub("' | assunto: ' + (t.intencao || '-') + ' | faltava: '",
        "' | pedido de: ' + (t.meu ? 'esta pessoa' : (String(t.quem || 'outra pessoa').trim().split(/\\s+/)[0] || 'outra pessoa') + ' (outra pessoa do grupo)') + ' | assunto: ' + (t.intencao || '-') + ' | faltava: '")
    sub("Você recebe as últimas mensagens de UMA pessoa. As marcadas \"nova\" ainda não foram tratadas; as outras são contexto. Recebe também um resumo do chat e do grupo, as mensagens recentes de outras pessoas e do robô no grupo, e os pedidos dela que esperam dados e, se ela citou uma mensagem, o pedido a que ela se refere.",
        """Você atende um GRUPO de WhatsApp. Recebe as mensagens de UMA pessoa; as marcadas "nova" ainda não foram tratadas e as outras são contexto. Mas o pedido pode ser de outra pessoa: a lista de pedidos mostra os pedidos de TODAS as pessoas do grupo, com quem pediu. Recebe também um resumo do chat e do grupo e as conversas recentes do grupo e do robô.
Como o grupo funciona: consultores mandam placa, CPF ou vídeo soltos, e o pedido real ("boleto", "situação") vem em outra mensagem, às vezes minutos depois ou de outra pessoa. Uma pessoa pode completar, corrigir ou cancelar o pedido de outra. Trate o pedido do associado, não o remetente: se a mensagem fala do mesmo associado de um pedido aberto ou recente, ligue-a a esse ticket, mesmo que ele seja de outra pessoa.""")
    sub("- humano: comprovante, negociação, cancelamento,",
        """- cancelar_pedido: a pessoa desiste de um pedido ABERTO do grupo ("cancela", "pode cancelar o pedido", "já resolvi", "deixa pra lá", "não precisa mais"), dela ou de outra pessoa. Use o ticket_id do pedido aberto (aguardando dados, revistoria ou equipe). Só use se houver pedido aberto na lista; se não houver, use ignorar. Atenção: pedir o cancelamento do CONTRATO de um associado (modelo "Solicitação de Cancelamento", "quero cancelar o plano", "venda do veículo") NÃO é isso: é humano com tema cancelamento. Resposta: confirme em uma frase que o pedido foi cancelado.
- humano: comprovante, negociação, cancelamento,""")
    sub("- complemento: a mensagem acrescenta ou corrige um pedido que já foi tratado (aparece como \"já tratado\"). Use o ticket_id dele.",
        "- complemento: a mensagem acrescenta ou corrige um pedido que já foi tratado (aparece como \"já tratado\"), seja da mesma pessoa ou de outra do grupo. Use o ticket_id dele.")
    nd["Preparar prompt"]["parameters"]["jsCode"] = js

    # 3) validacao: nova acao
    js = nd["Validar decisões"]["parameters"]["jsCode"]
    sub("'consultar', 'enviar_revistoria'];", "'consultar', 'enviar_revistoria', 'cancelar_pedido'];")
    sub("    if (acao === 'complemento' && !tid) {",
        """    if (acao === 'cancelar_pedido') {
      // so cancela pedido ABERTO do mesmo grupo (o contexto so traz tickets do grupo); senao a equipe decide
      if (!t || !['awaiting_data', 'awaiting_inspection', 'awaiting_human', 'new'].includes(t.estado)) { acao = 'humano'; motivo = 'cancelar_sem_pedido'; if (!intencao) intencao = 'outro'; }
    }
    if (acao === 'complemento' && !tid) {""")
    nd["Validar decisões"]["parameters"]["jsCode"] = js

    # 4) nó e rota de cancelar_pedido
    sw = nd["Qual ação?"]
    regra = json.loads(json.dumps(sw["parameters"]["rules"]["values"][-1]))
    regra["conditions"]["conditions"][0]["id"] = "c0a1c0a1-cafe-4bee-9bad-000000000001"
    regra["conditions"]["conditions"][0]["rightValue"] = "cancelar_pedido"
    regra["outputKey"] = "cancelar pedido"
    sw["parameters"]["rules"]["values"].append(regra)
    cn = d["connections"]["Qual ação?"]["main"]
    cn.insert(len(cn) - 1, [{"node": "Gravar: cancelar pedido", "type": "main", "index": 0}])
    base = nd["Gravar: pedir dados"]
    novo = json.loads(json.dumps(base))
    novo["name"] = "Gravar: cancelar pedido"
    novo["id"] = "5c1ce1a0-0000-4000-8000-00000000ca7c"
    novo["position"] = [base["position"][0], base["position"][1] + 1100]
    novo["parameters"]["query"] = """WITH p AS (SELECT $1::jsonb AS d),
ms AS (SELECT x::bigint AS id FROM p, jsonb_array_elements_text(p.d->'message_ids') x),
upd AS (
  UPDATE tickets t SET state = 'cancelled', closed_at = now()
  FROM p
  WHERE t.company_id = (p.d->>'company_id')::bigint AND t.id = NULLIF(p.d->>'ticket_id','')::bigint
    AND t.group_id = (p.d->>'group_id')::bigint
    AND t.state IN ('new', 'awaiting_data', 'awaiting_inspection', 'awaiting_human')
  RETURNING t.id, t.company_id),
links AS (
  INSERT INTO ticket_messages (company_id, ticket_id, message_id, link_type)
  SELECT u.company_id, u.id, ms.id, 'ai' FROM upd u CROSS JOIN ms
  ON CONFLICT DO NOTHING RETURNING 1),
ev AS (
  INSERT INTO ticket_events (company_id, ticket_id, type, author, batch_id, link_type, state_to, detail)
  SELECT u.company_id, u.id, 'state_change', 'member', (p.d->>'batch_id')::bigint, 'ai', 'cancelled',
         jsonb_build_object('reason', 'cancelado_no_grupo', 'by_participant', (p.d->>'participant_id')::bigint)
  FROM upd u CROSS JOIN p RETURNING 1)
SELECT (SELECT id FROM upd LIMIT 1) AS ticket_id, p.d AS d FROM p;"""
    d["nodes"].append(novo)
    d["connections"]["Gravar: cancelar pedido"] = {"main": [[{"node": "Tem resposta para o consultor?", "type": "main", "index": 0}]]}

def tpl(txt):
    """texto -> conteudo seguro para template literal JS, mantendo {{EMPRESA}}/{{INSTRUCOES}}."""
    txt = txt.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")
    return txt.replace("{{EMPRESA}}", "${empresa}").replace("{{INSTRUCOES}}", "${instrucoes}")

def ler(nome):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "prompts", nome), encoding="utf-8") as fh:
        return fh.read().strip()

CARD_SQL_03 = """WITH p AS (SELECT $1::jsonb AS d),
g AS (SELECT wg.id, wg.group_jid FROM wa_groups wg, p
      WHERE wg.company_id = (p.d->>'company_id')::bigint AND wg.active AND 'attendance' = ANY(wg.roles) ORDER BY wg.id LIMIT 1),
msgs AS (SELECT string_agg('- ' || left(COALESCE(m.text, m.caption, '[' || m.type || ']'), 400), E'\\n' ORDER BY m.message_timestamp, m.id) AS t
         FROM messages m, p WHERE m.id IN (SELECT x::bigint FROM jsonb_array_elements_text(p.d->'message_ids') x)),
who AS (SELECT COALESCE(pa.display_name, '?') AS quem, COALESCE(wg.name, 'grupo') AS grupo
        FROM p LEFT JOIN participants pa ON pa.id = (p.d->>'participant_id')::bigint LEFT JOIN wa_groups wg ON wg.id = (p.d->>'group_id')::bigint)
SELECT CASE WHEN g.id IS NOT NULL AND (p.d->>'reason') IS DISTINCT FROM 'ia_falhou' THEN enqueue_outbox(
         p_company := (p.d->>'company_id')::bigint, p_destination_jid := g.group_jid, p_type := 'registration_group_notice',
         p_text := 'Pessoal, preciso de uma ajuda com um pedido.' || E'\\n' || 'Consultor: ' || who.quem || ' (' || who.grupo || ')' || E'\\n'
                   || COALESCE('Resumo: ' || NULLIF(p.d->>'team_summary', '') || E'\\n', '') || 'Mensagens:' || E'\\n' || COALESCE(msgs.t, '-') || E'\\n'
                   || 'Já avisei o consultor que estamos verificando.',
         p_key := 'human_card:' || (p.d->>'batch_id') || ':' || (p.d->>'position'), p_mode := p.d->>'mode',
         p_group := g.id, p_ticket := NULLIF($2::text, '')::bigint, p_batch := (p.d->>'batch_id')::bigint) END AS card_outbox_id,
       NULLIF($2::text, '')::bigint AS ticket_id, p.d AS d
FROM p LEFT JOIN g ON true CROSS JOIN msgs CROSS JOIN who;"""

CARD_SQL_11 = """WITH t AS (
  SELECT t.id, t.company_id, COALESCE(pa.display_name, '?') AS quem, COALESCE(g.name, 'grupo') AS grupo,
    (SELECT string_agg('- ' || left(COALESCE(m.text, m.caption, '[' || m.type || ']'), 400), E'\\n' ORDER BY m.message_timestamp, m.id)
       FROM ticket_messages tm JOIN messages m ON m.company_id = tm.company_id AND m.id = tm.message_id
      WHERE tm.company_id = t.company_id AND tm.ticket_id = t.id) AS msgs
  FROM tickets t JOIN wa_groups g ON g.id = t.group_id LEFT JOIN participants pa ON pa.id = t.participant_id
  WHERE t.company_id = $1::bigint AND t.id = $2::bigint)
SELECT CASE WHEN NULLIF($4::text, '') IS NOT NULL THEN enqueue_outbox(
         p_company := $1::bigint, p_destination_jid := $4::text, p_type := 'registration_group_notice',
         p_text := 'Pessoal, preciso de uma ajuda com um pedido.' || E'\\n' || 'Consultor: ' || t.quem || ' (' || t.grupo || ')' || E'\\n'
                   || 'Motivo: ' || (CASE $3::text WHEN 'inativo' THEN 'associado inativo' WHEN 'novo_contrato' THEN 'pelo tempo em aberto exige novo contrato'
                        WHEN 'sem_boleto' THEN 'não localizei boleto em aberto' WHEN 'divergencia_nome' THEN 'dados informados não conferem com o cadastro'
                        WHEN 'erro_sga' THEN 'sistema do associado indisponível' WHEN 'erro_codigo_dia' THEN 'não consegui obter o código do dia'
                        ELSE 'precisa de conferência da equipe' END) || E'\\n' || 'Mensagens:' || E'\\n' || COALESCE(t.msgs, '-') || E'\\n'
                   || 'Já avisei o consultor que estamos verificando.',
         p_key := 'human_card:ticket:' || t.id, p_mode := $6::text, p_group := NULLIF($5::text, '')::bigint, p_ticket := t.id) END AS card_outbox_id
FROM t;"""

def ajustar_03_conversa(d):
    nd = {n["name"]: n for n in d["nodes"]}
    # empresa e instrucoes por associacao
    q = nd["Carregar lote"]["parameters"]["query"]
    a = "g.group_jid AS jid_origem, c.instance AS instancia, c.slug AS tenant_id"
    assert a in q
    nd["Carregar lote"]["parameters"]["query"] = q.replace(a, a + ",\n       c.name AS empresa_nome,\n       (SELECT cc.value #>> '{}' FROM company_config cc WHERE cc.company_id = b.company_id AND cc.key = 'bot_instructions') AS instrucoes")
    js = nd["Preparar prompt"]["parameters"]["jsCode"]
    def sub(a, b):
        nonlocal js
        assert a in js, a[:70]
        js = js.replace(a, b, 1)
    sub("const lote = $('Carregar lote').first().json;\n",
        "const lote = $('Carregar lote').first().json;\nconst empresa = lote.empresa_nome || 'associação';\nconst instrucoes = lote.instrucoes ? '\\nInstruções específicas desta associação: ' + String(lote.instrucoes).slice(0, 2000) : '';\n")
    i0 = js.index("Você é o assistente de atendimento")
    i1 = js.index("Nunca use uma frase pronta.") + len("Nunca use uma frase pronta.")
    js = js[:i0] + tpl(ler("03-persona.txt")) + js[i1:]
    sub("Responda SOMENTE com JSON, neste formato:", tpl(ler("03-exemplos.txt")) + "\n\nResponda SOMENTE com JSON, neste formato:")
    sub("Resposta: um reconhecimento curto e honesto de que recebeu e encaminhou à equipe responsável, sem prometer prazo e sem dizer o que será feito.",
        "Resposta: fale como uma colega. Diga que entendeu o pedido (cite o assunto com naturalidade), que já passou para a equipe responsável e que estão verificando. Não prometa prazo e não invente informação. Preencha também resumo_equipe: 1 a 2 frases objetivas para a equipe, dizendo quem pediu o quê, sobre qual associado (pode citar a placa como escrita) e onde está a dúvida.")
    sub('"codigo_dia":null,"tema":null,"ref_consulta":null,"objetivo":null,"resposta":"texto"}',
        '"codigo_dia":null,"tema":null,"ref_consulta":null,"objetivo":null,"resumo_equipe":null,"resposta":"texto"}')
    sub("- Resposta com até 2 frases e 250 caracteres, sem links.", "- Resposta de uma a três frases, até 350 caracteres, sem links e sem CPF, placa ou telefone.")
    sub("- Na dúvida, use humano.", "- Resolva você mesma tudo o que for possível (boleto, situação, pedir o dado que falta, cancelar pedido, complemento). Use humano só quando realmente não souber ou precisar de decisão da equipe; nesse caso a equipe recebe um resumo seu e o consultor é avisado de que estão verificando.")
    sub("- humano: comprovante,", "- humano (apenas quando não for possível resolver): comprovante,")
    nd["Preparar prompt"]["parameters"]["jsCode"] = js

    js = nd["Validar decisões"]["parameters"]["jsCode"]
    sub("r.length > 300 ||", "r.length > 400 ||")
    sub("resposta: respostaFixa || ((acao === 'humano' && p.acao !== 'humano') ? null : p.resposta),  // MUDANÇA 4",
        "resposta: ((acao === 'humano' && p.acao !== 'humano') ? null : p.resposta) || respostaFixa,  // IA primeiro; texto fixo so se a IA nao respondeu",
        ) if "resposta: respostaFixa ||" in js else None
    sub("      resumo, consulta, saudacao_junto: !!p.saudacao_junto });\n    for (const ex of extras)",
        "      resumo, consulta, saudacao_junto: !!p.saudacao_junto, resumo_equipe: p.resumo_equipe });\n    for (const ex of extras)")
    sub("summary: o.resumo || null,", "summary: o.resumo || null, team_summary: o.resumo_equipe ? limpa(o.resumo_equipe, 400) : null,")
    nd["Validar decisões"]["parameters"]["jsCode"] = js

    # card para a equipe quando o bot passa o caso adiante
    base = nd["Gravar: humano (IA só sugere)"]
    card = json.loads(json.dumps(base))
    card["name"] = "Card para a equipe (resumo)"
    card["id"] = "5c1ce1a0-0000-4000-8000-0000000ca2d1"
    card["position"] = [base["position"][0] + 260, base["position"][1] + 140]
    card["parameters"]["query"] = CARD_SQL_03
    card["parameters"]["options"] = {"queryReplacement": "={{ [JSON.stringify($json.d ?? $json), $json.ticket_id ?? ''] }}"}
    d["nodes"].append(card)
    d["connections"]["Gravar: humano (IA só sugere)"] = {"main": [[{"node": "Card para a equipe (resumo)", "type": "main", "index": 0}]]}
    d["connections"]["Card para a equipe (resumo)"] = {"main": [[{"node": "Tem resposta para o consultor?", "type": "main", "index": 0}]]}

def ajustar_11(d):
    nd = {n["name"]: n for n in d["nodes"]}
    js = nd["Preparar redação"]["parameters"]["jsCode"]
    def sub(a, b):
        nonlocal js
        assert a in js, a[:70]
        js = js.replace(a, b, 1)
    sub("Você escreve respostas curtas de um assistente de cobrança de uma empresa de proteção veicular, pelo WhatsApp, para consultores internos. Português do Brasil, tom empresarial e cordial, sem \"Oi\", sem emoji, sem gírias. Escreva com suas palavras, em até 2 frases e 250 caracteres.",
        "Você é uma atendente de cobrança de uma associação de proteção veicular e responde, pelo WhatsApp, a um consultor interno que fez um pedido no grupo. Fale como uma colega atenciosa e experiente: natural, direta e educada, em português do Brasil, sem emoji, sem gírias e sem \"Oi\". Se souber o primeiro nome do consultor (dados.pessoa), pode chamá-lo pelo nome; retome o que ele pediu e escreva com suas palavras, variando a estrutura, sem frases prontas. Em até 3 frases e 350 caracteres.")
    sub("revistoria: 'Informe que, para liberar o boleto (ou a ativação, se objetivo for ativar), é necessária a revistoria do veículo. Peça de 3 a 4 fotos (frente, traseira e laterais) ou um vídeo 360° e o código do dia, enviados em resposta a esta mensagem. Não cite valores, datas, motivo do débito nem o nome do associado.',",
        "revistoria: 'Explique que, para liberar o boleto (ou a ativação, se objetivo for ativar), é necessária a revistoria do veículo. Peça de 3 a 4 fotos (frente, traseira e laterais) ou um vídeo 360° mostrando o código do dia, enviados em resposta a esta mensagem, e escreva o código do dia exatamente como está em dados.codigo_dia. Se dados.terceirizada for verdadeiro, diga que o boleto será solicitado à terceirizada, que dará o retorno. Não cite valores, datas, motivo do débito nem o nome do associado.',")
    sub("humano: 'Informe que o pedido foi encaminhado à equipe responsável, sem prometer prazo e sem detalhar o motivo.',",
        "humano: 'Diga com naturalidade que passou o pedido para a equipe responsável e que estão verificando, sem prometer prazo. Se dados.motivo for inativo (associado inativo), novo_contrato (pelo tempo em aberto exige novo contrato), sem_boleto (não localizou boleto em aberto), divergencia_nome (dados não conferem com o cadastro), erro_sga (sistema indisponível) ou erro_codigo_dia (não conseguiu o código do dia), explique isso em uma frase.',")
    sub("const dados = { objetivo:", "const dados = { pessoa: String((c.consulta && c.consulta.requester) || '').trim().split(/\\s+/)[0] || null, objetivo:")
    nd["Preparar redação"]["parameters"]["jsCode"] = js

    # IA escreve; o texto fixo vira so o plano B
    js = nd["Extrair texto"]["parameters"]["jsCode"]
    sub("t.length > 300 ||", "t.length > 400 ||")
    sub("if (DET) { t = DET; ok = true; }",
        "// a IA escreve; o texto pronto so entra se a IA falhou ou, na revistoria, esqueceu o codigo do dia\n"
        "if (DET && (invalido || (c.variante === 'revistoria' && !String(t).includes(String(c.codigo_dia))))) { t = DET; ok = true; }")
    nd["Extrair texto"]["parameters"]["jsCode"] = js

    # card quando cai em humano
    q = nd["Gravar humano"]["parameters"]["query"]
    a = "$4::jsonb AS pacote, 'humano'::text AS variante"
    assert a in q
    q = q.replace(a, "(SELECT g.group_jid FROM wa_groups g WHERE g.company_id = t.company_id AND g.active AND 'attendance' = ANY(g.roles) ORDER BY g.id LIMIT 1) AS jid_atendimento,\n  (SELECT g.id FROM wa_groups g WHERE g.company_id = t.company_id AND g.active AND 'attendance' = ANY(g.roles) ORDER BY g.id LIMIT 1) AS grupo_atendimento_id,\n  " + a)
    nd["Gravar humano"]["parameters"]["query"] = q
    base = nd["Gravar humano"]
    card = json.loads(json.dumps(base))
    card["name"] = "Card para a equipe (resumo)"
    card["id"] = "5c1ce1a0-0000-4000-8000-0000000ca2d2"
    card["position"] = [base["position"][0] + 260, base["position"][1] + 160]
    card["parameters"]["query"] = CARD_SQL_11
    card["parameters"]["options"] = {"queryReplacement": "={{ [$json.company_id, $json.ticket_id, $json.pacote?.motivo ?? '', $json.jid_atendimento ?? '', $json.grupo_atendimento_id ?? '', $json.modo] }}"}
    d["nodes"].append(card)
    d["connections"]["Gravar humano"]["main"][0].append({"node": "Card para a equipe (resumo)", "type": "main", "index": 0})

def ajustar_03_dados(d):
    """O bot repetia o que faltava de um pedido antigo mesmo com o dado ja informado: agora o codigo calcula o que ja
    foi informado e o que falta, mostra isso a IA e corrige a resposta se ela pedir de novo algo que ja chegou."""
    nd = {n["name"]: n for n in d["nodes"]}
    js = nd["Preparar prompt"]["parameters"]["jsCode"]
    def sub(a, b):
        nonlocal js
        assert a in js, a[:70]
        js = js.replace(a, b, 1)
    sub("const tickets = {};\n", r"""// o que ja foi informado (calculado em codigo, sobre o texto original): a IA nao deve adivinhar isso
const achados = txts => {
  const t = txts.join('\n');
  const reEm = /[\w.+-]+@[\w-]+\.[\w.-]+/g;
  const email = (t.match(reEm) || []).length > 0;
  const semEm = t.replace(reEm, ' ');
  const reCpf = /(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)/g;
  const cpf = reCpf.test(semEm);
  const semCpf = semEm.replace(/(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)/g, ' ');
  const placa = /\b[A-Za-z]{3}-?\d[A-Za-z0-9]\d{2}\b/.test(semCpf);
  const semPlaca = semCpf.replace(/\b[A-Za-z]{3}-?\d[A-Za-z0-9]\d{2}\b/g, ' ');
  const tel = /(?:\+?55\s?)?\(?\b\d{2}\)?\s?9?\d{4}[-\s]?\d{4}\b/.test(semPlaca);
  const querEmail = /e-?mail/i.test(t), querTel = /telefone|celular|whats|fone/i.test(t);
  const falta = [];
  if (!placa && !cpf) falta.push('a placa ou o CPF do associado');
  if (querEmail && !email) falta.push('o novo e-mail');
  if (querTel && !tel) falta.push('o novo telefone');
  const tem = [placa && 'placa', cpf && 'CPF', email && 'e-mail', tel && 'telefone'].filter(Boolean);
  return { tem, falta, cadastro: querEmail || querTel };
};
const novasTxt = (lote.mensagens || []).map(x => x.texto ?? x.legenda ?? '').filter(Boolean);
const tickets = {};
""")
    sub("' | assunto: ' + (t.intencao || '-') + ' | faltava: ' + (t.faltando || '-') + ' | mensagens: ' + tx;",
        "' | assunto: ' + (t.intencao || '-') + ' | faltava: ' + (t.faltando || '-') + ' | mensagens: ' + tx + dadosTk(t);")
    sub("const tl = (Array.isArray(ctx.tickets_ctx)",
        "const dadosTk = t => { if (!t.aberto) return ''; const a = achados([...(t.textos || []), ...novasTxt]); if (!a.cadastro) return ''; return '\\n   -> JÁ INFORMADO (contando as mensagens novas): ' + (a.tem.join(', ') || 'nada') + ' | AINDA FALTA: ' + (a.falta.join(' e ') || 'nada, o pedido está completo'); };\nconst tl = (Array.isArray(ctx.tickets_ctx)")
    sub("- pedir_dados: há um pedido, mas falta dado. Pergunte só o que falta, em uma frase.",
        "- pedir_dados: há um pedido, mas falta dado. Pergunte só o que falta, em uma frase. Se o pedido aberto mostra \"JÁ INFORMADO\" e \"AINDA FALTA\", isso é a verdade: nunca peça de novo o que já está em JÁ INFORMADO, mesmo que o campo \"faltava\" antigo diga outra coisa; peça somente o que está em AINDA FALTA, reconhecendo o que a pessoa acabou de mandar (\"Anotei a placa, falta só o novo e-mail\"). Se não falta nada, o pedido está completo: use abrir_cadastro.")
    nd["Preparar prompt"]["parameters"]["jsCode"] = js

    js = nd["Validar decisões"]["parameters"]["jsCode"]
    sub("    let consulta = null; let extras = [];",
        r"""    // confere o que a IA pediu contra o que o codigo ve nas mensagens (nao repetir pedido de dado que ja chegou)
    if (acao === 'pedir_dados' && t && t.aberto) {
      const todos = [...(t.textos || []), ...cods.map(c => prep.msgs[c].texto || '')];
      const x2 = extrair(todos); const txtAll = todos.join(' ');
      const querEmail = /e-?mail/i.test(txtAll), querTel = /telefone|celular|whats|fone/i.test(txtAll);
      if (querEmail || querTel) {
        const temId = x2.placas.length >= 1 || x2.cpfs.length >= 1;
        const falta = [];
        if (!temId) falta.push('a placa ou o CPF do associado');
        if (querEmail && !x2.emails.length) falta.push('o novo e-mail');
        if (querTel && !x2.tels.length) falta.push('o novo telefone');
        if (falta.length) {
          faltando = falta.join(' e ');
          if (temId && /placa|cpf/i.test(String(p.resposta || '')) && !/anotei|recebi|registrei|já tenho|ja tenho|obrigad|certo,/i.test(String(p.resposta || ''))) { p.resposta = null; respostaFixa = 'Anotei o dado do associado. Falta só ' + falta.join(' e ') + '.'; motivo = 'dado_ja_informado'; }
        } else {
          acao = 'abrir_cadastro'; intencao = 'alteracao_cadastro'; faltando = null;
          if (!TIPOS[p.alteracao]) p.alteracao = querEmail ? 'email' : 'telefone';
          p.resposta = null; respostaFixa = 'Encaminhei ao Cadastro o pedido de alteração e pedi que entrem em contato com você.'; motivo = 'completou_pedido';
        }
      }
    }
    let consulta = null; let extras = [];""")
    nd["Validar decisões"]["parameters"]["jsCode"] = js

def main():
    arquivos = {os.path.basename(f)[:2]: f for f in glob.glob(os.path.join(SRC, "*.json"))}
    for pre, f in sorted(arquivos.items()):
        d = json.load(open(f, encoding="utf-8"))
        nome, slug = NOMES[pre]
        NOME_POR_ID[d["id"]] = nome
        d["name"] = nome
        d["pinData"] = {}
        d["active"] = False                      # ativar so depois da conferencia
        st = d.setdefault("settings", {})
        st["timezone"] = "America/Sao_Paulo"
        st["saveManualExecutions"] = False
        st["saveDataErrorExecution"] = "all"
        st["saveDataSuccessfulExecution"] = "none" if pre in SEM_HISTORICO_OK else "all"
        if pre != "00":
            st["errorWorkflow"] = ID_00
        if pre == "03":
            ajustar_03(d)
            ajustar_03_conversa(d)
            ajustar_03_dados(d)
            ajustar_03_tempo(d)
            ajustar_03_pessoa(d)
        if pre == "11":
            ajustar_11(d)
            ajustar_11_regras(d)
        if pre == "06":
            ajustar_06_regras(d)
            ajustar_06_download(d)
        if pre == "07":
            ajustar_07_fechar(d)
        ajustes_escala.aplicar(pre, d)   # filas lotes/consultas, ritmo de envio, tipo human_card
        ajustes_cobertura.aplicar(pre, d)   # codigo do dia, CNPJ, evento, historico, audio/imagem
        for n in d["nodes"]:
            if n.get("notes") and "CONFIGURAR_ID_FLUXO_13" in n["notes"]:
                n["notes"] = n["notes"].replace(" Trocar CONFIGURAR_ID_FLUXO_13 pelo id do fluxo 13 importado.", "")
        d["_slug"] = slug
        arquivos[pre] = d
    # nomes dos sub-fluxos nos nos "Executar workflow"
    for pre, d in arquivos.items():
        for n in d["nodes"]:
            if n["type"].endswith("executeWorkflow"):
                wid = n["parameters"].get("workflowId", {})
                if isinstance(wid, dict) and wid.get("value") in NOME_POR_ID:
                    wid["cachedResultName"] = NOME_POR_ID[wid["value"]]
        slug = d.pop("_slug")
        with open(os.path.join(DST, slug + ".json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=2)
        print("ok", slug, len(d["nodes"]), "nos")
    ajustes_escala.gravar_novos(DST)   # 15 e 16: consumidores das filas
    ajustes_cobertura.gravar_novos(DST)   # 17 codigo do dia, 18 entender midia
main()
