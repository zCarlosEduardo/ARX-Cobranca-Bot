"""Replay do histórico real do grupo no bot, em modo sombra (nada é enviado).

Uso (na raiz do repositório, Git Bash):
  python -I n8n/tools/replay_historico.py preparar  CHAT_TXT [--n 300] [--seed 42]
  python -I n8n/tools/replay_historico.py rodar     [--intervalo 6] [--sga]
  python -I n8n/tools/replay_historico.py relatorio
  python -I n8n/tools/replay_historico.py limpar

- preparar: lê o export do WhatsApp, separa as conversas (thread = mensagens do mesmo consultor
  com até 30 min entre elas; rajada = até 3 min) e sorteia N threads. Guarda em .replay/amostra.json.
- rodar: cria o grupo "Replay histórico (sombra)" (papel support, modo shadow) e injeta as
  mensagens via ingest_message, com o tempo comprimido: 2 s entre mensagens da mesma rajada,
  75 s entre rajadas (tempo para o bot responder) e uma thread nova a cada --intervalo segundos.
  Cada thread usa um consultor pseudônimo próprio. Placas e CPFs ficam como estão (a consulta ao
  SGA é só leitura). Tudo que o bot faria sai como 'simulated' na outbox.
  --sga: o grupo vira "sandbox" (migração 0021): roda o caminho ATIVO completo, com consulta real ao SGA,
  pedidos, cards, terceirizada e cadastro, mas a trava no banco grava como 'simulated' todo envio ligado
  ao grupo, inclusive os cards e avisos que iriam para outros grupos.
- relatorio: lê lotes, tickets e outbox do grupo de replay, classifica cada thread e grava
  .replay/relatorio.md e .replay/casos.csv (com dados reais: a pasta está no .gitignore).
- limpar: apaga tudo que o replay gerou (mensagens, lotes, tickets, outbox, participantes, grupo).
"""
import csv
import json
import os
import random
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SAIDA = os.path.join(RAIZ, '.replay')
GRUPO_JID = '120363999999990001@g.us'
GRUPO_NOME = 'Replay histórico (sombra)'
GRUPO_NOME_SGA = 'Replay histórico (sandbox, SGA real)'
TENANT = 'ancore'
EQUIPE = re.compile(r'cobran[çc]a|cancelamento|reten[çc][ãa]o|gest[ãa]o|diretor|^- \*', re.I)
LINHA = re.compile(r'^\[(\d{1,2})/(\d{1,2})/(\d{2}), (\d{1,2}):(\d{2}):(\d{2})\s*([AP]M)\] ([^:]+): ?(.*)$')
MIDIA = [
    (re.compile(r'<v[íi]deo omitido>'), 'video'),
    (re.compile(r'<documento omitido>'), 'document'),
    (re.compile(r'<imagem ocultada>'), 'image'),
    (re.compile(r'<(mensagem de voz|[áa]udio) omitid[oa]>'), 'audio'),
    (re.compile(r'<figurinha omitida>'), 'sticker'),
]
RE_PLACA = re.compile(r'\b[A-Z]{3}[ -]?\d[A-Z0-9]\d{2}\b', re.I)
RE_CPF = re.compile(r'\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b')
RE_CORTESIA = re.compile(r'^\W*(bom dia|boa tarde|boa noite|ol[áa]|oi|obrigad[oa]|ok|certo|blz|beleza|valeu|show|perfeito|top|grat[ao]|agrade[çc]o|muito obrigad[oa]|disponha|tudo bem)\W*$', re.I)


# ----------------------------------------------------------------------------------------------- db
def _env():
    env = dict(os.environ)
    with open(os.path.join(RAIZ, '.env'), encoding='utf-8') as f:
        for ln in f:
            ln = ln.strip()
            if ln and not ln.startswith('#') and '=' in ln:
                k, v = ln.split('=', 1)
                env.setdefault(k, v.strip().strip('"').strip("'"))
    env['MSYS_NO_PATHCONV'] = '1'
    return env


