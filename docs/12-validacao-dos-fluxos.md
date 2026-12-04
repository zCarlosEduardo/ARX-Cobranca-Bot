# 12 · Validação dos fluxos n8n e melhorias

Validação estática (leitura dos JSONs e cruzamento com o banco). **Nenhum workflow foi importado ou executado no n8n ainda.**

## 1. Schema encontrado e aplicado

- O schema está na branch `origin/feat/db-schema-en-multitenant` deste repo (migrações 0001–0008, glossário e teste). Já está no disco em `infra/postgres/migrations/`.
- A pasta antiga `D:\Users\joao.gabriel\Documents\dump-bot\schema.sql` é de **outra geração** (tabelas em português, de 17/11). Não serve para os fluxos atuais.
- Aplicado no Postgres local: 20 tabelas, 63 funções, `test_en.sql` passou. Todas as tabelas e funções de negócio que os 12 workflows citam existem.
- Criadas por mim: `0009` (três funções que os fluxos 07 e 11 chamavam e não existiam: `log_ticket_event`, `purge_message_text`, `purge_lookup_values`) e `0010` (papel `attendance`, ver abaixo).
- `infra/postgres/seed_dev_ancore.sql` cria a empresa Ancore e a configuração inicial. Ainda faltam token do SGA e grupos reais.
- Há 4 dumps do ARX-Hub e do banco central em `D:\Users\joao.gabriel\backups-arx`, mas nada do bot de cobrança.

## 2. Problemas encontrados

| # | Gravidade | Problema | Ação |
|---|---|---|---|
| 1 | Alta | O fluxo 13 e o ramo de encaminhamento do 03 buscam grupo com papel `attendance`, mas o CHECK do banco não aceitava. O aviso de revistoria nunca sairia | Corrigido na 0010 |
| 2 | Alta | Os fluxos 07 e 11 chamam 3 funções que não existiam. O 07 falharia toda noite | Corrigido na 0009 |
| 3 | Alta | Nenhum workflow tem `errorWorkflow`. O 00 existe, mas não é acionado | Definir em cada um ao importar |
| 4 | Alta | 6 nós "Executar workflow" têm o ID do n8n antigo gravado (`6hOucABpjnL5GRCZ` etc.). Em n8n novo, quebram. No 07 ainda há o texto `CONFIGURAR_ID_FLUXO_13` | Reapontar após importar (ordem na seção 5) |
| 5 | Média | Há versões diferentes do mesmo fluxo: `WorkFlow` (03/12) tem o 03 "v4" e o 06 "v4d" com conteúdo diferente do `Update` (25/11), que tem o 03 "v4d" e o 06 "v4e" | Definir qual vale. Por data, o `WorkFlow` é o mais recente, mas o 06 v4e é uma versão posterior. Preciso diffar com você |
| 6 | Média | O 06 usa terceirizada = 30 dias e novo contrato = 120 por padrão. A regra oficial agora é **60 dias** para a Innovare | Seed da Ancore corrigido para 60 |
| 7 | Média | Áudio e imagem vão direto para humano ("por enquanto") | Ver seção 4 |
| 8 | Média | Token do SGA no n8n: o 06 já não salva execução, mas os outros fluxos que passam o token precisam da mesma configuração | Revisar `saveData*` ao importar |
| 9 | Baixa | Polling de 5 e 10 s (~40 mil execuções por dia) | Ver seção 4 |

## 3. Fluxos que faltam

| Fluxo | Por quê | Origem no grupo |
|---|---|---|
| **A. Escalonamento com resumo** | Quando o bot não entende, posta no grupo interno um card (quem pediu, associado, o que falta, mensagens-chave) e responde ao consultor "estou verificando". Hoje existe `humano`, mas sem resumo nem aviso | Pedido seu |
| **B. Retorno da Innovare** | O bot hoje só avisa a terceirizada. Falta ler a resposta dela no grupo `outsourced` ("segue boleto atualizado") e encaminhar ao consultor que pediu. O ciclo fecha o ticket. Fluxo oficial: verificar 60 dias → encaminhar → receber boleto atualizado → enviar ao associado | Texto da Innovare |
| **C. `cancelar_pedido`** | Cancelar pedido em aberto ≠ cancelar contrato | Diagnóstico de contexto |
| **D. Cancelamento de contrato** | Reconhecer o "Modelo para Solicitação de Cancelamento", validar campos (associado, CPF, placa, contato, motivo), encaminhar ao grupo de retenção e responder "iremos entrar em contato". Avisar o que falta se o modelo vier incompleto | 125 ocorrências no export |
| **E. Alteração de vencimento** | Reconhecer o modelo, lembrar da regra (só efetiva com débito vigente quitado, rateio proporcional) e encaminhar. O 12 já cuida de cadastro, mas a aplicação no SGA não está implementada | 18 no export |
| **F. Comprovante de pagamento** | Hoje cai em `ignorar` ou humano. Deveria anexar ao ticket e encaminhar para baixa | 62 no export |
| **G. Painel/relatório diário** | Quantos pedidos, quanto em modo sombra x ativo, tempo de resposta, taxa de humano. Já existe o scaffold Next.js | Melhoria |

