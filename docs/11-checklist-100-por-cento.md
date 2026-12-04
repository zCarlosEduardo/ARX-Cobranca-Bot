# 11 · Checklist para ficar 100% funcionando

Estado em 04/12/2026. Legenda: ✅ feito · 🟡 você valida/informa · 🔴 bloqueia · ⬜ falta fazer.

## A. Infraestrutura local (Docker)

| | Item | Situação |
|---|---|---|
| ✅ | Postgres, Redis, RabbitMQ, storage (rustfs), Evolution API e n8n no ar (`infra/compose.dev.yml`) | n8n `:5678`, Evolution `:8080`, RabbitMQ `:15672`, storage `:9001` |
| ✅ | `.env` criado com senhas e chaves geradas (fora do git) | Suas senhas estão lá |
| ✅ | Bug corrigido: `init.sh` com CRLF não criava os bancos `cobranca` e `n8n`. Agora é LF e `.gitattributes` trava isso | |
| ✅ | Fila `entrada` criada no RabbitMQ e ligada à exchange `evolution` (messages.upsert/update, send.message, connection.update, group.participants.update) | O workflow 01 usa `assertQueue:false`, então ela precisa existir antes |
| ✅ | Variáveis dos workflows no n8n (`SGA_CHAVE_MESTRA`, `IDENTIFIER_HMAC_KEY`, `CTX_MAX_CHARS=20000`, etc.) e `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` | Sem isso o n8n bloqueia `$env` nos nós |
| ⬜ | Subir o bucket `midias` (o `storage-init` cria) e conferir permissão | Testar upload no 13 |

## B. Banco do bot 🔴 (maior bloqueio)

O Postgres `cobranca` está **vazio**. Nenhum SQL das tabelas e funções que os workflows usam existe no repo nem na pasta `Cobrança`. Os fluxos dependem de:

- **Tabelas (17):** messages, batches, tickets, ticket_messages, ticket_events, ticket_suggestions, outbox, inspections, wa_groups, companies, company_config, company_sga, participants, routing_rules, e as de resumo.
- **Funções (14):** ingest_message, close_batches, reserve_batches, complete_batch, get_context, reserve_outbox, mark_outbox_sent, fail_outbox, recover_stuck, purge_old_data, log_ticket_event, summaries_due, summary_input, save_summary, inspections_due_for_purge, inspections_mark_purged.

**Preciso de você:** rodar no ambiente onde isso hoje funciona:

```
pg_dump -s --no-owner -d <banco_do_bot> > schema.sql
```

Mande o `schema.sql` (só estrutura, sem dados). Eu o coloco em `infra/postgres/` e ele passa a ser criado na subida. Sem ele, reescrever as funções do zero não seria "fiel". Se o schema não existir mais em lugar nenhum, aí reescrevo a partir dos workflows e você confere.

Também: a extensão `pgcrypto` (usada em `pgp_sym_decrypt`) precisa estar criada no banco.

## C. n8n (configuração rápida, ~15 min)

1. Abrir `http://localhost:5678`, criar o dono da instância.
2. Criar as credenciais com **estes nomes exatos** (os JSONs apontam por nome):
   - `Postgres account` → host `postgres`, db `cobranca`
   - `RabbitMQ account` → host `rabbitmq`, usuário e senha do `.env`
   - `Evolution apikey` (Header Auth) → header `apikey`, valor `EVOLUTION_API_KEY`
   - `API GPT Jorge` (Bearer) e `API Jorge` (OpenAI) → 🟡 chave da OpenAI. Os docs falam em Claude; o fluxo usa OpenAI `gpt-6-luna`. Decidir qual fica.
   - `S3 account` → endpoint `http://storage:9000`, chaves `MINIO_*`, bucket `midias`, path-style ligado
3. Importar os 12 workflows (00 a 14) e ligar **o 00 como `errorWorkflow` de todos** (hoje nenhum aponta para ele).
4. Ativar na ordem: 00 → 01 → 02 → 03/06/11/12/13 (chamados) → 05 → 04 → 14 → 07.

## D. WhatsApp (Evolution)