ENV = _env()
PSQL = ['docker', 'compose', '--env-file', os.path.join(RAIZ, '.env'), '-f', os.path.join(RAIZ, 'infra', 'compose.dev.yml'),
        'exec', '-T', 'postgres', 'psql', '-U', ENV.get('POSTGRES_USER', 'postgres'), '-d', ENV.get('BOT_DB', 'bot'),
        '-v', 'ON_ERROR_STOP=1', '-At', '-q']


def sql(q):
    r = subprocess.run(PSQL, input=q.encode('utf-8'), capture_output=True, env=ENV)
    if r.returncode != 0:
        raise SystemExit('psql: ' + r.stderr.decode('utf-8', 'replace'))
    return r.stdout.decode('utf-8')


def sql_json(q):
    out = sql(q).strip()
    return json.loads(out) if out else None


def lit(s):
    return "'" + str(s).replace("'", "''") + "'"


# ------------------------------------------------------------------------------------------ preparar
def ler_chat(caminho):
    msgs, atual = [], None
    with open(caminho, encoding='utf-8') as f:
        for ln in f:
            ln = ln.rstrip('\n').replace('‎', '')
            m = LINHA.match(ln)
            if m:
                mo, d, a, h, mi, s, ap, quem, txt = m.groups()
                h = int(h) % 12 + (12 if ap == 'PM' else 0)
                ts = datetime(2000 + int(a), int(mo), int(d), h, int(mi), int(s))
                atual = {'ts': ts, 'quem': quem.strip(), 'texto': txt}
                msgs.append(atual)
            elif atual is not None:
                atual['texto'] += '\n' + ln
    for m in msgs:
        m['equipe'] = bool(EQUIPE.search(m['quem']))
        t = m['texto']
        m['encaminhada'] = t.startswith('[Encaminhada]')
        t = re.sub(r'^\[Encaminhada\]\s*', '', t)
        tipo = 'text'
        for rx, k in MIDIA:
            if rx.search(t):
                tipo, t = k, rx.sub('', t).strip()
                break
        m['tipo'], m['texto'] = tipo, t.strip()
    return [m for m in msgs if m['quem'] and 'criptografia de ponta a ponta' not in m['texto']]


def montar_threads(msgs):
    por_pessoa = defaultdict(list)
    for i, m in enumerate(msgs):
        m['i'] = i
        if not m['equipe']:
            por_pessoa[m['quem']].append(m)
    threads = []
    for quem, ms in por_pessoa.items():
        th = None
        for m in ms:
            if th and (m['ts'] - th[-1]['ts']).total_seconds() <= 1800:
                th.append(m)
            else:
                th = [m]
                threads.append(th)
    out = []
    for th in threads:
        rajadas, r = [], None
        for m in th:
            if r and (m['ts'] - r[-1]['ts']).total_seconds() <= 180:
                r.append(m)
            else:
                r = [m]
                rajadas.append(r)
        rajadas = [r[:8] for r in rajadas[:4]]
        ini, fim = rajadas[0][0], rajadas[-1][-1]
        # referência: o que a equipe escreveu entre o início da thread e 30 min depois do fim
        ref = [x for x in msgs[ini['i']:] if x['equipe'] and x['ts'] >= ini['ts']
               and (x['ts'] - fim['ts']).total_seconds() <= 1800][:6]
        out.append({'quem': quem, 'inicio': ini['ts'].isoformat(),
                    'rajadas': [[{'tipo': m['tipo'], 'texto': m['texto'], 'encaminhada': m['encaminhada']} for m in r] for r in rajadas],
                    'equipe': [{'quem': x['quem'], 'tipo': x['tipo'], 'texto': x['texto'][:400],
                                'min': round((x['ts'] - ini['ts']).total_seconds() / 60, 1)} for x in ref]})
    return out


