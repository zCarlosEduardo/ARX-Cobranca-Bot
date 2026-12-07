"""Gera n8n/workflows/20-saude.json: monitoramento de saúde a cada 2 min.

Lê o estado de cada instância da Evolution (WhatsApp conectado?), chama health_check() (0017), que confere a fila,
o SGA, o backup e o código do dia, e enfileira os alertas no(s) grupo(s) com papel 'alert'. Se ALERT_WEBHOOK_URL
estiver definido, os alertas também vão por webhook (para quando o próprio WhatsApp caiu).
Uso: python n8n/tools/fluxo_20_saude.py n8n/workflows
"""
import json, os, sys

sys.path.insert(0, os.path.dirname(__file__))
from ajustes_cobertura import _uid, _ligar, _code, _pg, _se, CRED_EVO, ID_00  # noqa: E402

ID_20 = "q20SaudeDoBot001"

INSTANCIAS = """SELECT DISTINCT c.instance AS instancia,
       COALESCE((SELECT cc.value #>> '{}' FROM company_config cc WHERE cc.company_id = c.id AND cc.key = 'evolution_url'), 'http://evolution:8080') AS evo_url
FROM companies c
WHERE c.active AND c.instance IS NOT NULL
  AND EXISTS (SELECT 1 FROM wa_groups g WHERE g.company_id = c.id AND g.active);"""

JUNTAR = """// Estado de cada número: 'open' = conectado. Sem resposta da Evolution também é problema.
const inst = $('Instâncias ativas').all().map(i => i.json);
const resp = $input.all();
const whatsapp = inst.map((c, i) => {
  const b = resp[i]?.json?.body ?? {};
  const estado = b.instance?.state ?? b.state ?? (resp[i]?.json?.statusCode ? 'erro ' + resp[i].json.statusCode : null);
  return { instancia: c.instancia, estado: estado || 'sem resposta' };
});
return [{ json: { whatsapp } }];"""

CONFERIR = """WITH a AS (SELECT * FROM health_check($1::jsonb))
SELECT health_notify(COALESCE((SELECT jsonb_agg(to_jsonb(a)) FROM a), '[]')) AS enfileirados,
       COALESCE((SELECT jsonb_agg(to_jsonb(a)) FROM a), '[]') AS alertas;"""


def fluxo_20():
    agenda = {"parameters": {"rule": {"interval": [{"field": "minutes", "minutesInterval": 2}]}},
              "id": _uid("20/agenda"), "name": "A cada 2 min", "type": "n8n-nodes-base.scheduleTrigger",
              "typeVersion": 1.2, "position": [0, 0]}
    inst = _pg("Instâncias ativas", INSTANCIAS, None, [220, 0], alwaysOutputData=True)
    estado = {"parameters": {"url": "={{ $json.evo_url }}/instance/connectionState/{{ $json.instancia }}",
                             "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
                             "options": {"response": {"response": {"fullResponse": True, "neverError": True, "responseFormat": "json"}},
                                         "timeout": 10000}},
              "id": _uid("20/estado"), "name": "Estado do WhatsApp", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
              "position": [440, 0], "credentials": CRED_EVO, "onError": "continueRegularOutput", "alwaysOutputData": True}
    juntar = _code("Juntar estados", JUNTAR, [660, 0], each=False)
    conferir = _pg("Conferir e alertar", CONFERIR, "={{ [JSON.stringify($json.whatsapp)] }}", [880, 0])
    tem = _se("Mandar no webhook?", "={{ !!$env.ALERT_WEBHOOK_URL && ($json.alertas || []).length > 0 }}", [1100, 0])
    hook = {"parameters": {"method": "POST", "url": "={{ $env.ALERT_WEBHOOK_URL }}", "sendBody": True, "specifyBody": "json",
                           "jsonBody": "={{ JSON.stringify({ text: ($json.alertas || []).map(a => a.mensagem).join('\\n'), alertas: $json.alertas }) }}",
                           "options": {"timeout": 10000}},
            "id": _uid("20/webhook"), "name": "Avisar no webhook", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
            "position": [1320, -80], "onError": "continueRegularOutput"}
    nos = [agenda, inst, estado, juntar, conferir, tem, hook]
    d = {"id": ID_20, "name": "20 - Saude do bot", "active": False, "pinData": {}, "nodes": nos, "connections": {},
         "settings": {"executionOrder": "v1", "timezone": "America/Sao_Paulo", "saveManualExecutions": False,
                      "saveDataErrorExecution": "all", "saveDataSuccessfulExecution": "none", "errorWorkflow": ID_00}}
    _ligar(d, "A cada 2 min", "Instâncias ativas")
    _ligar(d, "Instâncias ativas", "Estado do WhatsApp")
    _ligar(d, "Estado do WhatsApp", "Juntar estados")
    _ligar(d, "Juntar estados", "Conferir e alertar")
    _ligar(d, "Conferir e alertar", "Mandar no webhook?")
    _ligar(d, "Mandar no webhook?", "Avisar no webhook", 0)
    return d


if __name__ == "__main__":
    d = fluxo_20()
    caminho = os.path.join(sys.argv[1], "20-saude.json")
    with open(caminho, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=2)
    print("ok 20-saude", len(d["nodes"]), "nos")
