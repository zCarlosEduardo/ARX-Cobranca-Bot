"""Ajustes de escala (100+ grupos) sobre os workflows do n8n. Ver docs/12 secao 11.

1. 02 publica cada lote na fila RabbitMQ `lotes` (antes chamava o 03 por "Executar workflow", e TODOS os lotes
   da rodada rodavam dentro do mesmo worker). O novo fluxo 15 consome a fila: cada mensagem vira uma execucao,
   e o modo fila do n8n distribui as execucoes entre os workers. Se o 03 falhar, o 15 chama fail_batch
   (o lote volta para a fila na hora, em vez de esperar 10 min pelo recover_stuck).
2. 03 publica a consulta na fila `consultas` (antes chamava o 11 dentro do mesmo worker). O fluxo 16 consome.
   O poller de 1 min do 11 continua como rede de seguranca.
3. 05 passa o orcamento por numero (OUTBOX_PER_ROUND, OUTBOX_PER_MINUTE) para reserve_outbox (migracao 0012).
4. Card para a equipe vira o tipo 'human_card' (era 'registration_group_notice').

Uso direto (aplica em n8n/workflows/ e grava 15 e 16):  python -I n8n/tools/ajustes_escala.py n8n/workflows
Idempotente. Tambem e chamado pelo padronizar.py."""
import json, os, sys, uuid

ID_03, ID_11 = "6hOucABpjnL5GRCZ", "w4p5PhrMAZmgNoMa"
ID_15, ID_16 = "q15LotesFilaN8n1", "q16ConsultaFila1"
ID_00 = "hGwryb4Wx8GIuiC0"
CRED_RABBIT = {"rabbitmq": {"id": "U7RWoksTSArkrjet", "name": "RabbitMQ account"}}
CRED_PG = {"postgres": {"id": "63ndrBWF2TyrXS6B", "name": "Postgres account"}}
FILA_LOTES, FILA_CONSULTAS = "lotes", "consultas"
PARALELO = 30   # mensagens em execucao ao mesmo tempo por fila (~ N_WORKERS x concorrencia)


def _uid(seed):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "cobranca-bot/" + seed))


def _trocar_no(d, antigo, novo):
    """Substitui o no `antigo` por `novo` mantendo as ligacoes."""
    nos = d["nodes"]
    i = next((k for k, n in enumerate(nos) if n["name"] == antigo), None)
    if i is None:
        return False
    novo.setdefault("position", nos[i]["position"])
    nos[i] = novo
    con = d["connections"]
    if antigo in con:
        con[novo["name"]] = con.pop(antigo)
    for src in con.values():
        for saidas in src.values():
            for lista in saidas:
                for e in lista or []:
                    if e["node"] == antigo:
                        e["node"] = novo["name"]
    return True


def _publicar(nome, fila, mensagem):
    return {
        "parameters": {"queue": fila, "sendInputData": False, "message": mensagem,
                       "options": {"assertQueue": True, "durable": True}},
        "id": _uid(nome), "name": nome, "type": "n8n-nodes-base.rabbitmq", "typeVersion": 1.1,
        "retryOnFail": True, "maxTries": 3, "waitBetweenTries": 2000, "credentials": CRED_RABBIT,
    }


def _garantir_assert(d):
    for n in d["nodes"]:
        if n["type"] == "n8n-nodes-base.rabbitmq":
            n["parameters"].setdefault("options", {})["assertQueue"] = True


def ajustar_02_fila(d):
    _garantir_assert(d)
    _trocar_no(d, "Processar lote (fluxo 03)",
               _publicar("Publicar lote (fila lotes)", FILA_LOTES, "={{ JSON.stringify({ batch_id: $json.batch_id }) }}"))


def ajustar_03_fila(d):
    _garantir_assert(d)
    _trocar_no(d, "Responder consulta (fluxo 11)",
               _publicar("Publicar consulta (fila consultas)", FILA_CONSULTAS, "={{ JSON.stringify({ ticket_id: $json.ticket_id }) }}"))


def ajustar_card_tipo(d):
    for n in d["nodes"]:
        if n["name"] == "Card para a equipe (resumo)":
            q = n["parameters"]["query"]
            n["parameters"]["query"] = q.replace("p_type := 'registration_group_notice'", "p_type := 'human_card'")


def ajustar_05_ritmo(d):
    for n in d["nodes"]:
        p = n["parameters"]
        if n["name"] == "Reservar saídas pendentes":
            p["query"] = p["query"].replace("reserve_outbox($1::int)", "reserve_outbox($1::int, $2::int, $3::int)")
            p["options"]["queryReplacement"] = ("={{ [Number($env.OUTBOX_RESERVE_QTY || 10), Number($env.OUTBOX_PER_ROUND || 6), "
                                                "Number($env.OUTBOX_PER_MINUTE || 30)] }}")
        if n["name"] == "Marcar enviada (e fechar o ticket de cadastro)" and "'human_card'" not in p["query"]:
            p["query"] = (p["query"]
                          .replace("WHEN o.type IN ('registration_group_notice', 'outsourced_notice') THEN 'forwarded'",
                                   "WHEN o.type IN ('registration_group_notice', 'outsourced_notice', 'human_card') THEN 'forwarded'")
                          .replace("AND o.type IN ('reply', 'registration_group_notice', 'registration_consultant_notice', 'outsourced_notice')",
                                   "AND o.type IN ('reply', 'registration_group_notice', 'registration_consultant_notice', 'outsourced_notice', 'human_card')"))