def categoria(th):
    txt = ' '.join(m['texto'] for r in th['rajadas'] for m in r).lower()
    tipos = Counter(m['tipo'] for r in th['rajadas'] for m in r)
    tem_id = bool(RE_PLACA.search(txt) or RE_CPF.search(txt) or re.search(r'\b\d{11}\b', txt))
    if 'solicitação de cancelamento' in txt or re.search(r'\bcancel', txt):
        return 'cancelamento'
    if re.search(r'c[óo]digo do dia|c[óo]digo de hoje', txt):
        return 'codigo_do_dia'
    if tipos['video'] or re.search(r'revistori|vistori', txt):
        return 'revistoria'
    if re.search(r'comprovante|j[áa] pag|pagou|pago|baixa', txt):
        return 'pagamento/comprovante'
    if re.search(r'vencimento|mudar a data|alterar a data', txt):
        return 'vencimento'
    if re.search(r'boleto|pix|2[ªa] via|segunda via|link', txt):
        return 'boleto' + ('' if tem_id else ' (sem id)')
    if re.search(r'situa[çc][ãa]o|ativ[oa]|inativ|inadimpl|consta|status|como est', txt):
        return 'situacao' + ('' if tem_id else ' (sem id)')
    if re.search(r'retorno|alguma novidade|conseguiu|ainda n[ãa]o|aguardando', txt):
        return 'cobrança de retorno'
    if tem_id:
        return 'identificador solto'
    so_cortesia = all(m['tipo'] == 'sticker' or (m['tipo'] == 'text' and RE_CORTESIA.match(m['texto'] or '.'))
                      for r in th['rajadas'] for m in r)
    if so_cortesia:
        return 'cortesia'
    if all(m['tipo'] != 'text' and not m['texto'] for r in th['rajadas'] for m in r):
        return 'midia avulsa'
    return 'outros'


def preparar(args):
    caminho = args[0]
    n = int(_opt(args, '--n', 300))
    seed = int(_opt(args, '--seed', 42))
    msgs = ler_chat(caminho)
    threads = montar_threads(msgs)
    for t in threads:
        t['categoria'] = categoria(t)
    amostra = random.Random(seed).sample(threads, min(n, len(threads)))
    amostra.sort(key=lambda t: t['inicio'])
    for k, t in enumerate(amostra, 1):
        t['seq'] = k
    os.makedirs(SAIDA, exist_ok=True)
    with open(os.path.join(SAIDA, 'amostra.json'), 'w', encoding='utf-8') as f:
        json.dump({'gerado': datetime.now().isoformat(), 'seed': seed, 'total_threads': len(threads), 'threads': amostra}, f, ensure_ascii=False, indent=1)
    print(f'{len(msgs)} mensagens, {len(threads)} threads; amostra de {len(amostra)} gravada em .replay/amostra.json')
    print(Counter(t['categoria'] for t in amostra).most_common())


# --------------------------------------------------------------------------------------------- rodar
def _opt(args, nome, padrao):
    return args[args.index(nome) + 1] if nome in args else padrao


def garantir_grupo(sga=False):
    if sga:   # sem a trava no outbox (0021) o caminho ativo enviaria de verdade: não roda
        trava = sql("SELECT count(*) FROM pg_trigger WHERE tgname = 'trg_outbox_sandbox' AND NOT tgisinternal;").strip()
        if trava.splitlines()[-1] != '1':
            raise SystemExit('trava trg_outbox_sandbox (migração 0021) não encontrada: não dá para rodar com --sga')
    modo, sandbox, nome = ('active', 'true', GRUPO_NOME_SGA) if sga else ('shadow', 'false', GRUPO_NOME)
    gid = sql(f"""
BEGIN;
INSERT INTO wa_groups (company_id, group_jid, name, roles, mode, active, sandbox)
SELECT c.id, {lit(GRUPO_JID)}, {lit(nome)}, ARRAY['support'], 'shadow', false, {sandbox} FROM companies c WHERE c.slug = {lit(TENANT)}
ON CONFLICT DO NOTHING;
UPDATE wa_groups SET sandbox = {sandbox}, name = {lit(nome)} WHERE group_jid = {lit(GRUPO_JID)};
UPDATE wa_groups SET mode = '{modo}', active = true WHERE group_jid = {lit(GRUPO_JID)};
COMMIT;
SELECT id FROM wa_groups WHERE group_jid = {lit(GRUPO_JID)} AND sandbox = {sandbox} AND mode = '{modo}';""").strip()
    return int(gid.splitlines()[-1])


