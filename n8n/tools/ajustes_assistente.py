"""Assistente de dados (nome padrão "Ari"; company_config.assistant_name). Depende da migração 0014.

- 01 - Entrada: aceita também conversa 1:1 (o ingest só grava números liberados em wa_groups kind='direct').
  Depois de gravar, decide se a mensagem é para o assistente: privado com papel `assistant`, ou mensagem
  de texto num grupo que começa (ou termina) chamando o nome, vinda de alguém em assistant_users. Nesse
  caso marca a mensagem como tratada (o 02/03 não a pega) e chama o fluxo 19 sem esperar.
- 19 - Assistente de dados: a IA transforma a pergunta num SELECT sobre as views assist_*, o banco executa
  por assistant_query() (somente leitura, escopo por empresa), uma correção automática se der erro, e a
  IA redige a resposta curta. A resposta sai pela outbox (tipo assistant_reply), citando a pergunta.

Uso: python -I n8n/tools/ajustes_assistente.py n8n/workflows    (idempotente)"""
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ajustes_cobertura import _uid, _nos, _sub, _ligar, _exec, _code, _pg, _se, CRED_OPENAI, CRED_EVO, ID_00  # noqa: E402

ID_19 = "q19AssistenteDad"
ID_06, NOME_06 = "b0HaeHT6xNTyOSWl", "06 - Consultar associado (SGA)"
NOME_19 = "19 - Assistente de dados"

# ---------------------------------------------------------------- 01
NORMALIZAR_ANTES = "if (!groupJid || !messageId || !String(groupJid).endsWith('@g.us')) continue;"
NORMALIZAR_DEPOIS = """const direto = /@(s\\.whatsapp\\.net|lid)$/.test(String(groupJid || ''));   // 1:1 (o ingest só aceita números liberados)
    if (!groupJid || !messageId || !(String(groupJid).endsWith('@g.us') || direto)) continue;"""
CONTATO_ANTES = "contact_id: d.participant ?? key.participant ?? p.participant ?? null,\n        contact_alt: key.participantAlt ?? d.participantAlt ?? d.senderPn ?? key.senderPn ?? null,"
CONTATO_DEPOIS = ("contact_id: direto ? groupJid : (d.participant ?? key.participant ?? p.participant ?? null),\n"
                  "        contact_alt: direto ? (key.remoteJidAlt ?? key.senderPn ?? d.senderPn ?? null)\n"
                  "                            : (key.participantAlt ?? d.participantAlt ?? d.senderPn ?? key.senderPn ?? null),")

PARA_ASSISTENTE = """WITH m AS (
  SELECT m.id, m.company_id, m.group_id, m.participant_id, m.author_type, m.type, btrim(coalesce(m.text, '')) AS texto
  FROM messages m WHERE m.id = $1::bigint
), n AS (
  SELECT coalesce((SELECT cc.value #>> '{}' FROM company_config cc, m WHERE cc.company_id = m.company_id AND cc.key = 'assistant_name'), 'Ari') AS nome
)
SELECT m.id AS message_id,
       (m.author_type IN ('member', 'attendant')
        AND ((m.type = 'text' AND m.texto <> '') OR (m.type = 'audio' AND g.kind = 'direct'))   -- áudio: só no privado
        AND ('assistant' = ANY (g.roles)
             OR (cardinality(assistant_scope(m.company_id, m.participant_id)) > 0
                 AND (m.texto ~* ('^\\W*@?' || n.nome || '\\M') OR m.texto ~* ('\\m' || n.nome || '\\W*$'))))) AS assistente
FROM m JOIN wa_groups g ON g.company_id = m.company_id AND g.id = m.group_id CROSS JOIN n;"""

MARCAR = "UPDATE messages SET handled_at = coalesce(handled_at, now()) WHERE id = $1::bigint RETURNING id AS message_id;"


