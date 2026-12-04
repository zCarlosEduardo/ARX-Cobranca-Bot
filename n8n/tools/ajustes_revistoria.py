"""Regra de inadimplencia (usado por padronizar.py).

- Inadimplente COM boleto em aberto: revistoria primeiro. So depois de aprovada o bot segue:
  acima do limite da terceirizada (outsourcing_after_days) avisa a terceirizada; ate o limite, envia o boleto.
- Inadimplente SEM nenhum boleto em aberto: nao precisa de revistoria; o SGA passa para ativo sozinho no dia seguinte.
- A aprovacao e lida em inspections.status = 'approved' (painel ou banco). O poller do 11 (a cada 1 min) retoma o ticket.
Os trechos JavaScript ficam em strings raw.
"""


def _sub(js, a, b):
    assert a in js, a[:90]
    return js.replace(a, b, 1)


def ajustar_06_regras(d):
    nd = {n["name"]: n for n in d["nodes"]}

    p = nd["Validar entrada"]["parameters"]
    p["jsCode"] = _sub(p["jsCode"],
        "goal: (e.goal === 'activate' || e.goal === 'ativar') ? 'ativar' : '',",
        "goal: (e.goal === 'activate' || e.goal === 'ativar') ? 'ativar' : (e.goal === 'after_inspection' ? 'pos_revistoria' : ''),")

    q = nd["Quer boleto?"]["parameters"]["conditions"]["conditions"][0]
    q["leftValue"] = _sub(q["leftValue"], "($json.goal === 'ativar' && $json.inadimplente === true)",
                          "(($json.goal === 'ativar' || $json.goal === 'pos_revistoria') && $json.inadimplente === true)")

    p = nd["Buscar token"]["parameters"]
    p["query"] = _sub(p["query"], " AS lookback_days FROM company_sga",
        " AS lookback_days, "
        "COALESCE((SELECT (cc.value #>> '{}')::boolean FROM company_config cc WHERE cc.company_id = $2::bigint AND cc.key = 'auto_activate_no_open_boleto'), false) AS auto_activate, "
        "COALESCE((SELECT (cc.value #>> '{}')::boolean FROM company_config cc WHERE cc.company_id = $2::bigint AND cc.key = 'outsourcing_after_inspection'), false) AS terc_after_inspection "
        "FROM company_sga")

    p = nd["Escolher boleto"]["parameters"]
    js = p["jsCode"]
    js = _sub(js, "const dia = 86400000, hoje = Date.now();",
        "let AUTO_ATIVA = false, TERC_DEPOIS = false;\n"
        "try { const t = $('Buscar token').first().json; AUTO_ATIVA = t.auto_activate === true; TERC_DEPOIS = t.terc_after_inspection === true; } catch (e) {}\n"
        "const dia = 86400000, hoje = Date.now();")
    js = _sub(js, "if (base.inadimplente === true) {\n  // atraso = debito",
        r"""// inadimplente sem NENHUM boleto em aberto: sem revistoria; o SGA passa para ativo sozinho no dia seguinte
if (AUTO_ATIVA && base.inadimplente === true && abertos.length === 0 && falhou === 0)
  return [{ json: { ...base, status: 'sem_boleto', motivo: 'inadimplente_sem_boleto_aberto', diag } }];

if (base.inadimplente === true) {
  // atraso = debito""")
    js = _sub(js, "  return [{ json: { ...base, status: 'revistoria', terceirizada: terc,",
        r"""  // depois da revistoria aprovada: acima do limite vai para a terceirizada; ate o limite segue para o envio do boleto (codigo abaixo)
  if (base.goal === 'pos_revistoria' && terc)
    return [{ json: { ...base, status: 'encaminhar_terceirizada', terceirizada: true, motivo: 'inadimplente_acima_limite',
      dias_atraso: atraso, debito_vencimento: ref ? ref.data_vencimento : null, diag } }];
  if (base.goal !== 'pos_revistoria')
  return [{ json: { ...base, status: 'revistoria', terceirizada: terc, terc_depois: TERC_DEPOIS,""")
    # o SGA responde 406 "Nao foram encontrados boletos..." quando a janela esta vazia: isso e ausencia de boleto, nao falha
    js = _sub(js, "  if (r.statusCode >= 400 && r.statusCode !== 404) {",
        "  if (r.statusCode === 406 && /n[ãa]o foram encontrados boletos/i.test(typeof r.body === 'string' ? r.body : JSON.stringify(r.body || ''))) continue;\n"
        "  if (r.statusCode >= 400 && r.statusCode !== 404) {")
    p["jsCode"] = js

    p = nd["Montar saída"]["parameters"]
    js = p["jsCode"]
    js = _sub(js, "nome_diverge: 'pedir_confirmacao',", "nome_diverge: 'pedir_confirmacao', encaminhar_terceirizada: 'encaminhar_terceirizada',")
    js = _sub(js, "const mostra = ['ok_boleto','ok_situacao','sem_boleto','revistoria'].includes(status)",
                  "const mostra = ['ok_boleto','ok_situacao','sem_boleto','revistoria','encaminhar_terceirizada'].includes(status)")
    js = _sub(js, "aviso_grupo: terc ? {", "aviso_grupo: (status === 'encaminhar_terceirizada' || (terc && c.terc_depois !== true)) ? {")
    p["jsCode"] = js