def rodar(args):
    with open(os.path.join(SAIDA, 'amostra.json'), encoding='utf-8') as f:
        amostra = json.load(f)
    intervalo = float(_opt(args, '--intervalo', 6))
    sga = '--sga' in args
    run = datetime.now().strftime('%m%d%H%M')
    gid = garantir_grupo(sga)
    agenda = []
    for k, th in enumerate(amostra['threads']):
        t = k * intervalo
        contato = f"55009{th['seq']:08d}"
        for j, raj in enumerate(th['rajadas']):
            if j:
                t += 75
            for q, m in enumerate(raj):
                p = {'tenant_id': TENANT, 'group_id': GRUPO_JID, 'contact_id': contato,
                     'sender_name': f"Consultor R{th['seq']:03d}", 'message_id': f"RPL{run}-{th['seq']}-{j}-{q}",
                     'type': m['tipo'], 'from_me': False}
                if m['tipo'] == 'text':
                    p['text'] = m['texto']
                elif m['texto']:
                    p['caption'] = m['texto']
                agenda.append((t, p))
                t += 2
    agenda.sort(key=lambda x: x[0])
    with open(os.path.join(SAIDA, 'execucao.json'), 'w', encoding='utf-8') as f:
        json.dump({'run': run, 'group_id': gid, 'sga': sga, 'inicio': datetime.now().isoformat(), 'mensagens': len(agenda)}, f)
    print(f'grupo {gid}; {len(agenda)} mensagens em ~{agenda[-1][0] / 60:.0f} min (run {run})', flush=True)
    proc = subprocess.Popen(PSQL, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                            stderr=open(os.path.join(SAIDA, 'psql.err'), 'wb'), env=ENV)
    t0 = time.time()
    for k, (t, p) in enumerate(agenda, 1):
        espera = t0 + t - time.time()
        if espera > 0:
            time.sleep(espera)
        p['timestamp'] = str(int(time.time()))
        tag = '$rpl$'
        proc.stdin.write(f"SELECT status FROM ingest_message({tag}{json.dumps(p, ensure_ascii=False)}{tag}::jsonb);\n".encode('utf-8'))
        proc.stdin.flush()
        if k % 50 == 0:
            print(f'{k}/{len(agenda)} enviadas', flush=True)
    proc.stdin.close()
    proc.wait()
    print('injeção concluída; aguardando o bot terminar...', flush=True)
    aguardar(gid)


def aguardar(gid, limite=1800):
    t0, quieto = time.time(), 0
    while time.time() - t0 < limite:
        pend = sql(f"""
SELECT (SELECT count(*) FROM messages WHERE group_id = {gid} AND batch_id IS NULL AND author_type = 'member' AND handled_at IS NULL)
     + (SELECT count(*) FROM batches WHERE group_id = {gid} AND state IN ('pending','processing'))
     + (SELECT count(*) FROM tickets WHERE group_id = {gid} AND state IN ('new','querying','awaiting_sga'));""").strip()
        quieto = quieto + 1 if pend == '0' else 0
        if quieto >= 4:
            print('bot terminou', flush=True)
            return
        time.sleep(15)
    print('limite de espera atingido (há itens pendentes)', flush=True)