def ajustar_01(d):
    nos = _nos(d)
    if "Marcar como do assistente" in nos:   # no 1:1 o ingest já marca handled_at: o UPDATE tem de devolver o id mesmo assim
        nos["Marcar como do assistente"]["parameters"]["query"] = MARCAR
    n = nos["Normalizar payload Evolution"]
    js = n["parameters"]["jsCode"]
    if "const direto" not in js:
        js = _sub(js, NORMALIZAR_ANTES, NORMALIZAR_DEPOIS, "01 normalizar")
        js = _sub(js, CONTATO_ANTES, CONTATO_DEPOIS, "01 contato")
        js = _sub(js, "// Webhook da Evolution", "// Webhook da Evolution (grupos e conversas 1:1 liberadas)", "01 cabeçalho")
        n["parameters"]["jsCode"] = js
    if "É para o assistente?" in nos:
        nos["É para o assistente?"]["parameters"]["query"] = PARA_ASSISTENTE   # sempre a versão atual (áudio no privado)
        return
    d["nodes"] += [
        _pg("É para o assistente?", PARA_ASSISTENTE, "={{ [$json.message_id] }}", [1100, -40]),
        _se("Chamou o assistente?", "={{ $json.assistente === true }}", [1320, -40]),
        _pg("Marcar como do assistente", MARCAR, "={{ [$json.message_id] }}", [1540, -140]),
        _exec("Chamar 19 - Assistente de dados", ID_19, NOME_19, {"message_id": "={{ $json.message_id }}"}, [1760, -140], wait=False),
    ]
    _ligar(d, "Resultado da ingestão", "É para o assistente?", 0)
    _ligar(d, "É para o assistente?", "Chamou o assistente?")
    _ligar(d, "Chamou o assistente?", "Marcar como do assistente", 0)
    _ligar(d, "Chamou o assistente?", "Mensagem nova (o lote fecha no fluxo 02)", 1)
    _ligar(d, "Marcar como do assistente", "Chamar 19 - Assistente de dados")


# ---------------------------------------------------------------- 01: numero compartilhado (migracao 0015)
INGEST_ANTES = "to_jsonb(COALESCE((SELECT c.slug FROM companies c WHERE c.instance = $2::text AND c.active), $2::text))));"
INGEST_DEPOIS = ("to_jsonb(COALESCE(resolve_company_slug($2::text, $1::jsonb->>'group_id', $1::jsonb->>'contact_alt'), $2::text))));\n"
                 "-- um numero pode atender varias empresas: a empresa sai do grupo (ou do numero 1:1) cadastrado")


def ajustar_01_instancia(d):
    n = _nos(d)["Ingerir mensagem (ingest_message)"]
    q = n["parameters"]["query"]
    if "resolve_company_slug" not in q:
        n["parameters"]["query"] = _sub(q, INGEST_ANTES, INGEST_DEPOIS, "01 ingest")


# ---------------------------------------------------------------- 19
CONTEXTO_19 = """SELECT m.id AS message_id, m.company_id, m.group_id, m.wa_message_id, btrim(coalesce(m.text, '')) AS pergunta,
       g.group_jid AS destino, g.mode AS modo, g.kind AS tipo_chat, g.name AS grupo, coalesce(pa.display_name, '') AS quem,
       coalesce((SELECT cc.value #>> '{}' FROM company_config cc WHERE cc.company_id = m.company_id AND cc.key = 'assistant_name'), 'Ari') AS nome,
       assistant_scope(m.company_id, m.participant_id) AS escopo,
       (SELECT coalesce(json_agg(json_build_object('company_id', c.id, 'empresa', c.name) ORDER BY c.id), '[]')
          FROM companies c WHERE c.id = ANY (assistant_scope(m.company_id, m.participant_id))) AS empresas,
       (SELECT c.name FROM companies c WHERE c.id = m.company_id) AS empresa_atual,
       (SELECT coalesce(json_agg(h ORDER BY h.em), '[]') FROM (
          SELECT left(q.text, 300) AS pergunta, left(o.text, 600) AS resposta, o.created_at AS em
            FROM outbox o JOIN messages q ON q.company_id = o.company_id AND o.key = 'assist:' || q.id
           WHERE o.company_id = m.company_id AND o.type = 'assistant_reply' AND q.participant_id = m.participant_id
             AND q.id <> m.id AND o.created_at > now() - interval '30 minutes'
           ORDER BY o.created_at DESC LIMIT 4) h) AS historico,
       to_char(now() AT TIME ZONE 'America/Sao_Paulo', 'YYYY-MM-DD HH24:MI') AS agora
FROM messages m
JOIN wa_groups g ON g.company_id = m.company_id AND g.id = m.group_id
LEFT JOIN participants pa ON pa.company_id = m.company_id AND pa.id = m.participant_id
WHERE m.id = $1::bigint;"""