def ajustar_07_card(d):
    for n in d["nodes"]:
        if n["name"] == "Escalar falhas de envio" and "'human_card'" not in n["parameters"]["query"]:
            n["parameters"]["query"] = n["parameters"]["query"].replace(
                "'outsourced_notice', 'registration_group_notice')", "'outsourced_notice', 'registration_group_notice', 'human_card')")


def _consumidor(wid, nome, fila, alvo_id, alvo_nome, campo, com_falha):
    gatilho = {
        "parameters": {"queue": fila, "options": {"acknowledge": "executionFinishes", "jsonParseBody": True,
                                                   "onlyContent": True, "parallelMessages": PARALELO, "assertQueue": True, "durable": True}},
        "id": _uid(nome + "/gatilho"), "name": "Fila " + fila, "type": "n8n-nodes-base.rabbitmqTrigger",
        "typeVersion": 1, "position": [0, 0], "credentials": CRED_RABBIT,
    }
    chamar = {
        "parameters": {
            "workflowId": {"__rl": True, "value": alvo_id, "mode": "list",
                           "cachedResultUrl": "/workflow/" + alvo_id, "cachedResultName": alvo_nome},
            "workflowInputs": {"mappingMode": "defineBelow", "value": {campo: "={{ $json." + campo + " }}"},
                               "matchingColumns": [campo],
                               "schema": [{"id": campo, "displayName": campo, "required": False, "defaultMatch": False,
                                           "display": True, "canBeUsedToMatch": True, "type": "number", "removed": False}],
                               "attemptToConvertTypes": True, "convertFieldsToString": False},
            "options": {"waitForSubWorkflow": True}},
        "id": _uid(nome + "/chamar"), "name": "Executar " + alvo_nome, "type": "n8n-nodes-base.executeWorkflow",
        "typeVersion": 1.2, "position": [260, 0],
    }
    nos = [gatilho, chamar]
    con = {gatilho["name"]: {"main": [[{"node": chamar["name"], "type": "main", "index": 0}]]}}
    if com_falha:
        chamar["onError"] = "continueErrorOutput"
        falha = {
            "parameters": {"operation": "executeQuery",
                           "query": "SELECT fail_batch($1::bigint, $2::text) AS result;",
                           "options": {"queryReplacement": "={{ [$('Fila " + fila + "').item.json.batch_id, "
                                       "String($json.error?.message ?? $json.error ?? 'erro no fluxo 03')] }}"}},
            "id": _uid(nome + "/falha"), "name": "Devolver lote para a fila (fail_batch)",
            "type": "n8n-nodes-base.postgres", "typeVersion": 2.8, "position": [520, 120],
            "retryOnFail": True, "maxTries": 3, "waitBetweenTries": 2000, "credentials": CRED_PG,
        }
        nos.append(falha)
        con[chamar["name"]] = {"main": [[], [{"node": falha["name"], "type": "main", "index": 0}]]}
    return {
        "id": wid, "name": nome, "active": False, "pinData": {}, "nodes": nos, "connections": con,
        "settings": {"executionOrder": "v1", "timezone": "America/Sao_Paulo", "saveManualExecutions": False,
                     "saveDataErrorExecution": "all", "saveDataSuccessfulExecution": "none", "errorWorkflow": ID_00},
    }


def gravar_novos(dst):
    novos = {
        "15-consumir-fila-lotes": _consumidor(ID_15, "15 - Consumir fila de lotes", FILA_LOTES, ID_03,
                                              "03 - Processar lote (IA)", "batch_id", True),
        "16-consumir-fila-consultas": _consumidor(ID_16, "16 - Consumir fila de consultas", FILA_CONSULTAS, ID_11,
                                                  "11 - Responder consulta", "ticket_id", False),
    }
    for slug, d in novos.items():
        with open(os.path.join(dst, slug + ".json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=2)
        print("ok", slug, len(d["nodes"]), "nos")


def aplicar(pre, d):
    if pre == "02": ajustar_02_fila(d)
    if pre == "03": ajustar_03_fila(d); ajustar_card_tipo(d)
    if pre == "05": ajustar_05_ritmo(d)
    if pre == "07": ajustar_07_card(d)
    if pre == "11": ajustar_card_tipo(d)
    if pre in ("03", "11", "12", "13", "14"):   # decisoes ficam no banco; historico so de erro
        d.setdefault("settings", {})["saveDataSuccessfulExecution"] = "none"


if __name__ == "__main__":
    pasta = sys.argv[1]
    for f in sorted(os.listdir(pasta)):
        pre = f[:2]
        if not f.endswith(".json") or pre in ("15", "16"):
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