# ----------------------------------------------------------------------------------------- relatorio
def resultado_bot(r):
    acoes = [a.get('action') for d in r['decisoes'] for a in (d or [])]
    respostas = [o for o in r['outbox'] if o['type'] in ('reply', 'registration_consultant_notice')]
    card = (any(o['type'] == 'human_card' for o in r['outbox']) or any(t['state'] == 'awaiting_human' for t in r['tickets'])
            or 'humano' in acoes)
    terc = any(o['type'] == 'outsourced_notice' for o in r['outbox']) or any(t['result'] == 'forwarded_outsourced' for t in r['tickets'])
    boleto = any(o.get('media') for o in respostas) or any(re.search(r'^000201|linha digit|boleto (em anexo|segue)', o['text'] or '', re.I) for o in respostas)
    if any(b['state'] == 'error' for b in r['lotes']) or any(t['state'] == 'error' for t in r['tickets']):
        return 'erro'
    if not r['lotes']:
        return 'sem lote'
    if any(b['state'] in ('pending', 'processing') for b in r['lotes']) or any(t['state'] in ('new', 'querying', 'awaiting_sga') for t in r['tickets']):
        return 'pendente'
    if boleto:
        return 'enviou boleto'
    if terc:
        return 'terceirizada'
    if card:
        return 'humano'
    if 'pedir_dados' in acoes:
        return 'pediu dados'
    if respostas:
        return 'respondeu'
    if 'consultar' in acoes:
        return 'consultaria o SGA'   # em modo sombra o 03 não chama o 06: seria boleto/situação ou encaminhamento
    if acoes and all(a == 'ignorar' for a in acoes):
        return 'ignorou'
    return 'sem resposta'


def esperado_ok(cat, res):
    """Heurística: o resultado do bot é aceitável para a categoria do pedido?"""
    if res in ('erro', 'sem lote', 'pendente'):
        return False
    subst = cat not in ('cortesia', 'midia avulsa')
    if subst and res in ('ignorou', 'sem resposta'):
        return False
    if cat in ('boleto', 'situacao', 'identificador solto') and res in ('humano',):
        return None   # depende do SGA: revisar
    if cat == 'cortesia' and res in ('humano', 'pediu dados'):
        return False
    return True