ESQUEMA = """VIEWS DISPONÍVEIS (PostgreSQL; só estas; datas já em horário de Brasília, timestamp sem fuso):
assist_empresas(company_id, empresa, slug)
assist_grupos(group_id, company_id, empresa, grupo, tipo ['group'|'direct'], papeis text[] ['support' = grupo de solicitações dos consultores, 'outsourced' = terceirizada, 'registration' = cadastro, 'attendance' = atendimento, 'alert', 'events'], modo ['active' = bot respondendo | 'shadow' = só observando], ativo)
assist_pedidos(pedido_id, codigo, company_id, empresa, group_id, grupo, consultor, tipo_pedido ['boleto','situacao','pagamento_nao_baixado','vencimento','novo_contrato','reembolso','cancelamento','alteracao_cadastro','outro'], situacao ['novo','aguardando_dados','consultando','aguardando_sga','aguardando_revistoria','com_a_equipe','respondido','concluido','expirado','cancelado','erro'], resultado [ex.: 'answered' = respondido pelo bot, 'forwarded_outsourced' = enviado à cobrança terceirizada, 'forwarded_registration' = enviado ao cadastro, 'no_reply_timeout', 'inspection_timeout'], motivo_equipe [por que foi para a equipe; ex.: 'tema_cancelamento', 'tema_vencimento', 'tema_evento'], faltando, destino ['cobranca'|'cadastro'], tipo_identificador ['cpf'|'plate'|'cnpj'], final_identificador, criado_em, fechado_em, minutos_ate_fechar)
assist_mensagens(mensagem_id, company_id, empresa, group_id, grupo, autor, tipo_autor ['consultor'|'equipe'|'robo'], tipo_mensagem ['text','image','video','audio','document',...], texto [CPF e telefone mascarados], criado_em)
assist_respostas(resposta_id, company_id, empresa, group_id, grupo, pedido_id, tipo ['resposta_ao_consultor','aviso_de_recebimento','aviso_terceirizada','card_equipe','aviso_cadastro','resposta_cadastro','alerta_tecnico'], situacao ['simulada' (modo sombra, não enviada),'enviada','falhou','descartada','na_fila'], com_anexo [true = boleto/PDF], texto, criado_em, enviado_em)
assist_revistorias(revistoria_id, company_id, empresa, pedido_id, tipo_midia, situacao, revisada, criado_em)
assist_codigos_do_dia(dia date, codigo, lido_em) [o código do dia é o mesmo para todas as empresas; só existe dos dias em que o bot leu o site: dia sem linha = não temos o código desse dia]"""

