"""Repasse automático equipe -> consultor e termo de filiação para o Cadastro.

04: depois de ligar as respostas da equipe ao ticket, pega as respostas dadas em OUTRO grupo (Atendimento, Cadastro,
    terceirizada...) citando o card ou o pedido e entrega no grupo de origem, citando a mensagem do consultor:
    texto, PDF ou imagem (baixados da Evolution). O pedido é fechado (finished). Não repassa: confirmações curtas
    ("ok", "vou ver", "verificando"...), mensagens que começam com #interno, vídeo, áudio, figurinha.
05: sendMedia usa o tipo da mídia (image ou document), não sempre document.
03: tema termo_filiacao: o card vai para o grupo de Cadastro (papel registration), pedindo o documento citando o card;
    quando o Cadastro responde com o PDF, o repasse acima entrega ao consultor.
Uso: python n8n/tools/ajustes_repasse.py n8n/workflows
"""
import json, os, sys

sys.path.insert(0, os.path.dirname(__file__))
from ajustes_cobertura import _uid, _nos, _sub, _ligar, _code, _pg, _se, CRED_EVO  # noqa: E402

ACK = r"^\W*(ok|okay|okk+|certo|blz|beleza|vou ver|vou verificar|verificando|vou checar|um momento|s[oó] um momento|j[aá] vejo|j[aá] verifico|deixa comigo|pode deixar|anotado|recebido|ciente|obrigad[oa]|valeu|show|perfeito|\U0001f44d)\W*$"

A_REPASSAR = r"""SELECT e.id AS event_id, e.company_id, e.ticket_id, m.id AS message_id, m.wa_message_id, m.type,
       COALESCE(m.text, m.caption, '') AS texto,
       CASE WHEN 'outsourced' = ANY (rg.roles) THEN 'cobrança terceirizada' WHEN 'registration' = ANY (rg.roles) THEN 'Cadastro'
            WHEN 'events' = ANY (rg.roles) THEN 'Eventos' ELSE 'Atendimento' END AS setor,
       og.id AS origem_group_id, og.group_jid AS origem_jid, og.mode AS origem_mode,
       op.wa_message_id AS quote_wa_id, c.instance AS instancia,
       COALESCE((SELECT cc.value #>> '{}' FROM company_config cc WHERE cc.company_id = e.company_id AND cc.key = 'evolution_url'), 'http://evolution:8080') AS evo_url
FROM ticket_events e
JOIN messages m ON m.company_id = e.company_id AND m.id = e.message_id
JOIN wa_groups rg ON rg.company_id = m.company_id AND rg.id = m.group_id
JOIN tickets t ON t.company_id = e.company_id AND t.id = e.ticket_id
JOIN wa_groups og ON og.company_id = t.company_id AND og.id = t.group_id AND og.active AND og.kind = 'group'
JOIN companies c ON c.id = e.company_id AND c.active
LEFT JOIN LATERAL (
  SELECT mm.wa_message_id FROM ticket_messages tm JOIN messages mm ON mm.company_id = tm.company_id AND mm.id = tm.message_id
  WHERE tm.company_id = t.company_id AND tm.ticket_id = t.id AND mm.group_id = t.group_id AND mm.participant_id = t.participant_id
  ORDER BY mm.message_timestamp, mm.id LIMIT 1) op ON true
WHERE e.type = 'attendant_reply' AND e.created_at > now() - interval '1 day'
  AND m.group_id <> t.group_id
  AND (m.type IN ('document', 'image')
       OR (m.type = 'text' AND length(btrim(COALESCE(m.text, ''))) >= 3 AND btrim(COALESCE(m.text, '')) !~* '""" + ACK + r"""'))
  AND COALESCE(m.text, m.caption, '') !~* '^\s*#?interno'
  AND NOT EXISTS (SELECT 1 FROM outbox o WHERE o.company_id = e.company_id AND o.key = 'relay:' || m.id)
ORDER BY e.id LIMIT 20;"""