## 4. Otimizações recomendadas

1. **Trocar polling por gatilho.** Em vez de rodar o 02 a cada 5 s e o 05 a cada 5 s mesmo sem trabalho, use `LISTEN/NOTIFY` do Postgres, ou um cron de 15 a 30 s com checagem barata antes do SQL pesado. Reduz muito as execuções.
2. **Executar só o necessário.** Ligar "salvar execução" apenas em caso de erro. Isso corta o banco do n8n e remove o token do SGA das execuções.
3. **Contexto por grupo** (já descrito): quadro de pedidos abertos + linha do tempo de 30–50 eventos. O limite de contexto já subiu para 20 mil caracteres.
4. **Regra antes da IA.** Padrões do grupo que dispensam IA: modelo de cancelamento, modelo de vencimento, CPF/placa isolado, "bom dia", comprovante. Isso reduz custo, latência e erro.
5. **Cache de consulta ao SGA** por CPF/placa por poucos minutos, já existe `lookup_memory_min`. Conferir se os fluxos usam.
6. **Dead-letter na fila `entrada`** com limite de entregas, como o README já pedia.
7. **Mídia para a IA:** vídeo e imagem de revistoria não precisam ser lidos pela IA, só ligados ao ticket. Já documentos e prints de comprovante poderiam passar por leitura de imagem.
8. **Retentativa** no envio (05) e no download de mídia.
9. **Testes automatizados:** mover os 10 casos do playbook para um script que reenvia mensagens gravadas e compara a decisão.

## 5. Ordem de importação e ativação

1. Criar as credenciais no n8n (nomes exatos, ver `docs/11`).
2. Importar 13, 12, 06, 11, 14, 03, 05, 04, 07, 02, 01 e 00 (sub-fluxos primeiro).
3. Reapontar os 6 "Executar workflow" para os novos IDs e trocar `CONFIGURAR_ID_FLUXO_13`.
4. Definir `errorWorkflow` = 00 em todos.
5. Ativar nesta ordem: 00, 12, 06, 11, 03, 05, 04, 07, 14, 01, por último 02.
6. Cadastrar grupos em `wa_groups`, **todos em `mode = 'shadow'`**.

## 6. Aplicado em 04/12/2026

Base: pasta `WorkFlow` (a que estava rodando). Script reproduzível: `n8n/tools/padronizar.py`. Saída: `n8n/workflows/` (12 JSONs, sem credenciais).

- **Padrão:** nomes `NN - Nome` sem sufixo de versão, `pinData` vazio, fuso `America/Sao_Paulo`.
- **Erros:** todos (menos o 00) apontam para o 00 como `errorWorkflow`. Execuções com erro sempre guardadas.
- **Histórico:** 01, 02, 04, 05, 06 e 07 não guardam execução bem-sucedida (polling e token do SGA).
- **03, contexto por grupo:** o pedido aberto agora vale para **qualquer pessoa do grupo** (antes, só do mesmo remetente). Entram também os pedidos tratados nas últimas 4 h, com quem pediu. Trechos de 200 → 500 caracteres, resumos de 700 → 1.500, limite de contexto 4.500 → 20.000. O prompt agora explica que o atendimento é um grupo.
- **03, `cancelar_pedido`:** nova ação, nó novo "Gravar: cancelar pedido" e regra de validação (só cancela pedido aberto do mesmo grupo; senão vai para humano). `cancelamento` de contrato continua sendo humano.
- **Testado no banco** (dados sintéticos, com rollback): a Bruno enxerga o pedido aberto da Ana, cancela, o ticket vai para `cancelled` com evento e depois aparece como tratado. O JavaScript dos nós alterados passa na checagem de sintaxe.
- **Importado no n8n** com credenciais criadas (Postgres como `bot_app`, RabbitMQ, Evolution, S3) e os 12 publicados. 01 consome a fila `entrada`; 02, 04 e 05 rodam sem erro.
- **Regras:** terceirizada 60 dias (Innovare) e novo contrato 90 dias, em `company_config` da Ancore.

### Ainda não feito
- **Chave da OpenAI:** as credenciais `API GPT Jorge` e `API Jorge` têm o texto `TROCAR-PELA-CHAVE-OPENAI`. Sem a chave, a IA falha e todo lote cai em humano.
- **Token do SGA** em `company_sga` e **grupos** em `wa_groups` (todos `shadow`).
- **Fluxos novos** (escalonamento com resumo, retorno da Innovare, cancelamento de contrato, vencimento, comprovante): ainda não construídos.
- **Polling:** mantive os intervalos de 5 e 10 s. Trocar por gatilho exige testar com tráfego real.
- **Testes com mensagens reais:** só depois de conectar a Evolution.

## 7. Conversa natural, grupos de teste e card de escalonamento (04/12/2026)