PREPARAR_19 = r"""// Monta o pedido à IA: pergunta -> plano JSON com o SELECT (ou resposta direta).
const c = $json;
const escopo = Array.isArray(c.escopo) ? c.escopo.map(Number) : String(c.escopo || '').replace(/[{}]/g, '').split(',').filter(Boolean).map(Number);
const nome = c.nome || 'Ari';
const pergunta = String(c.pergunta || '').replace(new RegExp('^\\W*@?' + nome + '\\b[\\s,:!.-]*', 'i'), '').trim();
const base = { ...c, escopo, pergunta_limpa: pergunta || c.pergunta };
if (!escopo.length) {
  return { json: { ...base, autorizado: false,
    texto: 'Oi! Eu sou ' + nome + ', o assistente de dados. Esse número ainda não está liberado para consultas; peça a liberação ao administrador.' } };
}
const empresas = (c.empresas || []).map(e => e.company_id + ' = ' + e.empresa).join('; ');
const hist = (c.historico || []).map(h => 'Pergunta: ' + h.pergunta + '\nSua resposta: ' + h.resposta).join('\n---\n');
const sys = 'Você é ' + nome + ', assistente de dados de um sistema de atendimento de cobrança (proteção veicular) que roda em grupos de WhatsApp. '
  + 'Você responde perguntas de gestores consultando o banco. Agora: ' + c.agora + ' (horário de Brasília). '
  + 'Empresas que esta pessoa pode ver: ' + empresas + '. A conversa é da empresa ' + c.empresa_atual + ' (company_id ' + c.company_id + '): '
  + 'se a pessoa não disser a empresa, use essa; se pedir "todas as empresas", NÃO filtre company_id (as views já trazem só as empresas que ela pode ver) e agrupe por empresa quando fizer sentido; se citar outra pelo nome, use o company_id dela; se a empresa citada não estiver na lista, diga que ela não tem acesso.\n\n'
  + `ESQUEMA\n${ESQUEMA_JS}\n\n`
  + 'REGRAS DO SQL: um único SELECT (pode usar WITH), sem ponto e vírgula, sem comentários, só as views acima. Prefira agregar (count, sum, avg, group by) a listar linhas; '
  + 'para listas use LIMIT 20. "Esse mês" = criado_em >= date_trunc(\'month\', now() AT TIME ZONE \'America/Sao_Paulo\'); "hoje" = criado_em >= date_trunc(\'day\', now() AT TIME ZONE \'America/Sao_Paulo\'). '
  + 'Sempre filtre company_id quando a pergunta for sobre uma empresa. Solicitações de um tema (ex.: cancelamento) = pedidos com tipo_pedido do tema OU motivo_equipe com o tema '
  + '(ex.: tipo_pedido = \'cancelamento\' OR motivo_equipe ILIKE \'%cancel%\'). Grupos em modo sombra não criam pedidos: se a pergunta for sobre volume de solicitações e '
  + 'fizer sentido, some também as mensagens de consultores (assist_mensagens, tipo_autor = \'consultor\') cujo texto cita o tema, e deixe claro na coluna o que foi contado. '
  + 'Dê nomes claros às colunas (em português).\n\n'
  + 'CÓDIGO DO DIA: use assist_codigos_do_dia (ex.: WHERE dia = DATE \'2026-12-05\'; hoje = (now() AT TIME ZONE \'America/Sao_Paulo\')::date). '
  + 'Para conferir se um associado mandou o código certo, traga o código do dia citado e compare na resposta.\n\n'
  + 'HINOVA (sistema de gestão, dados ao vivo): para perguntas sobre UM associado específico (situação, se está ativo ou inadimplente, '
  + 'boletos em aberto, vencimento, valor, dias de atraso) use tipo = hinova, com o identificador que a pessoa escreveu. '
  + 'Para o histórico de atendimentos do bot sobre esse associado use consulta (assist_pedidos guarda só o final do identificador: final_identificador). '
  + 'Sem placa, CPF ou CNPJ não dá para consultar a Hinova: use conversa e peça o identificador.\n\n'
  + 'RESPONDA SÓ JSON: {"tipo": "consulta" | "hinova" | "conversa", "sql": "SELECT ..." ou null, "resposta": texto ou null, '
  + '"identificador": placa/CPF/CNPJ ou null, "tipo_identificador": "placa" | "cpf" | "cnpj" | null, "objetivo": "situacao" | "boleto" | null, "company_id": número ou null}. '
  + 'tipo = conversa para cumprimento, agradecimento, pergunta sobre você ou algo que não precise do banco (resposta curta e simpática, em português). '
  + 'Se a pergunta for ambígua (ex.: não dá para saber o período ou o que contar), use conversa e faça UMA pergunta objetiva para esclarecer. '
  + 'Nunca invente números.';
const msgs = [{ role: 'system', content: sys }];
if (hist) msgs.push({ role: 'system', content: 'CONVERSA RECENTE COM ESTA PESSOA (use para entender perguntas curtas como "e no mês passado?"):\n' + hist });
if (c.quem) msgs.push({ role: 'system', content: 'Quem pergunta: "' + c.quem + '" (é o nome do contato no WhatsApp, NÃO é nome de empresa).' });
msgs.push({ role: 'user', content: base.pergunta_limpa });
const req = { model: $env.ASSISTANT_MODEL || 'gpt-6-luna', response_format: { type: 'json_object' }, max_completion_tokens: 2500, messages: msgs };
return { json: { ...base, autorizado: true, req } };"""

LER_PLANO_19 = r"""// Lê o plano da IA. Sem SQL válido vira resposta direta.
const c = $('Preparar pergunta').item.json;
let j = null;
try { j = JSON.parse($json.choices?.[0]?.message?.content || ''); } catch (e) { j = null; }
if (!j || typeof j !== 'object') return { json: { ...c, consultar: false, texto: 'Desculpe, não consegui entender agora. Pode perguntar de outro jeito?' } };
const sql = String(j.sql || '').trim().replace(/;\s*$/, '');
if (j.tipo === 'consulta' && /^(select|with)\b/i.test(sql)) return { json: { ...c, rota: 'sql', consultar: true, sql, tentativa: 1 } };
if (j.tipo === 'hinova') {
  const bruto = String(j.identificador || '');
  const dig = bruto.replace(/\D/g, '');
  const placa = bruto.toUpperCase().replace(/[^A-Z0-9]/g, '');
  let tipo = String(j.tipo_identificador || '').toLowerCase(), valor = null;
  if (/^[A-Z]{3}\d[A-Z0-9]\d{2}$/.test(placa)) { tipo = 'plate'; valor = placa; }
  else if (dig.length === 14) { tipo = 'cnpj'; valor = dig; }
  else if (dig.length >= 9 && dig.length <= 11) { tipo = 'cpf'; valor = dig.padStart(11, '0'); }
  const emp = Number(j.company_id) || Number(c.company_id);
  if (!valor) return { json: { ...c, rota: 'texto', texto: 'Para consultar na Hinova preciso da placa, do CPF ou do CNPJ do associado.' } };
  if (!c.escopo.includes(emp)) return { json: { ...c, rota: 'texto', texto: 'Você não tem acesso aos dados dessa empresa.' } };
  return { json: { ...c, rota: 'hinova', hinova: { intent: 'payment_slip',   // o caminho do boleto traz situação + boletos + atraso (só leitura)
    lookup_type: tipo, lookup_value: valor, company_id: emp },
    sql: 'consulta à Hinova (' + (j.objetivo === 'boleto' ? 'boletos' : 'situação') + ')' } };
}
return { json: { ...c, rota: 'texto', consultar: false, texto: String(j.resposta || 'Pode me dizer o que você quer saber?').slice(0, 1500) } };"""