MONTAR = """// Repasse para o grupo de origem: texto da equipe e, se houver, o arquivo (PDF/imagem) baixado da Evolution.
const r = $('Respostas a repassar').item.json;
const b = $json.body || null;
let media = null, nota = '';
if (r.type !== 'text') {
  const b64 = b && (b.base64 || b.data?.base64);
  if (b64) {
    const mime = (b.mimetype || b.data?.mimetype || (r.type === 'image' ? 'image/jpeg' : 'application/pdf')).split(';')[0];
    media = { url: b64, mimetype: mime, mediatype: r.type === 'image' ? 'image' : 'document',
              filename: b.fileName || b.data?.fileName || (r.type === 'image' ? 'imagem.jpg' : 'documento.pdf') };
  } else {
    nota = '\\n(A equipe enviou um arquivo, mas não consegui repassar. Peça a ela aqui no grupo.)';
  }
}
const texto = 'Retorno do setor de ' + r.setor + ':' + (r.texto ? '\\n' + r.texto : '') + nota;
return { json: { ...r, texto, media } };"""

ENFILEIRAR = """WITH p AS (SELECT $1::jsonb AS d),
o AS (SELECT enqueue_outbox((d->>'company_id')::bigint, d->>'origem_jid', 'reply', d->>'texto', 'relay:' || (d->>'message_id'),
                            d->>'origem_mode', (d->>'origem_group_id')::bigint, (d->>'ticket_id')::bigint, NULL,
                            NULLIF(d->>'quote_wa_id', ''), now(), CASE WHEN jsonb_typeof(d->'media') = 'object' THEN d->'media' END) AS id FROM p),
t AS (UPDATE tickets t SET state = 'finished', closed_at = now(), updated_at = now()
      FROM p WHERE t.company_id = (p.d->>'company_id')::bigint AND t.id = (p.d->>'ticket_id')::bigint
        AND t.state IN ('new', 'awaiting_data', 'awaiting_human', 'replied')
      RETURNING t.id, t.company_id),
ev AS (INSERT INTO ticket_events (company_id, ticket_id, type, author, message_id, link_type, state_to, detail)
       SELECT (p.d->>'company_id')::bigint, (p.d->>'ticket_id')::bigint, 'forwarded', 'bot', (p.d->>'message_id')::bigint, 'rule',
              CASE WHEN EXISTS (SELECT 1 FROM t) THEN 'finished' END,
              jsonb_build_object('relay_outbox_id', (SELECT id FROM o), 'setor', p.d->>'setor', 'arquivo', jsonb_typeof(p.d->'media') = 'object')
       FROM p RETURNING id)
SELECT (SELECT id FROM o) AS outbox_id, (SELECT count(*) FROM t)::int AS fechados, (SELECT id FROM ev) AS event_id;"""


def ajustar_04(d):
    nos = _nos(d)
    if "Respostas a repassar" in nos:
        return
    x, y = nos["Ligar respostas da equipe ao ticket"]["position"]
    sel = _pg("Respostas a repassar", A_REPASSAR, None, [x + 240, y])
    sel["executeOnce"] = True
    midia = _se("Tem arquivo?", "={{ $json.type !== 'text' }}", [x + 480, y])
    baixar = {"parameters": {"method": "POST", "url": "={{ $json.evo_url }}/chat/getBase64FromMediaMessage/{{ $json.instancia }}",
                             "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth", "sendBody": True,
                             "specifyBody": "json",
                             "jsonBody": "={{ JSON.stringify({ message: { key: { id: $json.wa_message_id } }, convertToMp4: false }) }}",
                             "options": {"response": {"response": {"fullResponse": True, "neverError": True, "responseFormat": "json"}},
                                         "timeout": 60000}},
              "id": _uid("04/baixar"), "name": "Baixar arquivo da equipe", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
              "position": [x + 720, y - 100], "credentials": CRED_EVO, "onError": "continueRegularOutput"}
    montar = _code("Montar repasse", MONTAR, [x + 960, y])
    enf = _pg("Enfileirar repasse ao consultor", ENFILEIRAR, "={{ [JSON.stringify($json)] }}", [x + 1200, y])
    d["nodes"] += [sel, midia, baixar, montar, enf]
    _ligar(d, "Ligar respostas da equipe ao ticket", "Respostas a repassar")
    _ligar(d, "Respostas a repassar", "Tem arquivo?")
    _ligar(d, "Tem arquivo?", "Baixar arquivo da equipe", 0)
    _ligar(d, "Tem arquivo?", "Montar repasse", 1)
    _ligar(d, "Baixar arquivo da equipe", "Montar repasse")
    _ligar(d, "Montar repasse", "Enfileirar repasse ao consultor")