def relatorio(args):
    with open(os.path.join(SAIDA, 'amostra.json'), encoding='utf-8') as f:
        amostra = json.load(f)
    with open(os.path.join(SAIDA, 'execucao.json'), encoding='utf-8') as f:
        exe = json.load(f)
    gid = exe['group_id']
    dados = sql_json(f"""
SELECT coalesce(json_agg(x), '[]') FROM (
  SELECT pa.jid,
    (SELECT coalesce(json_agg(json_build_object('id', b.id, 'state', b.state, 'error', b.error) ORDER BY b.id), '[]') FROM batches b WHERE b.participant_id = pa.id AND b.group_id = {gid}) AS lotes,
    (SELECT coalesce(json_agg(b.decision ORDER BY b.id), '[]') FROM batches b WHERE b.participant_id = pa.id AND b.group_id = {gid}) AS decisoes,
    (SELECT coalesce(json_agg(json_build_object('id', t.id, 'state', t.state, 'intent', t.intent, 'result', t.result,
             'human_reason', t.human_reason, 'missing', t.missing, 'ident', t.identifier_type) ORDER BY t.id), '[]')
       FROM tickets t WHERE t.participant_id = pa.id AND t.group_id = {gid}) AS tickets,
    (SELECT coalesce(json_agg(json_build_object('type', o.type, 'text', left(o.text, 700), 'media', o.media IS NOT NULL,
             'seg', round(extract(epoch FROM o.created_at - (SELECT min(m.created_at) FROM messages m WHERE m.participant_id = pa.id AND m.group_id = {gid})))) ORDER BY o.id), '[]')
       FROM outbox o WHERE o.batch_id IN (SELECT b.id FROM batches b WHERE b.participant_id = pa.id AND b.group_id = {gid})
          OR o.ticket_id IN (SELECT t.id FROM tickets t WHERE t.participant_id = pa.id AND t.group_id = {gid})) AS outbox
  FROM participants pa WHERE pa.jid LIKE '55009%@s.whatsapp.net'
) x;""")
    por_jid = {d['jid']: d for d in dados}
    linhas, tab = [], defaultdict(Counter)
    for th in amostra['threads']:
        r = por_jid.get(f"55009{th['seq']:08d}@s.whatsapp.net", {'lotes': [], 'decisoes': [], 'tickets': [], 'outbox': []})
        res = resultado_bot(r)
        ok = esperado_ok(th['categoria'], res)
        tab[th['categoria']][res] += 1
        primeira = next((o['seg'] for o in r['outbox'] if o['type'] == 'reply'), None)
        linhas.append({'seq': th['seq'], 'categoria': th['categoria'], 'resultado': res,
                       'avaliacao': {True: 'ok', False: 'FALHA', None: 'revisar'}[ok], 'primeira_resposta_s': primeira,
                       'pedido': ' || '.join(' | '.join((f"[{m['tipo']}] " if m['tipo'] != 'text' else '') + (m['texto'] or '') for m in raj) for raj in th['rajadas'])[:700],
                       'bot': ' || '.join(f"[{o['type']}] {o['text'] or ''}" for o in r['outbox'] if o['type'] != 'reception_notice')[:900],
                       'acoes': ','.join(str(a.get('action')) + (f"({a.get('reason')})" if a.get('reason') else '') for d in r['decisoes'] for a in (d or [])),
                       'tickets': ','.join(f"{t['intent']}/{t['state']}/{t['result'] or t['human_reason'] or ''}" for t in r['tickets']),
                       'equipe': ' || '.join(f"+{e['min']}min {e['quem'].split()[0]}: " + (f"[{e['tipo']}] " if e['tipo'] != 'text' else '') + e['texto'][:200] for e in th['equipe'])[:700]})
    with open(os.path.join(SAIDA, 'casos.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0].keys()), delimiter=';')
        w.writeheader()
        w.writerows(linhas)
    av = Counter(l['avaliacao'] for l in linhas)
    res_total = Counter(l['resultado'] for l in linhas)
    tempos = sorted(l['primeira_resposta_s'] for l in linhas if l['primeira_resposta_s'] is not None)
    pct = lambda p: tempos[min(len(tempos) - 1, int(len(tempos) * p))] if tempos else None
    md = [f"# Replay do histórico ({exe['run']})", '',
          f"{len(linhas)} conversas reais sorteadas (seed {amostra['seed']}) de {amostra['total_threads']}, injetadas no grupo "
          + ("sandbox: caminho ativo completo com consulta real ao SGA, toda saída simulada." if exe.get('sga') else "sombra.") + " Nada foi enviado.", '',
          f"**Avaliação automática:** ok {av['ok']} · revisar {av['revisar']} · falha {av['FALHA']}", '',
          f"**Tempo até a 1ª resposta** (desde a 1ª mensagem): p50 {pct(.5)} s · p90 {pct(.9)} s · máx {tempos[-1] if tempos else None} s", '',
          '## Resultado do bot', '', '| resultado | conversas |', '|---|---|'] + [f'| {k} | {v} |' for k, v in res_total.most_common()]
    cols = sorted(res_total)
    md += ['', '## Categoria do pedido × resultado', '', '| categoria | ' + ' | '.join(cols) + ' | total |', '|---' * (len(cols) + 2) + '|']
    for cat, c in sorted(tab.items(), key=lambda x: -sum(x[1].values())):
        md.append(f'| {cat} | ' + ' | '.join(str(c.get(k, '')) for k in cols) + f' | {sum(c.values())} |')
    for titulo, filtro in [('Falhas', 'FALHA'), ('Para revisar', 'revisar')]:
        md += ['', f'## {titulo}', '']
        for l in [l for l in linhas if l['avaliacao'] == filtro]:
            md += [f"### #{l['seq']} · {l['categoria']} → {l['resultado']}", '',
                   f"- **Pedido:** {l['pedido']}", f"- **Bot:** {l['bot'] or '(nada)'}", f"- **Ações:** {l['acoes']} · **Tickets:** {l['tickets']}",
                   f"- **Equipe (ref.):** {l['equipe'] or '(nada perto)'}", '']
    with open(os.path.join(SAIDA, 'relatorio.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(md))
    print('\n'.join(md[:12 + len(res_total) + len(tab) + 6]))
    print('\n.replay/relatorio.md e .replay/casos.csv gravados')


# -------------------------------------------------------------------------------------------- limpar
def limpar(args):
    print(sql(f"""
BEGIN;
SET LOCAL lock_timeout = '15s';
CREATE TEMP TABLE g AS SELECT id FROM wa_groups WHERE group_jid = {lit(GRUPO_JID)};
CREATE TEMP TABLE p AS SELECT id FROM participants WHERE jid LIKE '55009%@s.whatsapp.net';
CREATE TEMP TABLE b AS SELECT id FROM batches WHERE group_id IN (SELECT id FROM g);
CREATE TEMP TABLE t AS SELECT id FROM tickets WHERE group_id IN (SELECT id FROM g) OR batch_id IN (SELECT id FROM b);
CREATE TEMP TABLE m AS SELECT id FROM messages WHERE group_id IN (SELECT id FROM g);
DELETE FROM outbox WHERE batch_id IN (SELECT id FROM b) OR ticket_id IN (SELECT id FROM t) OR group_id IN (SELECT id FROM g)
   OR key IN (SELECT 'alert:batch:' || id FROM b)
   OR key IN (SELECT 'alert:inspection:' || i.id FROM inspections i WHERE i.ticket_id IN (SELECT id FROM t));
DELETE FROM inspections WHERE ticket_id IN (SELECT id FROM t) OR message_id IN (SELECT id FROM m);
DELETE FROM ticket_events WHERE ticket_id IN (SELECT id FROM t) OR batch_id IN (SELECT id FROM b);
DELETE FROM ticket_messages WHERE ticket_id IN (SELECT id FROM t) OR message_id IN (SELECT id FROM m);
DELETE FROM ticket_suggestions WHERE ticket_id IN (SELECT id FROM t);
DELETE FROM evaluations WHERE ticket_id IN (SELECT id FROM t);
UPDATE tickets SET origin_ticket_id = NULL WHERE origin_ticket_id IN (SELECT id FROM t);
DELETE FROM tickets WHERE id IN (SELECT id FROM t);
DELETE FROM message_payloads WHERE message_id IN (SELECT id FROM m);
DELETE FROM conversation_summaries WHERE group_id IN (SELECT id FROM g) OR participant_id IN (SELECT id FROM p);
DELETE FROM messages WHERE id IN (SELECT id FROM m);
DELETE FROM batches WHERE id IN (SELECT id FROM b);
DELETE FROM participants WHERE id IN (SELECT id FROM p) AND NOT EXISTS (SELECT 1 FROM messages x WHERE x.participant_id = participants.id);
DELETE FROM wa_groups WHERE id IN (SELECT id FROM g);
SELECT 'removidos: ' || (SELECT count(*) FROM m) || ' mensagens, ' || (SELECT count(*) FROM b) || ' lotes, ' || (SELECT count(*) FROM t) || ' tickets';
COMMIT;"""))


if __name__ == '__main__':
    cmds = {'preparar': preparar, 'rodar': rodar, 'relatorio': relatorio, 'limpar': limpar}
    if len(sys.argv) < 2 or sys.argv[1] not in cmds:
        raise SystemExit(__doc__)
    cmds[sys.argv[1]](sys.argv[2:])