CONFERIR_19 = r"""// Deu certo? Se não, prepara UMA correção do SQL com o erro do banco.
const c = $('Ler plano').item.json;
const r = $json.r || { ok: false, erro: 'sem resposta do banco' };
if (r.ok) return { json: { ...c, ok: true, r } };
const req = JSON.parse(JSON.stringify(c.req));
req.messages.push({ role: 'assistant', content: JSON.stringify({ tipo: 'consulta', sql: c.sql, resposta: null }) });
req.messages.push({ role: 'user', content: 'O banco recusou esse SQL: "' + r.erro + '". Corrija seguindo as regras e responda o mesmo JSON.' });
return { json: { ...c, ok: false, r, req } };"""

LER_CORRECAO_19 = r"""const c = $('Conferir resultado').item.json;
let j = null;
try { j = JSON.parse($json.choices?.[0]?.message?.content || ''); } catch (e) { j = null; }
const sql = String(j?.sql || '').trim().replace(/;\s*$/, '');
return { json: { ...c, sql: sql || c.sql, tentativa: 2 } };"""

REDIGIR_19 = r"""// Monta a redação: pergunta + resultado (ou erro) -> resposta curta de WhatsApp.
let c;
try { c = $('Ler correção').item.json; } catch (e) { c = null; }
if (!c || $json.ok === true) c = $json;
const r = $json.r || c.r || { ok: false, erro: 'sem resultado' };
const linhas = r.ok ? (r.rows || []) : [];
const dados = r.ok ? JSON.stringify(linhas.slice(0, 60)) + (linhas.length > 60 ? ' ... (' + linhas.length + ' linhas no total)' : '') : null;
const sys = 'Você é ' + (c.nome || 'Ari') + ', assistente de dados. Responda em português do Brasil, no estilo WhatsApp: curto, direto e cordial, '
  + 'com os números em destaque (*negrito* do WhatsApp) e o período/empresa considerados. Use só os dados fornecidos, sem inventar. '
  + 'Se o resultado vier vazio, diga que não encontrou registros nesse critério. Para listas, mostre no máximo 10 itens. '
  + 'Nunca escreva CPF, telefone ou SQL. Se houve erro, peça desculpas e sugira reformular a pergunta. Sem saudação longa. '
  + 'Fale das empresas sempre pelo nome, nunca pelo número (company_id). Empresas que esta pessoa vê: '
  + (c.empresas || []).map(e => e.company_id + ' = ' + e.empresa).join('; ') + '. Se ela pediu todas as empresas, o resultado já cobre todas as da lista.';
const user = 'Pergunta: ' + c.pergunta_limpa + '\nConsulta feita: ' + (c.sql || '-') + '\n'
  + (r.ok ? 'Resultado (' + (r.linhas ?? linhas.length) + ' linhas): ' + dados : 'Erro ao consultar: ' + r.erro);
const req = { model: $env.ASSISTANT_MODEL || 'gpt-6-luna', max_completion_tokens: 1500,
  messages: [{ role: 'system', content: sys }, { role: 'user', content: user }] };
return { json: { ...c, r, req } };"""

EXTRAIR_19 = r"""// Texto final: resposta direta (conversa/negado) ou o que a IA redigiu.
let c = $json;
let texto = c.texto;
if (!texto) {
  c = $('Preparar redação').item.json;
  texto = String($json.choices?.[0]?.message?.content || '').trim();
  if (!texto) texto = c.r?.ok ? 'Encontrei o resultado, mas não consegui redigir a resposta agora. Pode perguntar de novo?' : 'Desculpe, não consegui consultar isso agora. Pode reformular a pergunta?';
}
texto = texto.replace(/\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b/g, '[CPF]').slice(0, 3500);
return { json: { message_id: c.message_id, company_id: c.company_id, group_id: c.group_id, destino: c.destino, modo: c.modo,
  quote: c.tipo_chat === 'group' ? c.wa_message_id : '', texto } };"""