- **Grupos Ancore (teste), todos `active`:** `...969561` solicitações (`support`), `...018385` alerta de erros (`alert`), `...686388` encaminhamentos (`registration`, `outsourced`, `attendance`). Instância da Evolution: `Carlos`. Seed em `infra/postgres/seed_dev_grupos_ancore.sql`.
- **Prompt do 03** (`n8n/prompts/03-persona.txt` e `03-exemplos.txt`): persona de atendente de cobrança que conversa como colega, com o nome da associação vindo do banco (`companies.name`) e instruções próprias por associação em `company_config.bot_instructions`. 12 situações reais do grupo, anonimizadas, servem de referência de entendimento e de tom. Não há mais textos prontos: o texto fixo só entra se a IA falhar.
- **Prompt do 11** (respostas de boleto, situação, revistoria, encaminhamento): mesmo tom, chama o consultor pelo nome e explica o motivo do encaminhamento com palavras próprias. O código do dia continua obrigatório na mensagem de revistoria.
- **Card para a equipe:** quando o bot não resolve, posta no grupo `attendance` o resumo (quem pediu, o que, mensagens originais) e responde ao consultor que está verificando. Existe no 03 e no 11.
- **Segredos:** `SGA_TOKEN` e `OPENAI_API_KEY` vão no `.env`; os scripts `infra/postgres/set_sga_token.sh` e `n8n/tools/set_openai_key.sh` os gravam cifrados/no n8n.

## 8. Modo fila, envio ordenado e correção do "pedido repetido" (04/12/2026)

- **Modo fila:** n8n principal (gatilhos e editor) + `n8n-worker` (2 réplicas × 15 execuções). Escalar com `N_WORKERS` e `N_WORKER_CONCURRENCY`. Postgres com 300 conexões. Reserva de 40 lotes e 40 envios por rodada.
- **Migração 0011:** `reserve_outbox` envia no máximo uma mensagem por grupo por vez (ordem preservada com vários workers) e no máximo 6 por número de WhatsApp por rodada.
- **Bug "pediu de novo o que já tinha":** a IA repetia o `faltava` antigo do ticket (ex.: placa e e-mail) mesmo com a placa já enviada. Agora o código calcula **o que já foi informado e o que ainda falta** (placa/CPF, e-mail, telefone), mostra isso à IA no pedido aberto e, depois, confere a resposta: se ela pedir de novo um dado que já chegou, a resposta é corrigida para pedir só o que falta; se nada falta, o pedido vira `abrir_cadastro`.

## 9. Tempo, fechamento de tickets e contexto por pessoa (04/12/2026)

- **Faixas de idade da consulta anterior (03):** até `lookup_same_min` (10 min) usa o associado anterior direto; até `lookup_ask_min` (60) pergunta se é o mesmo ou outro, citando o primeiro nome; acima disso pede placa ou CPF. Nome, placa ou CPF na mensagem ignoram a faixa. Há conferência em código depois da IA.
- **Fechamento (07):** `replied` vira `finished` após `ticket_close_min` (30); `awaiting_inspection` expira após `inspection_expire_hours` (24).
- **Associado padrão da pessoa:** se a mesma pessoa consultou um associado há menos de 10 min e diz "ele", "quero ativar ele", o bot usa esse associado, mesmo que outra pessoa tenha consultado outro no grupo (antes a regra de "2 ou mais associados" disparava e ele perguntava). Rede de segurança em código (pronome + padrão recente + sem placa/CPF/e-mail).
- **Dois associados na mesma mensagem:** o nome só vale para a placa/CPF escrito junto dele. Se vier "boleto da placa X e a situação do Fulano", consulta a placa X sem o nome e pede placa/CPF do Fulano em um segundo pedido (antes o nome era colado na placa e o SGA respondia "dados não conferem"). Código em `n8n/tools/ajustes_pessoa.py`.

## 10. Regra de inadimplência por empresa (04/12/2026)

Configuráveis em `company_config`; sem a chave vale o comportamento anterior. Ancore liga as duas (`seed_dev_ancore.sql`).

| Chave | Efeito quando `true` |
|---|---|
| `outsourcing_after_inspection` | Inadimplente com boleto em aberto faz a **revistoria primeiro**. O aviso à terceirizada (acima de `outsourcing_after_days`) só sai depois da revistoria aprovada. Até o limite, após aprovada, o boleto é enviado ao consultor |
| `auto_activate_no_open_boleto` | Inadimplente **sem nenhum boleto em aberto** não pede revistoria: o bot informa que passa automaticamente para ativo no dia seguinte |

- **Aprovação:** o poller do 11 (agora a cada 1 min) retoma o ticket `awaiting_inspection` quando alguma `inspections.status = 'approved'` e refaz a consulta com `goal = after_inspection`. Quem marca `approved` hoje é o painel ou o banco; o bot ainda não lê "aprovada" no WhatsApp.
- Se a busca de boletos falhar, a regra do "sem boleto" não é aplicada (cai no fluxo anterior).