- ⬜ Criar uma instância por empresa e ler o QR (você faz, precisa do celular).
- ⬜ Cadastrar cada grupo em `wa_groups` (JID, empresa, tipo) e a empresa em `companies` + `company_config` + `company_sga`.
- 🟡 **Onde sobem os cards/escalonamentos?** Preciso do JID do grupo interno (`grupo_supervisao_jid` está `null` em `empresas/ancore.json`). É para lá que vai o resumo do que o bot não entendeu.
- ⬜ Webhook de qualquer evento só vai pelo RabbitMQ; conferir no painel `15672` que `entrada` recebe mensagens.

## E. SGA (Hinova)

- 🟡 Token por empresa, guardado cifrado com `pgp_sym_encrypt(token, SGA_CHAVE_MESTRA)` em `company_sga`.
- ⬜ Testar `api.hinova.com.br` com um associado real em modo sombra.

## F. Regras de negócio que você citou

| Regra | Hoje no código | O que fazer |
|---|---|---|
| Atraso longo → **novo contrato** + reencaminhar à terceirizada | `ancore.json`: terceirizada após **60 dias**, novo contrato após **6 meses** de inadimplência | 🟡 Você confirma o número (90?). Eu ajusto a config, não o código |
| Atraso menor → só **revistoria** | R7: atraso de 6 a 59 dias | 🟡 Confirmar se, após a revistoria, o SGA gera boleto novo ou libera o antigo. Dá para olhar nas mensagens do grupo ("atualizado hoje com o procedimento de revistoria", seguido do boleto) |
| Bot decide quase tudo sozinho | `humano` é o padrão na dúvida | ⬜ Reduzir `humano` ao que o bot realmente não sabe |
| Quando não entende: passar a um grupo com resumo e avisar o consultor | Existe `humano`, mas sem aviso ao consultor nem resumo | ⬜ Novo nó no 03/05: posta no grupo interno um card (quem pediu, associado, o que falta, mensagens-chave) e responde ao consultor "estou verificando" |

> Regra de segurança que sugiro manter: o bot só envia boleto se o associado for identificado por CPF/placa/nome completo **e** a decisão vier da regra (R6), nunca só da IA.

## G. Edições nos workflows (a fazer, em cópias)

1. **03 · Montar contexto:** remover o filtro `participant_id` em `open_t`; trazer pedidos abertos do **grupo** com quem pediu, estado e o que falta; incluir os tratados nas últimas 2–4 h.
2. **03 · Preparar prompt:** quadro de pedidos no início; subir `CTX_MAX_CHARS` (já feito no compose); trechos de 200 → 600 caracteres; trocar "últimas mensagens de UMA pessoa" por "conversa do grupo".
3. **03 · Ações:** criar `cancelar_pedido` (ticket → `cancelled`). `humano` + `cancelamento` fica como cancelamento de contrato. Complemento vale para pedido de outro consultor.
4. **03 · Validar decisões** (12 mil caracteres, ainda não li): confirmar que não recusa `ticket_id` de outra pessoa do mesmo grupo.
5. **03 · Prompt:** incluir os textos padrão do `docs/10-playbook-do-grupo.md` e os 10 casos de teste.
6. **Mídia:** hoje a IA vê `[image sem texto]`. Ligar o 13 (revistoria) ao ticket em aberto e, se possível, passar imagem/legenda para a IA.
7. **Card de escalonamento** (seção F, última linha) no 03 e no 05.
8. **12 · Alteração de cadastro:** a aplicação no SGA ainda não está implementada.
9. **Segurança:** o token do SGA aparece em claro nas execuções (ligar "não salvar dados" nos nós de chamada ou mascarar). Retentativa no envio (05) e no download de mídia.
10. **Polling:** 5 e 10 s geram ~40 mil execuções/dia; aceitável para teste, ajustar depois.

## H. Teste antes de ligar de verdade

1. **Modo sombra:** o bot lê e decide, mas não envia (a flag existe no `company_config`).
2. Rodar os 10 casos do playbook e conferir cada decisão.
3. Só depois liberar por empresa, começando pela Ancore.

## I. Repositório

- ⬜ O repo é um scaffold Next.js/Drizzle e os docs descrevem uma arquitetura diferente da real. Decidir: atualizar os docs 00–09 para o que roda (n8n + Postgres) ou manter como visão futura.
- ⬜ Versionar `n8n/workflows/` (JSON sem credenciais) e `infra/postgres/schema.sql`.