RESULTADO_HINOVA_19 = r"""// Resume o retorno do fluxo 06 (somente leitura na Hinova) para a redação. Sem link, Pix nem PDF.
const c = $('Ler plano').item.json;
const o = $json || {};
const SIG = { informar_situacao: 'situação consultada', enviar_boleto: 'tem boleto em aberto', informar_sem_boleto: 'sem boleto em aberto',
  encaminhar_terceirizada: 'atraso grande: caso da cobrança terceirizada', solicitar_revistoria: 'precisa de revistoria para reativar',
  pedir_dados: 'não encontrado na Hinova com esse identificador', pedir_confirmacao: 'nome não confere com o cadastro',
  aguardar_sga: 'Hinova indisponível agora', humano: 'precisa de análise da equipe' };
if (!o.status) return { json: { ...c, ok: false, r: { ok: false, erro: 'a Hinova não respondeu agora' } } };
const b = o.boleto || null;
const MOT = { novo_contrato: 'atraso acima do limite: precisa de NOVO CONTRATO (cobrança terceirizada)', sem_boleto: 'sem boleto disponível',
  divergencia_nome: 'nome informado não confere', sem_historico_boletos: 'inadimplente sem histórico de boletos' };
const linha = { resultado: (o.motivo && MOT[o.motivo]) || (o.detalhe && MOT[o.detalhe]) || SIG[o.acao] || o.acao, status: o.status, motivo: o.motivo || null, detalhe: o.detalhe || null,
  associado: o.associado || null, dias_atraso: o.dias_atraso ?? (b ? b.dias_atraso : null), outros_boletos_em_aberto: o.outros_abertos ?? null,
  boleto: b ? { vencimento: b.vencimento, valor: b.valor, tipo: b.tipo, dias_atraso: b.dias_atraso } : null,
  identificador: c.hinova.lookup_type === 'plate' ? 'placa ' + c.hinova.lookup_value : (c.hinova.lookup_type + ' final ' + String(c.hinova.lookup_value).slice(-2)) };
return { json: { ...c, ok: true, r: { ok: true, linhas: 1, rows: [linha] } } };"""

ENFILEIRAR_19 = """SELECT enqueue_outbox(
  p_company := $1::bigint, p_destination_jid := $2::text, p_type := 'assistant_reply', p_text := $3::text,
  p_key := 'assist:' || $4::text, p_mode := $5::text, p_group := $6::bigint, p_ticket := NULL, p_batch := NULL,
  p_quote := NULLIF($7::text, '')) AS outbox_id;"""


def _http_ia(nome, pos):
    return {"parameters": {"method": "POST", "url": "https://api.openai.com/v1/chat/completions",
                           "authentication": "genericCredentialType", "genericAuthType": "httpBearerAuth", "sendBody": True,
                           "specifyBody": "json", "jsonBody": "={{ JSON.stringify($json.req) }}", "options": {"timeout": 60000}},
            "id": _uid("19/" + nome), "name": nome, "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "position": pos,
            "credentials": CRED_OPENAI, "retryOnFail": True, "maxTries": 2, "waitBetweenTries": 3000, "onError": "continueRegularOutput"}


def _rota(nome, pos):
    regras = [{"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                              "conditions": [{"leftValue": "={{ $json.rota }}", "rightValue": k, "operator": {"type": "string", "operation": "equals"},
                                              "id": _uid("19/rota/" + k)}], "combinator": "and"}, "renameOutput": True, "outputKey": k}
              for k in ("sql", "hinova")]
    return {"parameters": {"rules": {"values": regras}, "options": {"fallbackOutput": "extra", "renameFallbackOutput": "texto"}},
            "id": _uid("19/" + nome), "name": nome, "type": "n8n-nodes-base.switch", "typeVersion": 3.2, "position": pos}


def _consulta_06(pos):
    entradas = {"intent": "={{ $json.hinova.intent }}", "lookup_type": "={{ $json.hinova.lookup_type }}",
                "lookup_value": "={{ $json.hinova.lookup_value }}", "company_id": "={{ $json.hinova.company_id }}",
                "informed_name": "", "requester": "=assistente", "origin_group": "=assistente", "goal": ""}
    n = _exec("Consultar Hinova (fluxo 06)", ID_06, NOME_06, entradas, pos, wait=True, mode="each")
    for f in n["parameters"]["workflowInputs"]["schema"]:
        f["type"] = "number" if f["id"] == "company_id" else "string"
    n["alwaysOutputData"] = True
    n["onError"] = "continueRegularOutput"
    return n


