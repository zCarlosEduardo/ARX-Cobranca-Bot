"""07: lembrete do card humano (remind_human_cards, migração 0018) a cada minuto.
Uso: python n8n/tools/ajustes_lembrete.py n8n/workflows
"""
import json, os, sys

sys.path.insert(0, os.path.dirname(__file__))
from ajustes_cobertura import _nos, _pg  # noqa: E402


def ajustar_07(d):
    nos = _nos(d)
    if "Lembrar cards sem resposta" in nos:
        return
    x, y = nos["Recuperar lotes e saídas travados"]["position"]
    d["nodes"].append(_pg("Lembrar cards sem resposta", "SELECT remind_human_cards() AS lembretes;", None, [x, y + 160]))
    d["connections"]["A cada minuto"]["main"][0].append({"node": "Lembrar cards sem resposta", "type": "main", "index": 0})


if __name__ == "__main__":
    caminho = os.path.join(sys.argv[1], "07-manutencao.json")
    d = json.load(open(caminho, encoding="utf-8"))
    antes = json.dumps(d, sort_keys=True)
    ajustar_07(d)
    if json.dumps(d, sort_keys=True) != antes:
        with open(caminho, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=2)
        print("ajustado 07-manutencao.json")
