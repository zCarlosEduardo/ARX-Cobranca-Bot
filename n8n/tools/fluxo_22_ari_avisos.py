"""Gera n8n/workflows/22-ari-avisos.json: o assistente (Ari) avisa os gestores no privado (migração 0020).
- 18h, seg-sex: resumo do dia (assistant_daily_summary).
- a cada 5 min, em horário de atendimento: alertas proativos (assistant_proactive_alerts): pedido esperando a
  equipe há 30+ min e pico de cancelamentos.
Destinatários: assistant_users ativos com notify = true e conversa 1:1 liberada.
Uso: python n8n/tools/fluxo_22_ari_avisos.py n8n/workflows
"""
import json, os, sys

sys.path.insert(0, os.path.dirname(__file__))
from ajustes_cobertura import _uid, _ligar, _pg, ID_00  # noqa: E402

ID_22 = "q22AriAvisosGest"


def fluxo_22():
    as18 = {"parameters": {"rule": {"interval": [{"field": "cronExpression", "expression": "0 18 * * 1-5"}]}},
            "id": _uid("22/18h"), "name": "Seg a sex 18h", "type": "n8n-nodes-base.scheduleTrigger", "typeVersion": 1.2, "position": [0, 0]}
    cada5 = {"parameters": {"rule": {"interval": [{"field": "minutes", "minutesInterval": 5}]}},
             "id": _uid("22/5min"), "name": "A cada 5 min", "type": "n8n-nodes-base.scheduleTrigger", "typeVersion": 1.2, "position": [0, 200]}
    nos = [as18, cada5,
           _pg("Resumo do dia aos gestores", "SELECT assistant_daily_summary() AS enviados;", None, [240, 0]),
           _pg("Alertas proativos aos gestores", "SELECT assistant_proactive_alerts() AS enviados;", None, [240, 200])]
    d = {"id": ID_22, "name": "22 - Ari avisos aos gestores", "active": False, "pinData": {}, "nodes": nos, "connections": {},
         "settings": {"executionOrder": "v1", "timezone": "America/Sao_Paulo", "saveManualExecutions": False,
                      "saveDataErrorExecution": "all", "saveDataSuccessfulExecution": "none", "errorWorkflow": ID_00}}
    _ligar(d, "Seg a sex 18h", "Resumo do dia aos gestores")
    _ligar(d, "A cada 5 min", "Alertas proativos aos gestores")
    return d


if __name__ == "__main__":
    d = fluxo_22()
    with open(os.path.join(sys.argv[1], "22-ari-avisos.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=2)
    print("ok 22-ari-avisos", len(d["nodes"]), "nos")