# ---------------------------------------------------------------- 19: pergunta por áudio (só no privado)
MIDIA_19 = """SELECT m.id AS message_id, m.wa_message_id, (m.type = 'audio' AND m.text IS NULL) AS transcrever, c.instance AS instancia,
       COALESCE((SELECT cc.value #>> '{}' FROM company_config cc WHERE cc.company_id = m.company_id AND cc.key = 'evolution_url'), 'http://evolution:8080') AS evo_url
FROM messages m JOIN companies c ON c.id = m.company_id WHERE m.id = $1::bigint;"""

PREPARAR_AUDIO_19 = """// Áudio da pergunta -> arquivo para a transcrição (mesmo caminho do fluxo 18).
const b = $json.body || {};
const b64 = b.base64 || b.data?.base64 || null;
const mime = String(b.mimetype || b.data?.mimetype || 'audio/ogg').split(';')[0];
if (!b64) return { json: { erro: 'download_' + ($json.statusCode || 'sem_resposta') } };
return { json: { mime }, binary: { audio: { data: b64, mimeType: mime, fileName: 'audio.' + (/mpeg|mp3/.test(mime) ? 'mp3' : 'ogg') } } };"""

GUARDAR_AUDIO_19 = """UPDATE messages SET text = COALESCE(NULLIF($2::text, ''), '(áudio que não consegui entender)'),
       media_analysis = jsonb_build_object('kind', 'audio', 'transcricao', NULLIF($2::text, ''), 'origem', 'assistente')
WHERE id = $1::bigint RETURNING id AS message_id;"""


def _nos_audio_19():
    baixar = {"parameters": {"method": "POST", "url": "={{ $json.evo_url }}/chat/getBase64FromMediaMessage/{{ $json.instancia }}",
                             "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth", "sendBody": True,
                             "specifyBody": "json",
                             "jsonBody": "={{ JSON.stringify({ message: { key: { id: $json.wa_message_id } }, convertToMp4: false }) }}",
                             "options": {"response": {"response": {"fullResponse": True, "neverError": True, "responseFormat": "json"}},
                                         "timeout": 60000}},
              "id": _uid("19/baixar-audio"), "name": "Baixar áudio da pergunta", "type": "n8n-nodes-base.httpRequest",
              "typeVersion": 4.2, "position": [-220, 320], "credentials": CRED_EVO, "onError": "continueRegularOutput"}
    transc = {"parameters": {"method": "POST", "url": "https://api.openai.com/v1/audio/transcriptions",
                             "authentication": "genericCredentialType", "genericAuthType": "httpBearerAuth", "sendBody": True,
                             "contentType": "multipart-form-data",
                             "bodyParameters": {"parameters": [
                                 {"parameterType": "formBinaryData", "name": "file", "inputDataFieldName": "audio"},
                                 {"name": "model", "value": "={{ $env.TRANSCRIBE_MODEL || 'gpt-4o-transcribe' }}"},
                                 {"name": "language", "value": "pt"}]},
                             "options": {"timeout": 60000}},
              "id": _uid("19/transcrever"), "name": "Transcrever pergunta", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
              "position": [220, 320], "credentials": CRED_OPENAI, "retryOnFail": True, "maxTries": 2, "waitBetweenTries": 3000,
              "onError": "continueRegularOutput"}
    return [
        _pg("Mídia da pergunta", MIDIA_19, "={{ [$json.message_id] }}", [-660, 0]),
        _se("É áudio?", "={{ $json.transcrever === true }}", [-440, 0]),
        baixar,
        _code("Preparar áudio", PREPARAR_AUDIO_19, [0, 320]),
        transc,
        _pg("Guardar transcrição", GUARDAR_AUDIO_19,
            "={{ [$('Mídia da pergunta').first().json.message_id, String($json.text || '').trim()] }}", [440, 320]),
    ]