def ajustar_05(d):
    n = _nos(d)["Montar requisição Evolution"]
    js = n["parameters"]["jsCode"]
    if "media.mediatype" in js:
        return
    js = _sub(js, "body = { number: o.destination_jid, mediatype: 'document', mimetype: media.mimetype || 'application/pdf',\n"
                  "           caption: o.text || '', media: media.url, fileName: media.filename || 'documento.pdf' };",
              "const mt = media.mediatype || 'document';\n"
              "  body = { number: o.destination_jid, mediatype: mt, mimetype: media.mimetype || (mt === 'image' ? 'image/jpeg' : 'application/pdf'),\n"
              "           caption: o.text || '', media: media.url, ...(mt === 'document' ? { fileName: media.filename || 'documento.pdf' } : {}) };", "05")
    n["parameters"]["jsCode"] = js


def ajustar_03(d):
    nos = _nos(d)
    pp = nos["Preparar prompt"]["parameters"]
    if "termo_filiacao" in pp["jsCode"]:
        return
    pp["jsCode"] = _sub(pp["jsCode"], "cadastro_geral (dúvida de cadastro sem dado completo), ",
                        "cadastro_geral (dúvida de cadastro sem dado completo), termo_filiacao (pedido do termo de filiação/adesão "
                        "ou do contrato assinado do associado), ", "03/prompt")
    vp = nos["Validar decisões"]["parameters"]
    vp["jsCode"] = _sub(vp["jsCode"], "  cadastro_geral: { reason: 'consulta_humano',",
                        "  termo_filiacao: { reason: 'consulta_humano', texto: 'Pedido do termo de filiação encaminhado ao Cadastro. "
                        "Assim que enviarem, eu te repasso aqui.' },\n  cadastro_geral: { reason: 'consulta_humano',", "03/temas")
    cp = nos["Card para a equipe (resumo)"]["parameters"]
    q = cp["query"]
    q = _sub(q, "AND ('attendance' = ANY(wg.roles) OR ('events' = ANY(wg.roles) AND p.d->>'reason' = 'tema_evento'))\n"
                "      ORDER BY ('events' = ANY(wg.roles) AND p.d->>'reason' = 'tema_evento') DESC, wg.id LIMIT 1),",
             "AND ('attendance' = ANY(wg.roles) OR ('events' = ANY(wg.roles) AND p.d->>'reason' = 'tema_evento')\n"
             "             OR ('registration' = ANY(wg.roles) AND p.d->>'reason' = 'tema_termo_filiacao'))\n"
             "      ORDER BY ('events' = ANY(wg.roles) AND p.d->>'reason' = 'tema_evento') DESC,\n"
             "               ('registration' = ANY(wg.roles) AND p.d->>'reason' = 'tema_termo_filiacao') DESC, wg.id LIMIT 1),", "03/card")
    q = _sub(q, "p_text := CASE WHEN p.d->>'reason' = 'tema_evento' THEN 'URGENTE: evento / guincho. Por favor, assumam agora.' ",
             "p_text := CASE WHEN p.d->>'reason' = 'tema_evento' THEN 'URGENTE: evento / guincho. Por favor, assumam agora.' "
             "WHEN p.d->>'reason' = 'tema_termo_filiacao' THEN 'Pedido de termo de filiação. Respondam ESTA mensagem com o PDF que eu entrego ao consultor.' ", "03/card")
    cp["query"] = q


if __name__ == "__main__":
    pasta = sys.argv[1]
    for pre, fn in (("03", ajustar_03), ("04", ajustar_04), ("05", ajustar_05)):
        f = [x for x in os.listdir(pasta) if x.startswith(pre + "-") and x.endswith(".json")][0]
        caminho = os.path.join(pasta, f)
        d = json.load(open(caminho, encoding="utf-8"))
        antes = json.dumps(d, sort_keys=True)
        fn(d)
        if json.dumps(d, sort_keys=True) != antes:
            with open(caminho, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(d, fh, ensure_ascii=False, indent=2)
            print("ajustado", f)