def ajustar_06_download(d):
    """Confere o PDF pelos bytes (%PDF), nao so pelo mimetype, e grava o motivo da falha no diagnostico."""
    nd = {n["name"]: n for n in d["nodes"]}
    nd["Conferir Arquivo"]["parameters"]["jsCode"] = r"""const c = $('Escolher boleto').item.json;
const r = $input.item.json || {};
const bin0 = $input.item.binary && $input.item.binary.data;
let buf = null;
if (bin0) { try { buf = await this.helpers.getBinaryDataBuffer(0, 'data'); } catch (e) { buf = null; } }
const ehPdf = b => !!b && b.length > 5 && b.slice(0, 5).toString('latin1') === '%PDF-';
let pdf = ehPdf(buf), saltos = 0, url = String(c.boleto && c.boleto.link || '');
const trechos = [];
// o link curto do SGA pode devolver uma pagina HTML que aponta para o PDF: segue ate 3 redirecionamentos
while (!pdf && buf && saltos < 3) {
  const html = buf.slice(0, 4000).toString('utf8');
  trechos.push(html.slice(0, 160).replace(/\d{6,}/g, '#'));
  const m = html.match(/https?:\/\/[^\s"'<>\\]+/i);
  if (!m) break;
  const prox = m[0].replace(/&amp;/g, '&');
  if (prox === url) break;
  try {
    const resp = await this.helpers.httpRequest({ url: prox, method: 'GET', encoding: 'arraybuffer', returnFullResponse: true, ignoreHttpStatusCode: true, timeout: 20000 });
    buf = Buffer.from(resp.body); url = prox; saltos++; pdf = ehPdf(buf);
  } catch (e) { trechos.push('erro_salto'); break; }
}
const dl = { status_http: r.statusCode ?? null, mime: bin0 ? String(bin0.mimeType || '') : null, tamanho: buf ? buf.length : 0, saltos,
  host: String(c.boleto && c.boleto.link || '').replace(/^https?:\/\//, '').split('/')[0].slice(0, 60), trechos: trechos.slice(0, 2) };
if (!pdf && trechos.some(t => /prazo para emiss/i.test(t) && /expirou/i.test(t)))
  return { json: { ...c, status: 'humano', motivo: 'consulta_humano', detalhe: 'boleto_expirado', diag: { ...(c.diag || {}), download: dl } } };
if (!pdf) return { json: { ...c, status: 'erro', motivo: 'falha_download', diag: { ...(c.diag || {}), download: dl } } };
const binary = await this.helpers.prepareBinaryData(buf, 'boleto_' + c.boleto.vencimento + '.pdf', 'application/pdf');
return { json: c, binary: { data: binary } };
"""
    nd["Dados do Erro"]["parameters"]["jsCode"] = (
        "return { json: { ...$('Escolher boleto').item.json, status: 'erro', motivo: 'falha_download',"
        " diag: { ...($('Escolher boleto').item.json.diag || {}), download: { sem_resposta: true } } } };\n")