def fluxo_19():
    gat = {"parameters": {"workflowInputs": {"values": [{"name": "message_id", "type": "number"}]}}, "id": _uid("19/entrada"),
           "name": "Entrada", "type": "n8n-nodes-base.executeWorkflowTrigger", "typeVersion": 1.1, "position": [-880, 0]}
    q = "={{ [$json.sql, '{' + $json.escopo.join(',') + '}'] }}"
    nos = [
        gat,
        *_nos_audio_19(),
        _pg("Contexto da pergunta", CONTEXTO_19, "={{ [$('Entrada').first().json.message_id] }}", [220, 0]),
        _code("Preparar pergunta", PREPARAR_19.replace("${ESQUEMA_JS}", ESQUEMA.replace("`", "'").replace("\\", "\\\\")), [440, 0]),
        _se("Autorizado?", "={{ $json.autorizado === true }}", [660, 0]),
        _http_ia("Planejar consulta (IA)", [880, -100]),
        _code("Ler plano", LER_PLANO_19, [1100, -100]),
        _rota("Qual caminho?", [1320, -100]),
        _consulta_06([1540, 200]),
        _code("Resultado da Hinova", RESULTADO_HINOVA_19, [1760, 200]),
        _pg("Consultar banco (somente leitura)", "SELECT assistant_query($1::text, $2::bigint[]) AS r;", q, [1540, -200]),
        _code("Conferir resultado", CONFERIR_19, [1760, -200]),
        _se("Deu certo?", "={{ $json.ok === true }}", [1980, -200]),
        _http_ia("Corrigir consulta (IA)", [2200, -100]),
        _code("Ler correção", LER_CORRECAO_19, [2420, -100]),
        _pg("Consultar de novo", "SELECT assistant_query($1::text, $2::bigint[]) AS r;", q, [2640, -100]),
        _code("Preparar redação", REDIGIR_19, [2860, -200]),
        _http_ia("Redigir resposta (IA)", [3080, -200]),
        _code("Extrair resposta", EXTRAIR_19, [3300, 0]),
        _pg("Enfileirar resposta", ENFILEIRAR_19,
            "={{ [$json.company_id, $json.destino, $json.texto, $json.message_id, $json.modo, $json.group_id, $json.quote] }}", [3520, 0]),
    ]
    d = {"id": ID_19, "name": NOME_19, "active": False, "pinData": {}, "nodes": nos, "connections": {},
         "settings": {"executionOrder": "v1", "timezone": "America/Sao_Paulo", "saveManualExecutions": False,
                      "saveDataErrorExecution": "all", "saveDataSuccessfulExecution": "all", "errorWorkflow": ID_00}}
    for a, b, s in [("Entrada", "Mídia da pergunta", 0), ("Mídia da pergunta", "É áudio?", 0),
                    ("É áudio?", "Baixar áudio da pergunta", 0), ("É áudio?", "Contexto da pergunta", 1),
                    ("Baixar áudio da pergunta", "Preparar áudio", 0), ("Preparar áudio", "Transcrever pergunta", 0),
                    ("Transcrever pergunta", "Guardar transcrição", 0), ("Guardar transcrição", "Contexto da pergunta", 0),
                    ("Contexto da pergunta", "Preparar pergunta", 0),
                    ("Preparar pergunta", "Autorizado?", 0), ("Autorizado?", "Planejar consulta (IA)", 0), ("Autorizado?", "Extrair resposta", 1),
                    ("Planejar consulta (IA)", "Ler plano", 0), ("Ler plano", "Qual caminho?", 0),
                    ("Qual caminho?", "Consultar banco (somente leitura)", 0), ("Qual caminho?", "Consultar Hinova (fluxo 06)", 1),
                    ("Qual caminho?", "Extrair resposta", 2),
                    ("Consultar Hinova (fluxo 06)", "Resultado da Hinova", 0), ("Resultado da Hinova", "Preparar redação", 0),
                    ("Consultar banco (somente leitura)", "Conferir resultado", 0), ("Conferir resultado", "Deu certo?", 0),
                    ("Deu certo?", "Preparar redação", 0), ("Deu certo?", "Corrigir consulta (IA)", 1),
                    ("Corrigir consulta (IA)", "Ler correção", 0), ("Ler correção", "Consultar de novo", 0),
                    ("Consultar de novo", "Preparar redação", 0), ("Preparar redação", "Redigir resposta (IA)", 0),
                    ("Redigir resposta (IA)", "Extrair resposta", 0), ("Extrair resposta", "Enfileirar resposta", 0)]:
        _ligar(d, a, b, s)
    return d


if __name__ == "__main__":
    pasta = sys.argv[1]
    cam = os.path.join(pasta, "01-entrada.json")
    d = json.load(open(cam, encoding="utf-8"))
    antes = json.dumps(d, ensure_ascii=False, sort_keys=True)
    ajustar_01(d)
    ajustar_01_instancia(d)
    if json.dumps(d, ensure_ascii=False, sort_keys=True) != antes:
        with open(cam, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=2)
        print("ajustado 01-entrada.json")
    d19 = fluxo_19()
    with open(os.path.join(pasta, "19-assistente-de-dados.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(d19, fh, ensure_ascii=False, indent=2)
    print("ok 19-assistente-de-dados", len(d19["nodes"]), "nos")
