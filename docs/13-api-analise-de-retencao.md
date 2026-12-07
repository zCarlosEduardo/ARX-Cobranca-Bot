# 13. API de análise de retenção: contrato para o sistema de análise

Quando um consultor pede **cancelamento** num grupo, o bot:
1. manda o card ao setor de **Retenção**, ou ao Atendimento se não houver grupo com o papel Retenção;
2. chama esta API com os dados do associado;
3. manda a análise no mesmo grupo, logo depois do card.

Assim o setor decide com tudo em mãos se vale reter ou só cancelar.

## Configuração (no bot)
- **URL:** tela `/configuracao` → Configurações → Integrações → "API de análise de retenção" (`company_config.retention_api_url`, por empresa). Vazio = só o card, sem análise.
- **Token (opcional):** variável `RETENTION_API_TOKEN` no `.env` do servidor. Se existir, vai `Authorization: Bearer <token>`.
- **Grupo de destino:** marque o grupo do setor com o papel **Retenção** na aba Grupos.

## Requisição
`POST <retention_api_url>` com `Content-Type: application/json`. Timeout de 20 s.

```json
{
  "origem": "cobranca-bot",
  "tipo": "cancelamento",
  "empresa":   { "id": 3, "slug": "ancore", "nome": "Ancore" },
  "associado": { "placa": "QWE4R56", "cpf": "12345678909", "cnpj": null },
  "pedido": {
    "id": 123, "codigo": "45",
    "consultor": "Nome do consultor", "grupo": "Nome do grupo",
    "resumo": "Consultor pede cancelamento da placa QWE4R56 porque vendeu o carro.",
    "mensagens": "texto das mensagens do pedido (até 2000 caracteres)"
  }
}
```

A placa, o CPF e o CNPJ são achados nas mensagens do pedido. Pode vir só um deles, ou nenhum: nesse caso use o texto em `mensagens`.

## Resposta esperada
HTTP 2xx com JSON. Todos os campos são opcionais. Os campos conhecidos aparecem primeiro e o resto aparece como "Campo: valor":

```json
{
  "recomendacao": "Tentar reter",
  "pontuacao": 78,
  "resumo": "Associado há 4 anos, 1 atraso no ano, sem sinistro. Perfil bom para retenção.",
  "motivos": ["Tempo de casa alto", "Pagamentos em dia nos últimos 6 meses"],
  "associado": { "nome": "Fulano", "veiculo": "Onix 2019", "mensalidade": "R$ 189,90", "tempo_de_casa": "4 anos" }
}
```

- Sinônimos aceitos:
  - `recomendacao`: `recommendation`, `decisao`, `sugestao`
  - `pontuacao`: `score`, `nota`
  - `resumo`: `summary`, `analise`, `parecer`
  - `motivos`: `reasons`, `fatores`, `pontos`
- Se tudo vier dentro de `data: {...}`, também funciona.
- Um objeto de primeiro nível (como `associado`) vira uma lista "Campo: valor". Aparecem no máximo cerca de 30 linhas.
- Resposta em texto puro também é aceita e vai como está.

**Como aparece no grupo:**
```
Análise de retenção do pedido #45 (placa QWE4R56):
Recomendação: Tentar reter
Pontuação: 78
Associado há 4 anos, 1 atraso no ano, sem sinistro. Perfil bom para retenção.
Motivos:
- Tempo de casa alto
- Pagamentos em dia nos últimos 6 meses
Nome: Fulano
...
```

## Falhas
Erro HTTP, timeout ou API fora do ar:
- o bot tenta de novo a cada minuto por 10 min, contados da criação do pedido;
- depois manda "o sistema de análise não respondeu. Confiram direto nele antes de decidir."

Cada pedido recebe uma análise só.
