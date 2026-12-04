"""Ajustes de contexto por pessoa e de pedido com dois associados (usado por padronizar.py).

- Associado padrao: se a MESMA pessoa consultou um associado ha poucos minutos e agora diz "ele", "quero ativar ele",
  usa esse associado, mesmo que outra pessoa do grupo tenha consultado outro no intervalo.
- Dois associados na mesma mensagem: o nome so vale para a placa/CPF escrito junto dele. O que vem so com nome
  vira um pedido de placa/CPF, e o outro e consultado normalmente.
Os trechos JavaScript ficam em strings raw.
"""


def ajustar_03_pessoa(d):
    nd = {n["name"]: n for n in d["nodes"]}
    js = nd["Preparar prompt"]["parameters"]["jsCode"]

    def sub(a, b):
        nonlocal js
        assert a in js, a[:80]
        js = js.replace(a, b, 1)

    sub("min_ago: Number(x.min_ago), faixa };", "min_ago: Number(x.min_ago), faixa, same_requester: !!x.same_requester };")
    sub("const ORC = Number($env.CTX_MAX_CHARS ?? 20000);",
        r"""const padraoK = (Object.entries(lookups).find(([k, v]) => v.same_requester && v.faixa === 'recente') || [null])[0];
const padraoTxt = padraoK ? '\n\nASSOCIADO PADRÃO DESTA PESSOA: ' + padraoK + ' (ela mesma o consultou há ' + lookups[padraoK].min_ago + ' min)' : '';
const ORC = Number($env.CTX_MAX_CHARS ?? 20000);""")
    sub(r"' + lkTxt + '\n\n' + ctxTxt;", r"' + lkTxt + padraoTxt + '\n\n' + ctxTxt;")
    sub("return { json: { req, msgs, tickets, novas, lookups } };", "return { json: { req, msgs, tickets, novas, lookups, padrao: padraoK } };")
    sub("- Se a mensagem cita o nome (ou o primeiro nome) de um associado da lista,",
        "- ASSOCIADO PADRÃO: se aparece a linha \"ASSOCIADO PADRÃO DESTA PESSOA: Lk\", essa mesma pessoa consultou esse associado há poucos minutos. "
        "Quando ela não cita nome, placa nem CPF (\"quero ativar ele\", \"e o boleto dele?\", \"qual a situação dele\"), use esse Lk sem perguntar, "
        "mesmo que outras pessoas tenham consultado outros associados no grupo nesse meio tempo. Só pergunte se ela falar de outro associado.\n"
        "- Se a mensagem cita o nome (ou o primeiro nome) de um associado da lista,")
    sub("- Se não cita nome e a lista tem DOIS OU MAIS associados diferentes",
        "- Se não cita nome, não há ASSOCIADO PADRÃO e a lista tem DOIS OU MAIS associados diferentes")
    sub("Se citar duas ou três placas ou CPFs, é uma decisão consultar só:",
        "Se a mensagem traz um associado com placa ou CPF e outro só com nome (ex.: \"boleto da placa X e a situação do Fulano\"), devolva UMA decisão consultar, "
        "a da placa ou CPF, com associado = null; o sistema pede o dado do outro. O nome do associado só vale junto da placa ou CPF escrito com ele; "
        "nunca ponha o nome de um na consulta do outro. Se citar duas ou três placas ou CPFs, é uma decisão consultar só:")
    nd["Preparar prompt"]["parameters"]["jsCode"] = js

    js = nd["Validar decisões"]["parameters"]["jsCode"]
    # 1) rede de seguranca: pronome + associado padrao recente da mesma pessoa
    sub("    let consulta = null; let extras = [];",
        r"""    let extrasPedir = [];
    if (acao === 'pedir_dados' && prep.padrao && prep.lookups[prep.padrao] && !p.associado && intencao !== 'alteracao_cadastro') {
      const txt0 = cods.map(c => prep.msgs[c].texto || '').join(' ');
      const x0 = extrair([txt0]);
      if (!x0.placas.length && !x0.cpfs.length && !/e-?mail|telefone|endere[cç]o/i.test(txt0)
          && /\b(ele|ela|dele|dela|esse|essa|desse|dessa|este|esta|o mesmo|a mesma|aquele|aquela)\b/i.test(txt0)
          && !/\b(outro|outra|novo|nova|diferente)\b/i.test(txt0)) {
        acao = 'consultar'; intencao = /boleto|segunda via|2[ªa] via/i.test(txt0) ? 'boleto' : 'situacao';
        p.ref_consulta = prep.padrao; if (/\b(ativ|reativ|liber)/i.test(txt0)) p.objetivo = 'ativar';
        p.resposta = null; faltando = null; motivo = 'associado_padrao';
      }
    }
    let consulta = null; let extras = [];""")
    # 2) dois associados: o nome nao pode ir para a consulta da placa de outro
    sub("        const nomeOk = ids.length === 1 ? nomeNoTexto(p.associado, textos) : null;",
        r"""        let nomeOk = ids.length === 1 ? nomeNoTexto(p.associado, textos) : null;
        // segundo pedido na mesma mensagem, sem placa/CPF (ex.: "e a situacao do Fulano", "e a situacao do outro associado"), detectado pelo texto
        let segundo = null;
        if (ids.length >= 1) {
          const cl0 = textos.join('\n').split(/[\n,;.]+|\s+e\s+(?=[a-zà-ú])/i).map(s => s.trim()).filter(Boolean);
          const rxI = new RegExp(RE_PLACA.source + '|' + RE_CPF.source, 'i');
          const rxP2 = /boleto|segunda via|situa[cç]|ativ|d[eé]bito/i;
          const iA0 = cl0.findIndex(s => rxI.test(s) && rxP2.test(s));
          if (iA0 >= 0) for (let j = 0; j < cl0.length && !segundo; j++) {
            const s = cl0[j];
            if (j === iA0 || rxI.test(s) || !rxP2.test(s) || /\b(dele|dela|mesmo|mesma)\b|tamb[eé]m/i.test(s)) continue;
            const prox = cl0[j + 1] || '';
            const alfa = /^[A-Za-zÀ-ú]+(\s+[A-Za-zÀ-ú]+){1,5}$/.test(prox) && !rxP2.test(prox) && !rxI.test(prox);
            const m = s.match(/\bd[eoa]s?\s+([A-ZÀ-Ú][a-zà-ú]+(?:\s+[A-ZÀ-Ú][a-zà-ú]+)*)\s*$/);
            const nome = alfa ? prox : (m ? m[1] : null);
            segundo = { nome, intencao: /boleto|segunda via/i.test(s) ? 'boleto' : 'situacao' };
          }
        }
        if (segundo) {
          const pn0 = segundo.nome ? segundo.nome.trim().split(/\s+/)[0] : '';
          const pn1 = pn0 ? pn0.charAt(0).toUpperCase() + pn0.slice(1).toLowerCase() : '';
          nomeOk = null;
          extrasPedir.push({ intencao: segundo.intencao,
            resposta: pn1 ? 'E o ' + pn1 + ': me passa a placa ou o CPF dele para eu consultar?' : 'E o outro associado: me passa a placa ou o CPF dele para eu consultar?' });
        }
        if (nomeOk && !segundo) {
          const cl = textos.join('\n').split(/[\n,;.]+|\s+e\s+(?=[a-zà-ú])/i).map(s => s.trim()).filter(Boolean);
          const rxId = new RegExp(RE_PLACA.source + '|' + RE_CPF.source, 'i');
          const rxPed = /boleto|segunda via|situa|verific|consult|ativ|d[eé]bito|valor/i;
          const toks = nrm(nomeOk).split(/\s+/).filter(w => w.length >= 3);
          const iA = cl.findIndex(s => rxId.test(s));
          const iB = cl.findIndex(s => { const n = ' ' + nrm(s) + ' '; return toks.length && toks.every(w => n.includes(w)); });
          if (iA >= 0 && iB >= 0 && iA !== iB && rxPed.test(cl[iA]) && [iB - 1, iB].some(i => i !== iA && i >= 0 && rxPed.test(cl[i]))) {
            const pn = nomeOk.trim().split(/\s+/)[0];
            const cx = [iB - 1, iB].find(i => i !== iA && i >= 0 && rxPed.test(cl[i]));
            nomeOk = null;
            extrasPedir.push({ intencao: /boleto|segunda via/i.test(cl[cx]) ? 'boleto' : 'situacao',
              resposta: 'E o ' + pn + ': me passa a placa ou o CPF dele para eu consultar?' });
          }
        }""")
    sub("    for (const ex of extras) montar(cods, { acao: 'consultar'",
        r"""    for (const ep of extrasPedir) montar(cods, { acao: 'pedir_dados', motivo: 'segundo_associado_sem_dado', intencao: ep.intencao, ticket_id: null,
      faltando: 'identificador', resposta: ep.resposta, resumo: null, consulta: null, saudacao_junto: false });
    for (const ex of extras) montar(cods, { acao: 'consultar'""")
    nd["Validar decisões"]["parameters"]["jsCode"] = js