def ajustar_11_regras(d):
    nd = {n["name"]: n for n in d["nodes"]}

    # 1) o aviso a terceirizada so sai depois da revistoria aprovada (pacote.aviso_grupo so existe nesse caso)
    c = nd["Precisa terceirizada?"]["parameters"]["conditions"]["conditions"][0]
    c["leftValue"] = _sub(c["leftValue"], "$json.pacote?.terceirizada === true", "!!$json.pacote?.aviso_grupo")

    # 2) o card da terceirizada diz que a revistoria foi aprovada
    p = nd["Montar aviso à terceirizada"]["parameters"]
    p["jsCode"] = _sub(p["jsCode"], "  'Situação: ' + (g.situacao || 'INADIMPLENTE'),\n  '', 'Poderiam",
                       "  'Situação: ' + (g.situacao || 'INADIMPLENTE'),\n  'A revistoria do veículo foi aprovada.',\n  '', 'Poderiam")

    # 3) redacao
    p = nd["Preparar redação"]["parameters"]
    js = p["jsCode"]
    js = _sub(js, "Se dados.terceirizada for verdadeiro, diga que o boleto será solicitado à terceirizada, que dará o retorno.",
              "Diga que, depois que a revistoria for aprovada, o pedido segue: "
              "se dados.terceirizada for verdadeiro, o boleto é solicitado à terceirizada, que dará o retorno; senão, o boleto é enviado por aqui.")
    js = _sub(js, "encaminhado: 'Informe que o associado está inadimplente e que o pedido foi encaminhado à terceirizada, que dará retorno. Não diga valores nem datas.',",
              "encaminhado: 'Informe que a revistoria foi aprovada e que, como o débito é mais antigo, o pedido foi encaminhado à terceirizada, que dará retorno. Não diga valores nem datas.',\n"
              "  ativacao_automatica: 'Informe que o associado consta como inadimplente mas não tem nenhum boleto em aberto, então não precisa de revistoria nem de boleto: a situação passa automaticamente para ativo no dia seguinte. Cite o nome só se associado.nome vier preenchido.',")
    js = _sub(js, "terceirizada: p.terceirizada === true,", "terceirizada: p.terceirizada === true, detalhe: p.detalhe || null,")
    js = _sub(js, "sem prometer prazo. Se dados.motivo for", "sem prometer prazo. Se dados.detalhe for boleto_expirado, diga que o prazo de emissão do boleto em aberto já venceu e por isso a equipe vai gerar um novo. Se dados.motivo for")
    js = _sub(js, "  if (variante === 'resposta' && c.pacote && c.pacote.objetivo === 'ativar') variante = 'ja_ativo';",
              "  if (variante === 'resposta' && c.pacote && c.pacote.objetivo === 'ativar') variante = 'ja_ativo';\n"
              "  if (variante === 'resposta_sem_boleto' && c.pacote && c.pacote.motivo === 'inadimplente_sem_boleto_aberto') variante = 'ativacao_automatica';")
    p["jsCode"] = js

    # 4) retomada automatica: revistoria aprovada volta para a consulta, a cada 1 minuto
    nd["A cada 5 min"]["parameters"]["rule"]["interval"] = [{"field": "minutes", "minutesInterval": 1}]
    nd["A cada 5 min"]["name"] = "A cada 1 min"
    for k, v in list(d["connections"].items()):
        pass
    if "A cada 5 min" in d["connections"]:
        d["connections"]["A cada 1 min"] = d["connections"].pop("A cada 5 min")
    q = nd["Pegar presos"]["parameters"]["query"]
    d["nodes"][[n["name"] for n in d["nodes"]].index("Pegar presos")]["parameters"]["query"] = """WITH pega AS (
  SELECT t.id FROM tickets t
  WHERE (t.state = 'awaiting_sga' AND t.next_attempt_at <= now())
     OR (t.state = 'querying' AND t.updated_at < now() - interval '10 minutes')
     OR (t.state = 'awaiting_inspection' AND EXISTS (SELECT 1 FROM inspections i
           WHERE i.company_id = t.company_id AND i.ticket_id = t.id AND i.status = 'approved'))
  ORDER BY t.id LIMIT 10 FOR UPDATE OF t SKIP LOCKED)
UPDATE tickets t SET updated_at = now(),
  state = CASE WHEN t.state = 'awaiting_inspection' THEN 'awaiting_sga' ELSE t.state END,
  attempts = CASE WHEN t.state = 'awaiting_inspection' THEN 0 ELSE t.attempts END,
  first_attempt_at = CASE WHEN t.state = 'awaiting_inspection' THEN now() ELSE t.first_attempt_at END,
  next_attempt_at = CASE WHEN t.state = 'awaiting_inspection' THEN now() ELSE t.next_attempt_at END,
  sga_lookup = CASE WHEN t.state = 'awaiting_inspection'
                    THEN COALESCE(t.sga_lookup, '{}'::jsonb) || jsonb_build_object('goal', 'after_inspection') ELSE t.sga_lookup END
FROM pega WHERE t.id = pega.id RETURNING t.id AS ticket_id;"""
