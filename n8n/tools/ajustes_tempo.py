"""Ajustes de tempo e de encerramento de tickets (usado por padronizar.py).

- 03: a idade da ultima consulta decide se o bot usa o associado anterior, pergunta se e o mesmo ou pergunta qual.
- 07: encerra tickets respondidos e expira revistorias paradas.
Os trechos JavaScript ficam em strings raw: \\n aqui e \n no JavaScript.
"""
import json


def ajustar_03_tempo(d):
    nd = {n["name"]: n for n in d["nodes"]}

    # limites vindos da configuracao da empresa (padrao: 10 min = mesmo, 60 min = perguntar)
    q = nd["Montar contexto"]["parameters"]["query"]
    a = "SELECT get_context($2::bigint) AS ctx,"
    assert a in q
    q = q.replace(a, r"""SELECT get_context($2::bigint) AS ctx,
       jsonb_build_object(
         'mesmo', COALESCE((SELECT (cc.value #>> '{}')::int FROM company_config cc WHERE cc.company_id = $1::bigint AND cc.key = 'lookup_same_min'), 10),
         'perguntar', COALESCE((SELECT (cc.value #>> '{}')::int FROM company_config cc WHERE cc.company_id = $1::bigint AND cc.key = 'lookup_ask_min'), 60)) AS limites,""", 1)
    nd["Montar contexto"]["parameters"]["query"] = q

    js = nd["Preparar prompt"]["parameters"]["jsCode"]

    def sub(a, b):
        nonlocal js
        assert a in js, a[:80]
        js = js.replace(a, b, 1)

    sub(r"const lkTxt = lks.map((x, i) => { const k = 'L' + (i + 1); lookups[k] = { type: x.type, value: x.value, ticket_id: x.id, name: x.informed_name || null };",
        r"""const lim = (ctx.limites && typeof ctx.limites === 'object') ? ctx.limites : { mesmo: 10, perguntar: 60 };
const faixaDe = m => m <= Number(lim.mesmo) ? 'recente' : (m <= Number(lim.perguntar) ? 'confirmar' : 'antiga');
const lkTxt = lks.map((x, i) => { const k = 'L' + (i + 1); const faixa = faixaDe(Number(x.min_ago)); lookups[k] = { type: x.type, value: x.value, ticket_id: x.id, name: x.informed_name || null, min_ago: Number(x.min_ago), faixa };""")
    sub(r"""' | há ' + x.min_ago + ' min'; }).join('\n')""",
        r"""' | há ' + x.min_ago + ' min | faixa: ' + faixa; }).join('\n')""")
    sub("- Se não cita nome e a lista tem UM só associado, use esse L.",
        "- Se não cita nome e a lista tem UM só associado, olhe a coluna faixa. recente (poucos minutos): use esse L sem perguntar. "
        "confirmar (já faz um tempo): NÃO consulte; use pedir_dados com faltando = \"confirmar_associado\" e pergunte, de forma natural, se é o mesmo "
        "associado de antes (cite o primeiro nome do L, se houver) ou de outro. antiga (faz muito tempo): não presuma nada; use pedir_dados com "
        "faltando = \"associado\" e peça a placa ou o CPF, sem citar o associado anterior. Se a pessoa já respondeu a esse pedido de confirmação "
        "(existe pedido aguardando com faltava = confirmar_associado) e disse que é o mesmo, use consultar com o ticket_id dele e o ref_consulta do L; "
        "se disse que é outro, peça a placa ou o CPF. Se a mensagem cita o nome do associado ou traz placa/CPF, ignore a faixa.")
    sub("- Se não cita nome e a lista tem DOIS OU MAIS associados diferentes, NÃO escolha:",
        "- Se não cita nome e a lista tem DOIS OU MAIS associados diferentes (em qualquer faixa), NÃO escolha:")
    nd["Preparar prompt"]["parameters"]["jsCode"] = js

    # protecao em codigo: a IA nao pode usar uma consulta antiga sem confirmar
    js = nd["Validar decisões"]["parameters"]["jsCode"]
    sub("        else if (ids.length === 0 && ref) consulta = { type: ref.type, value: ref.value, informed_name: null, from_ref: true, ...goal };",
        r"""        else if (ids.length === 0 && ref && ref.faixa && ref.faixa !== 'recente'
                 && !(t && t.faltando === 'confirmar_associado')
                 && !(String(ref.name || '').trim().split(/\s+/)[0].length >= 3 && nrm(textos.join(' ')).includes(nrm(String(ref.name).trim().split(/\s+/)[0]).trim()))) {
          // consulta antiga demais para presumir o associado: pergunta em vez de usar o dado antigo
          const pn = String(ref.name || '').trim().split(/\s+/)[0];
          acao = 'pedir_dados'; motivo = 'associado_incerto'; faltando = ref.faixa === 'confirmar' ? 'confirmar_associado' : 'associado';
          if (!p.resposta || /^\s*$/.test(String(p.resposta))) {
            respostaFixa = ref.faixa === 'confirmar'
              ? ('Esse pedido é ' + (pn ? 'do ' + pn + ' que consultei há pouco' : 'do associado que consultei há pouco') + ' ou de outro associado?')
              : 'Qual é o associado? Me passe a placa ou o CPF.';
          }
        }
        else if (ids.length === 0 && ref) consulta = { type: ref.type, value: ref.value, informed_name: null, from_ref: true, ...goal };""")
    nd["Validar decisões"]["parameters"]["jsCode"] = js


def ajustar_07_fechar(d):
    nd = {n["name"]: n for n in d["nodes"]}
    base = nd["Expirar tickets sem resposta"]
    novo = json.loads(json.dumps(base))
    novo["name"] = "Encerrar tickets respondidos e revistorias paradas"
    novo["id"] = "5c1ce1a0-0000-4000-8000-0000000c1052"
    novo["position"] = [base["position"][0] + 260, base["position"][1] + 160]
    novo["parameters"]["query"] = """WITH r AS (
  UPDATE tickets t SET state = 'finished', closed_at = COALESCE(t.closed_at, now())
  WHERE t.state = 'replied'
    AND t.updated_at < now() - make_interval(mins => COALESCE((SELECT (cc.value #>> '{}')::int FROM company_config cc WHERE cc.company_id = t.company_id AND cc.key = 'ticket_close_min'), 30))
  RETURNING t.id),
i AS (
  UPDATE tickets t SET state = 'expired', result = 'inspection_timeout', closed_at = COALESCE(t.closed_at, now())
  WHERE t.state = 'awaiting_inspection'
    AND t.updated_at < now() - make_interval(hours => COALESCE((SELECT (cc.value #>> '{}')::int FROM company_config cc WHERE cc.company_id = t.company_id AND cc.key = 'inspection_expire_hours'), 24))
  RETURNING t.id)
SELECT (SELECT count(*) FROM r)::int AS finished, (SELECT count(*) FROM i)::int AS inspection_expired;"""
    novo["parameters"]["options"] = {}
    d["nodes"].append(novo)
    for v in d["connections"].values():
        for grp in v.get("main", []):
            if any(x["node"] == base["name"] for x in grp):
                grp.append({"node": novo["name"], "type": "main", "index": 0})
                return
    raise AssertionError("gatilho do Expirar nao encontrado")
