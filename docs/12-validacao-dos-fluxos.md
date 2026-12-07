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

## 11. Escala para 100+ grupos no n8n gratuito (07/12/2026)

**Conclusão:** o n8n Community (self-hosted, gratuito) aguenta. O modo fila com workers é gratuito. Nenhum fluxo usa recurso pago: não há `$vars`, external secrets nem log streaming.

- **Volume:** 100 grupos dão cerca de 10 mil mensagens por dia, com pico de cerca de 80 por minuto nos dias 6, 10 e 25.
- **Latência:** a resposta do bot leva de 25 a 70 s.
- **Equipe hoje** (export do grupo de cobrança, ago–nov/2026):
  - primeira resposta: mediana de 1 min;
  - do pedido ao boleto: mediana de 5,6 min e p90 de cerca de 80 min.

Os limites estavam na forma de montar os fluxos, não no plano do n8n. Corrigido:

| Problema | Correção |
|---|---|
| O 02 chamava o 03 por "Executar workflow". No modo fila, o sub-fluxo roda no mesmo worker, então os 40 lotes de uma rodada (com IA e SGA) ficavam num só worker | O 02 publica `{batch_id}` na fila RabbitMQ `lotes`. O novo fluxo **15** consome com `parallelMessages = 30` e chama o 03. Cada lote vira uma execução própria, distribuída entre os workers |
| O 03 chamava o 11 do mesmo jeito | O 03 publica `{ticket_id}` na fila `consultas`. O novo fluxo **16** chama o 11. O poller de 1 min do 11 continua como rede de segurança |
| `fail_batch` nunca era chamado: um lote com erro esperava 10 min pelo `recover_stuck` | O 15 tem saída de erro que chama `fail_batch` e devolve o lote na hora (até 5 tentativas) |
| O limite de 6 envios por rodada não contava as rodadas sobrepostas do 05 (risco de ban) | **0012**: `reserve_outbox(qtd, por_vez, por_minuto)` com trava. Conta as reservadas e as enviadas nos últimos 60 s por número. Configurado por `OUTBOX_PER_ROUND=6` e `OUTBOX_PER_MINUTE=30` |
| Outbox crescia para sempre e as consultas por tipo varriam a tabela | **0012**: índices `ix_outbox_type`, `ix_outbox_sent`, `ix_outbox_reserved` e `ix_outbox_purge`. `purge_old_data(..., p_outbox_days = 30)` apaga o outbox já finalizado |
| O card para a equipe era gravado como `registration_group_notice` | Novo tipo `human_card` (0012). O 05 registra o evento `forwarded` para ele. O 07 escala falhas dele |
| 03, 11, 12, 13 e 14 guardavam toda execução bem-sucedida (prompts e PDFs no banco do n8n) | Agora guardam só as execuções com erro. A decisão de cada lote continua em `batches.decision` |

Tudo é reproduzível com `n8n/tools/ajustes_escala.py`, que também é chamado pelo `padronizar.py`.

**Como ativar:**
1. Aplicar a 0012.
2. Importar 02, 03, 05, 07, 11, 15 e 16.
3. Conferir as credenciais `RabbitMQ account` e `Postgres account` nos fluxos 15 e 16.
4. Ativar o 15 e o 16 **antes** do 02.

As filas `lotes` e `consultas` são criadas pelos próprios nós (duráveis).

**Não mudou:**
- **Binário no banco:** o n8n não aceita `filesystem` no modo fila, e o S3 é pago.
- **Main único:** o failover é Enterprise. Mitigação: `restart: unless-stopped` e alerta de saúde.
- **Polling de 5 s:** com o histórico desligado, o custo é baixo.
- **Fila `entrada` do 01:** usa `executionFinishesSuccessfully`. Em erro o n8n faz `nack` com requeue, então uma mensagem que sempre falha volta para a fila sem parar. Uma fila de dead-letter exige recriar a fila `entrada` como quorum com `delivery-limit`. Fazer junto com o próximo ajuste da Evolution.

**Escala de envio:**
- Com um só número para 100 grupos, 30 mensagens por minuto dá conta de cerca de 15 pedidos por minuto (aviso + resposta).
- Em pico acima disso, as mensagens esperam na fila em vez de arriscar o número.
- Alternativas: desligar o aviso de recebimento (`notice_enabled=false`) quando a resposta sai em menos de 1 min, ou usar mais de um número.

**Cobertura das mensagens reais**, com base no export (3.799 mensagens de quem pede):
- 45% são cortesia ou mídia avulsa.
- Das cerca de 2.100 com conteúdo:
  - ~45% o bot resolve sozinho;
  - ~40% resolve em parte (coleta e passa ao humano);
  - ~15% não trata: pedido antigo, CNPJ, código do dia, outra associação, evento, áudio, imagem ou PDF com conteúdo.

As próximas alavancas estão na Fase B do plano, nesta ordem:
1. Cancelamento de contrato no modelo.
2. Retorno da Innovare.
3. Leitura de imagem, PDF e áudio.
4. Vídeo que chega antes do pedido.
5. Novos temas.
6. Histórico de 90 dias.

**Aplicado no ambiente local em 07/12/2026:**
- 0012 aplicada.
- 02, 03, 05, 07, 11, 15 e 16 importados e publicados.
- n8n e workers recriados com `OUTBOX_PER_*`.
- Teste: `{batch_id: 999999999}` publicado em `lotes` → 15 → 03 com sucesso, ack feito.
- Backup dos fluxos anteriores: exportado antes da importação, fora do repositório.
- Atenção: o nó RabbitMQ só cria a fila com `assertQueue: true` explícito. Sem esse valor ele só confere a fila e falha com `NOT_FOUND`. O `ajustes_escala.py` já grava o valor.
- Observado: as filas `evolution.*` (`messages.upsert`, `send.message`...) acumulam mensagens sem consumidor. O bot lê só a `entrada`. Desligar os eventos que não são usados ou pôr TTL nessas filas.

## 12. Cobertura dos casos que o bot não tratava (07/12/2026)

Decisões do Carlos sobre os ~15% não tratados. Implementado em `n8n/tools/ajustes_cobertura.py` (também chamado pelo `padronizar.py`) e na migração **0013**.

| Caso | Como ficou |
|---|---|
| **Pedido antigo** | O 03 monta um **HISTÓRICO DO ASSOCIADO** com os pedidos dos últimos 90 dias, achados pela placa, CPF ou CNPJ da mensagem (HMAC) ou pela mensagem citada. Traz o que foi pedido, o estado, a última resposta do robô e a da equipe. Com a resposta no histórico, a nova ação `responder` responde (sai pelo caminho da saudação). Sem resposta ou ainda com a equipe, vai para humano no **ticket antigo**, com resumo para a equipe. Sem associado, pede placa, CPF ou CNPJ |
| **CPF x CNPJ** | O CNPJ de 14 dígitos tem regex e dígito verificador próprios, e a máscara `[CNPJ final NN]` não se confunde mais com CPF. O identificador `cnpj` existe no ticket (0013). O 06 consulta o SGA pelo mesmo caminho do CPF (`associado/buscar/{documento}`). **Confirmar com a Hinova que a rota aceita CNPJ** |
| **Código do dia** | Novo fluxo **17**. Lê o site uma vez por dia (confere se a data é a de hoje) e guarda em `daily_codes`. A nova ação `codigo_do_dia` do 03 responde só "O código do dia de hoje é X.", nunca o site. O 11 (revistoria) também passou a usar o 17 |
| **Outra associação** | "esse é da Protegercar" fecha o pedido aberto com `cancelar_pedido` e uma resposta curta. Sem pedido aberto, é ignorado. O bot nunca consulta associado de outra associação. Caso real: linha 4572 do export, em 03/09/2026 |
| **Evento / guincho** | Novo tema `evento` (acidente, roubo, pane, guincho...). O card sai como **URGENTE** no grupo com papel `events` (ou `attendance`, se não houver), com quem pediu, o resumo e as mensagens. A IA responde ao consultor e pede, se faltar, a placa e o local |
| **Áudio e imagem** | Novo fluxo **18**, que roda antes do 03 ler o lote. O áudio é transcrito (`TRANSCRIBE_MODEL`). A imagem é descrita e classificada (`VISION_MODEL`) como revistoria, comprovante, boleto, print ou documento. O texto entendido vai para `messages.text`, então a IA, o card e os resumos enxergam. Foto de revistoria vai para o **sistema terceiro** em `company_config.inspection_vendor_webhook`, por POST com JSON e base64. Sem essa chave, só é classificada. Falha no 18 não trava o lote |

**Testado:**
- Preparar e Validar rodados em Node com entradas simuladas: CNPJ e CPF separados e validados, histórico no prompt, `responder`, `codigo_do_dia`, evento e outra associação.
- SQL do contexto, do card, do 17 e do 18 no Postgres local, com rollback.

**Não testado de ponta a ponta:** transcrição, leitura de imagem e envio ao sistema terceiro. Dependem da chave da OpenAI e dos modelos disponíveis na conta.

**Para ativar:**
1. Aplicar a 0013.
2. Importar 03, 06, 11, 17 e 18. Publicar 17 e 18 antes do 03 e do 11.
3. Se houver, cadastrar o grupo de eventos com papel `events`.
4. Se quiser o sistema de revistoria, gravar a URL em `company_config`:
   ```sql
   INSERT INTO company_config (company_id, key, value) VALUES (<id>, 'inspection_vendor_webhook', '"https://..."');
   ```

### 12.1 Novo contrato vai para a cobrança terceirizada (07/12/2026)
No teste real (ticket 10, ativação da placa de teste), o débito passava de `new_contract_after_days` e a resposta foi "encaminhei seu pedido de ativação à equipe responsável". O certo é ir para a **cobrança terceirizada**.

- **06 · Escolher boleto:** atraso acima do limite de novo contrato devolve `encaminhar_terceirizada` com motivo `novo_contrato`, sem revistoria. Antes devolvia `humano`.
- **11 · Aviso ao grupo da terceirizada:** diz "precisa de NOVO CONTRATO", se o pedido é de ativação ou de boleto e há quantos dias está o débito mais antigo. Não diz que a revistoria foi aprovada.
- **11 · Resposta ao consultor:**
  - A IA explica que o caso exige novo contrato e foi encaminhado à **cobrança terceirizada**, que dará o retorno.
  - Se a IA falhar, entra um texto pronto com o mesmo sentido.
  - Os textos de "encaminhado" e "já encaminhado" passaram a dizer "cobrança terceirizada".
- **Trava e ticket:** vale a mesma trava de 24 h por associado do encaminhamento normal. O ticket fecha como `replied` / `forwarded_outsourced`. Não abre card humano.
- **Correção de passagem:** quando a IA falha num caso humano, o texto pronto do motivo (inativo, sem boleto…) era sobrescrito pelo genérico "Pedido encaminhado à equipe responsável". Agora o texto do motivo vale.

Gerado por `ajustar_06_novo_contrato` e `ajustar_11_novo_contrato` em `ajustes_cobertura.py`. Testado em Node com o pacote simulado (atraso de 150 dias, ativação), incluindo a regressão do encaminhamento normal pós-revistoria. Para ativar, basta importar e publicar o 06 e o 11. Não há migração.

### 12.2 Inadimplente antigo não é mais "ativa amanhã" (07/12/2026)
Teste real com a placa AWT7J84: o bot respondeu "não há boleto em aberto, passa para ativa no dia seguinte", mas o veículo tem um boleto **aberto de 2025**.

**Causa:** a busca de boletos voltava só `boleto_lookback_days` (365 dias, em janelas de 85 dias por causa do limite de 90 dias da API). A API não devolveu nenhum boleto no período, nem pago, e o 06 tratou isso como "sem boleto aberto".

O associado pode ficar inadimplente por anos, quando nunca pagou nem pediu inativação.

**O que mudou no 06:**
- **Busca mais longa para inadimplente:** volta `inadimplente_lookback_days`, que por padrão é 3650 dias (10 anos), em até 43 chamadas ao SGA. O associado ativo continua com 365 dias.
- **Ativação automática** só quando a API devolveu algum boleto no período (pago, cancelado…) e nenhum aberto, ou seja, o débito acabou de ser pago.
- **Inadimplente sem nenhum boleto em 10 anos:** vai para humano (`sem_boleto`, detalhe `sem_historico_boletos`). Não promete ativação.
- **Boleto aberto antigo achado:** com mais de `new_contract_after_days`, vai para a cobrança terceirizada por novo contrato (12.1).

**Custo:** uma consulta de inadimplente faz até 43 chamadas em sequência e pode levar de 15 a 30 s a mais.
- Para reduzir, gravar `inadimplente_lookback_days` menor em `company_config`, por exemplo 1825 dias (5 anos).

Testado em Node:
- boleto aberto de mar/2025 vai para a terceirizada por novo contrato;
- nenhum boleto vai para humano;
- último boleto pago vai para "ativa amanhã".

Importado e publicado no n8n local (06 e 11).

### 12.3 Pedido repetido não vira "cobrança de retorno" (07/12/2026)
**O que aconteceu no teste real (AWT7J84):**
- Às 09:52, a consulta respondeu certo: novo contrato, com o pedido encaminhado à cobrança terceirizada.
- Às 09:53, o consultor repetiu "Manda o boleto do associado AWT7J84". A IA viu o pedido anterior no HISTÓRICO DO ASSOCIADO e o tratou como cobrança de retorno.
- O bot mandou um card para a equipe e respondeu "Já pedi à equipe responsável que verifique o retorno".

**O que mudou:**
- **03 · Validar decisões:**
  - Quando a IA escolhe `humano` num pedido antigo ou já respondido e a mensagem tem um identificador (placa, CPF ou CNPJ) e pede boleto, situação ou ativação, vira `consultar`, com motivo `pedido_repetido`.
  - Mensagens que falam de retorno, demora, novidade, comprovante ou pagamento continuam indo para a equipe.
- **03 · Prompt:** a regra 14 passou a dizer que repetir o pedido é um pedido novo.
- **11 · Resposta:** a nova consulta cai na trava de 24 h e responde "já encaminhado". Com motivo `novo_contrato`, a resposta diz que o caso exige novo contrato e que já foi para a cobrança terceirizada. A IA escreve o texto; se ela falhar, entra um texto pronto com o mesmo sentido.

**Testes em Node:**
- Pedido repetido com placa vira `consultar`.
- "Já tiveram retorno do boleto do …?", pedido sem placa e pedido com ticket aguardando dados continuam como antes.

O 03 e o 11 foram importados e publicados.

### 12.4 Boleto do mês e "já tiveram retorno?" sem resposta (07/12/2026)
**Teste real 1: associado ativo, CPF final 91.** O pedido foi "tem boleto em aberto? se sim me manda".
- **O que o bot respondeu:** "o prazo de emissão do boleto em aberto já venceu", e mandou um card para a equipe.
- **O que havia no SGA:** dois boletos ABERTOS, um de 04/11 (com o prazo de emissão vencido) e o do mês, que vence em 10/12.
- **Causa:** a busca terminava em hoje e não via boleto a vencer. Testei na API: com data final futura, o boleto de 10/12 aparece.
- **Correção (06 · Janelas):** a primeira janela vai até hoje + 45 dias. O ativo recebe o boleto aberto mais novo (o do mês).
- **Correção (06 · Escolher boleto):** para inadimplente, boleto só a vencer não conta como débito. Com algum boleto no histórico e nada vencido, continua "ativa amanhã".

**Teste real 2: "Já tiveram retorno do boleto do AWT7J84?" ficou sem resposta.**
- **Causa:** a IA escolheu `humano` e escreveu a placa na resposta. O 03 descarta resposta com placa ou CPF (`resposta_invalida`) e nada entrava no lugar, então só saiu o card para a equipe.
- **Correção (03 · Validar decisões):** quando a resposta de um `humano` é descartada, entra um texto pronto.
  - Se o pedido antigo foi para a terceirizada (`forwarded_outsourced`): "Esse pedido foi encaminhado à cobrança terceirizada, que dá o retorno. Já pedi à equipe que confira com eles e te atualize."
  - Nos outros casos: "Já pedi à equipe responsável que verifique esse pedido e dê o retorno para você."
- O histórico no prompt agora passa o resultado do ticket para o Validar.

**Testes em Node:**
- Ativo recebe o boleto de 10/12.
- Inadimplente só com boleto a vencer vai para "ativa amanhã".
- "Já tiveram retorno…" recebe o texto da terceirizada.

O 03 e o 06 foram importados e publicados.

### 12.5 Contexto da conversa, código de outro dia, "validar novamente", "próximo" e dúvida (07/12/2026)
Teste real das 10:38 às 10:42. A causa principal era que **a IA não via o que o robô tinha respondido**. Ela recebia só as mensagens da pessoa. Por isso "me manda o próximo", logo depois de "Há mais 1 boleto(s) em aberto. Informe se deseja o próximo.", virou código do dia.

| Caso | Antes | Agora |
|---|---|---|
| **Conversa** | A IA via só as mensagens da pessoa nas últimas 2 h | O 03 · Montar contexto traz a **CONVERSA** desta pessoa com o robô, em ordem, das últimas 2 h, sem o código Pix. O prompt manda ler a última resposta do robô antes de interpretar respostas curtas ("próximo", "e o outro?", "pode mandar", "sim") |
| **"Me manda o próximo"** | Código do dia | Consulta de novo o mesmo associado com `goal: next_slip`. O 06 manda o **segundo boleto aberto mais novo** |
| **Código de ontem ou de amanhã** | Ia para a equipe | Só existe o código de hoje. Resposta: "o dos dias anteriores não vale mais e o de amanhã ainda não foi gerado. O código do dia de hoje é X". Se o código de hoje já saiu no mesmo lote, vai só a explicação. O fluxo 17 já guardava e devolvia só o código do dia atual |
| **"Poderia validar novamente?"** | Virava observação para a equipe | Consulta de novo o associado do pedido citado ou o último que a pessoa consultou, sem perguntar "é o mesmo?" |
| **"Já tiveram retorno?"** de pedido que foi para a terceirizada | Resposta genérica | "Esse pedido foi encaminhado à cobrança terceirizada, que dá o retorno. Já pedi à equipe que confira com eles e te atualize." |
| **Dúvida da IA** | `humano` ("qualquer coisa de que você não tenha certeza") | `pedir_dados` com `faltando: esclarecimento`: uma pergunta curta oferecendo as opções vistas na conversa. `humano` fica só para pedido entendido que depende da equipe. Sem texto da IA, vai "Não entendi bem: pode me dizer o que precisa e de qual associado (placa ou CPF)?" |

Testado em Node com as mensagens reais do teste: as seis decisões e o 06 escolhendo o segundo boleto. O SQL da conversa foi rodado no banco com o lote do "próximo". O 03 e o 06 foram importados e publicados.

**Limite conhecido:** o "próximo" pega o segundo boleto aberto mais novo. Se o link dele já expirou (caso do boleto de 04/11), o 06 continua mandando para a equipe gerar um novo.

### 12.6 Agradecimento recebe resposta (07/12/2026)
Antes, "obrigado" e "valeu" eram ignorados e o consultor ficava sem resposta. Agora, quando o agradecimento vem depois de uma resposta do robô **a essa pessoa**, na última hora, o 03 responde com uma cortesia curta. São três textos, que se alternam:
- "Disponha! Qualquer coisa, estamos à disposição."
- "Por nada! Posso ajudar em algo mais?"
- "Imagina! Se precisar de mais alguma coisa, é só chamar."

**Continua sem resposta:**
- agradecimento entre consultores, quando o robô não respondeu a essa pessoa;
- agradecimento depois de mais de 1 h;
- segundo agradecimento logo depois da cortesia;
- "ok", figurinha e risada.

Testado em Node com oito casos. O 03 foi importado e publicado.

### 12.7 Dois pedidos na mesma mensagem, vários associados e loop de agradecimento (07/12/2026)
- **Dois pedidos na mesma mensagem.** Exemplo: "dados do associado da placa PDF0001, e o código do dia de ontem".
  - Antes, cada mensagem só podia entrar em uma decisão, e a consulta se perdia.
  - Agora a mesma mensagem pode servir a ações diferentes, como consultar e código do dia. Cortesia e ignorar não entram nessa regra.
  - Se a IA devolver só o código, o Validar cria a consulta que faltou, quando a mensagem tem placa, CPF ou CNPJ e pede dados, situação ou boleto.
- **Vários associados na mesma mensagem.** Até 6 associados, cada um vira uma consulta e um ticket próprio. Antes o limite era 3.
- **Loop de agradecimento.** "Somente, obrigado!", "ceto obrigado!" e "Entendi, obrigado de verdade!" escapavam da regra, e a IA respondia sempre.
  - Agora qualquer agradecimento curto, sem pergunta nem pedido, é reconhecido.
  - Se a última resposta do robô já foi uma cortesia ("disponha", "por nada", "à disposição", "algo mais?"), o agradecimento é ignorado.

Testado em Node:
- a mensagem do teste, com três ordens diferentes de resposta da IA;
- 3 e 5 placas;
- os quatro agradecimentos do teste;
- "Bom dia! tudo bem?".

O 03 foi importado e publicado.

## 12.8 Replay do histórico real (300 conversas, modo sombra)

Ferramenta: `n8n/tools/replay_historico.py` (`preparar`, `rodar`, `relatorio`, `limpar`). Os resultados ficam em `.replay/`, que está no `.gitignore` porque contém dados reais.

Como funciona:
- Sorteia conversas do export do WhatsApp (seed 42).
- Injeta essas conversas num grupo sombra próprio, com consultores pseudônimos e tempo comprimido.
- Compara o que o bot faria com o que a equipe fez.
- Nada é enviado, e o `limpar` apaga tudo no final.

Resultado: 300 de 1.232 conversas, 939 mensagens, 469 lotes.

| o bot | conversas |
|---|---|
| encaminhou à equipe com resposta ao consultor | 168 (cancelamento 84, revistoria 46) |
| pediu dados / tirou dúvida | 82 |
| consultaria o SGA (boleto/situação; em sombra o 06 não roda) | 37 |
| ignorou (agradecimento sem contexto, "só um minuto", mensagem apagada) | 7 |
| respondeu direto | 6 |

- **Bug encontrado e corrigido:** todo lote com imagem ou áudio (76 de 469) parava na primeira tentativa e só voltava pelo `recover_stuck`, cerca de 10 min depois.
  - Causa: o fluxo 18 terminava no ramo "falso" de um IF (saída 1). O Executar workflow do 03 repassava o item nessa saída, que não estava ligada a nada.
  - Correção:
    - o 18 ganhou o nó final "Concluir (saída única)";
    - no 03, as duas saídas do 18 seguem para "Carregar lote".
  - Retestado: imagem e áudio concluem na primeira tentativa, em 22–38 s.
- **Tempo:**
  - Com o bug corrigido, a primeira resposta sai em p50 25 s.
  - O p90 de 651 s do replay era todo desse bug.
  - A equipe tem mediana de 1 min para a primeira resposta.
- **Pontos de melhoria vistos:**
  - Cancelamento é 1/3 das conversas e vai 100% para a equipe. O fluxo de cancelamento (checar o modelo e postar na retenção) é a maior alavanca.
  - Pedido de "termo de filiação/adesão" (6 casos) vai para a "equipe responsável". A equipe trata como cadastro, então vale um tema próprio que encaminhe ao cadastro.
  - Em sombra, o caminho de boleto e situação não é exercitado. Para medir esse caminho, rodar o replay com o 06 ligado em um grupo de teste ativo apontando para um destino descartável.

## 12.9 Assistente de dados ("Ari")

Migração `0014_assistente.sql`, fluxo 19 e ajuste no 01. Gerados por `n8n/tools/ajustes_assistente.py`.

- **Quem fala com ele:**
  - Números em `assistant_users`, com escopo `company` (só a própria empresa) ou `all` (todas as empresas ativas).
  - No privado: uma linha em `wa_groups` com kind `direct` e roles `{assistant}`.
  - No grupo: mensagem que começa ou termina com o nome ("Ari, quantos cancelamentos esse mês?"), vinda de alguém autorizado. Ela é marcada como tratada e não vira lote de cobrança.
- **Nome:** `company_config.assistant_name`, padrão "Ari".
- **Como responde:**
  1. A IA escreve um SELECT sobre as views `assist_*` (empresas, grupos, pedidos, mensagens, respostas, revistorias).
  2. `assistant_query()` executa como `assistente_ro`.
  3. Se der erro, a IA corrige uma vez.
  4. A IA redige uma resposta curta.
  5. A resposta sai pela outbox, tipo `assistant_reply`, citando a pergunta.
- **Segurança:**
  - O papel `assistente_ro` é NOLOGIN e só tem SELECT nas views.
  - As views filtram pelo escopo da pessoa.
  - Os textos passam por `mask_pii`.
  - A consulta é recusada quando:
    - não é um único SELECT ou WITH;
    - tem escrita, comentário ou `$`;
    - usa função fora da lista, `pg_*`, `set_config` ou `current_setting`;
    - o EXPLAIN dá custo acima de 5M.
  - O resultado vem com no máximo 200 linhas.
  - Testado: `tickets` direto → permission denied; `enqueue_outbox` → bloqueado; `set_config` → bloqueado; produto cartesiano → "pesada demais"; sem escopo → vazio.
- **Teste ponta a ponta (grupo sombra):** "Ari, quantas solicitações de cancelamento tivemos esse mês na empresa Ancore?" teve como resposta "0 solicitações registradas; 71 mensagens de consultores em grupos sombra citando cancelamento". A outra mensagem do mesmo autor (pedido de boleto) seguiu o fluxo normal.
- O número de teste (participante 1, "Automação - Sistemas Arx") foi autorizado com escopo `all`. As execuções do 19 ficam salvas no n8n para auditoria.

## 12.10 Um número para várias empresas

Migração `0015_numero_compartilhado.sql`. A mudança no 01 é gerada por `ajustes_assistente.py` (`ajustar_01_instancia`).

- `companies.instance` deixou de ser única. Várias empresas, ou todas, podem usar o mesmo número de WhatsApp.
- **Entrada:** o 01 chama `resolve_company_slug(instancia, grupo, alt)`:
  - se só uma empresa usa a instância, é ela;
  - se várias usam, vale a empresa em que o grupo (ou o número 1:1 liberado) está cadastrado;
  - um grupo desconhecido continua sendo descartado.
- **Envio:** nada mudou. Os fluxos leem a instância da empresa do lote ou ticket, que é a mesma instância compartilhada.
- **Regra:** um grupo ou número 1:1 ativo não pode estar em duas empresas do mesmo número. O trigger `trg_wa_groups_unico_por_instancia` bloqueia, senão não daria para saber de quem é a mensagem.
- **Testado** numa transação desfeita no fim, com uma segunda empresa usando a instância "Carlos":
  - o grupo da Ancore resolveu para `ancore`;
  - o grupo da empresa teste resolveu para `teste_compartilhada`;
  - o ingest gravou a mensagem na empresa certa;
  - cadastrar o mesmo grupo na Ancore foi bloqueado.

  O 01 publicado rodou sem erro com a consulta nova.
- **Assistente (Ari):** com escopo `all`, a pessoa enxerga todas as empresas, inclusive as que compartilham o número.

### 12.9.1 Ari para gestores: Hinova ao vivo e código do dia

- **Hinova:** pergunta sobre um associado específico, por placa, CPF ou CNPJ. Exemplo: "Ari, qual a situação da placa X?".
  - O fluxo 19 chama o 06 pelo caminho do boleto, que só lê. Esse caminho traz situação, boletos em aberto, dias de atraso, terceirizada e novo contrato.
  - O resumo vai sem link, Pix ou PDF.
  - A empresa precisa estar no escopo da pessoa.
- **Código do dia:**
  - O fluxo 17 ganhou um gatilho agendado (minuto 5, das 6h às 20h). O código é guardado todo dia, mesmo sem ninguém pedir.
  - A view `assist_codigos_do_dia` (migração 0016) deixa o Ari responder "qual foi o código do dia 05/12?" e conferir se o associado mandou o código certo.
  - O histórico começa em 07/12/2026. Antes disso, o Ari responde que não tem o código.
- **Ajustes feitos nos testes:**
  - O filtro de SQL ignora palavras dentro de apelidos entre aspas ("código do dia" não é o comando DO). `pg_*` e `set_config` continuam barrados em qualquer lugar.
  - O nome do contato não é mais confundido com o nome da empresa.
  - "Todas as empresas" não filtra empresa.
  - As respostas citam a empresa pelo nome.
  - O limite de tokens do plano e da redação subiu.
- **Testado num grupo sombra temporário, já removido:**
  - código de hoje → "LT";
  - "o associado mandou LT hoje, está certo?" → sim;
  - código de 05/12 → não temos;
  - placa AWT7J84 → inadimplente, 665 dias, novo contrato e cobrança terceirizada;
  - cancelamentos em todas as empresas este mês → Ancore, 0 pedidos e 5 mensagens em grupos sombra;
  - boletos respondidos sozinho hoje → 1.
- **Limite conhecido:** se uma mensagem chegar exatamente enquanto o 19 está sendo republicado, ela é perdida ("Workflow is not active"). Isso só acontece em deploy.
- **Privado (corrigido):** no 1:1, o `ingest_message` já grava `handled_at`. O passo "Marcar como do assistente" do 01 só devolvia o id quando `handled_at` era nulo, então o 19 recebia a entrada vazia e parava. Agora ele usa `coalesce(handled_at, now())` e sempre devolve o id. Testado no WhatsApp real (+55 62 9470-5600): a pergunta chegou e a resposta foi enviada 6 s depois.

## 12.11 Monitoramento de saúde e backup diário

**Fluxo 20 - Saúde do bot** (`n8n/tools/fluxo_20_saude.py`, migração 0017). Roda a cada 2 min e confere:

| Verificação | Vira alerta quando |
|---|---|
| WhatsApp de cada instância (`/instance/connectionState`) | estado diferente de `open` ou Evolution sem resposta |
| Lotes | `pending`/`processing` há mais de 5 min |
| Fila de envio | `pending`/`reserved` há mais de 5 min; 3+ falhas na última hora |
| SGA | consulta `querying`/`awaiting_sga` há mais de 15 min |
| Lotes em erro | algum na última hora |
| Backup | último backup falhou ou tem mais de 26 h |
| Código do dia | depois das 8h ainda não foi lido do site |

- O estado fica em `ops_status`. Um problema novo gera **um** alerta; se continuar, um lembrete a cada 60 min; quando resolve, um aviso de "Normalizado".
- Os alertas vão para todos os grupos ativos com papel `alert`, sempre em modo `active`, porque alerta técnico não é sombra.
- Com `ALERT_WEBHOOK_URL` definido (Slack, Teams etc.), os alertas também vão por webhook. É útil quando o próprio WhatsApp caiu.

**Backup** (serviço `backup` no compose, `infra/backup/backup.sh`):
- Roda `pg_dump -Fc` dos bancos do bot, do n8n e da Evolution todo dia às `BACKUP_HOUR` (padrão 3h) e também ao subir, se ainda não houver backup do dia.
- Grava em `infra/data/backups/AAAA-MM-DD/` (fora do git) e guarda `BACKUP_KEEP_DAYS` dias (padrão 14).
- Registra o resultado com `record_backup()`, e o fluxo 20 avisa se falhar ou atrasar.
- Restaurar: `pg_restore -d <banco> --clean --if-exists <dia>/<banco>.dump`.
- Em produção, copie a pasta para fora do servidor (S3/R2 com rclone): um backup no mesmo disco não protege contra a perda do disco.

**Testes (07/12):**
- Backup gerado: `cobranca` 196 KB, `n8n` 45,7 MB, `evolution` 3 MB, registrado em `ops_status`.
- Ciclo abrir → lembrar → normalizar testado em transação desfeita. A falha de backup simulada enfileirou 1 alerta no grupo de alertas; nada foi enviado.
- O fluxo 20 em produção lê "Carlos" = `open` e roda sem erro.

## 12.12 Repasse automático equipe → consultor e termo de filiação

**Repasse** (`n8n/tools/ajustes_repasse.py`, fluxo 04):
- O 04 já ligava ao pedido a resposta da equipe que cita o card ou a mensagem do consultor.
- Agora, se essa resposta foi dada em **outro grupo** (Atendimento, Cadastro, terceirizada, Eventos), o bot a entrega no grupo de origem, citando a mensagem do consultor: "Retorno do setor de Cadastro: …".
- PDF e imagem vão como arquivo, baixados da Evolution. Se o download falhar, vai só o texto, com um aviso.
- O pedido passa a `finished` e fica um `ticket_event` `forwarded`.
- **Não repassa:**
  - confirmações curtas ("ok", "vou ver", "verificando", "pode deixar"…);
  - mensagens que começam com `#interno`;
  - vídeo, áudio e figurinha;
  - respostas dadas no próprio grupo do consultor, que ele já vê.
- Idempotente: chave `relay:<message_id>` no outbox.
- O 05 passou a mandar imagem como imagem (antes tudo ia como documento).

**Termo de filiação** (03): novo tema `termo_filiacao`.
- O card vai para o grupo com papel `registration` (Cadastro), pedindo "respondam ESTA mensagem com o PDF".
- O consultor recebe "Pedido do termo de filiação encaminhado ao Cadastro. Assim que enviarem, eu te repasso aqui."
- Quando o Cadastro responde citando o card, o repasse entrega o PDF no grupo de origem.

**Testes (07/12):**
- Em transação desfeita, com a empresa fictícia 8 em sombra, três respostas do Cadastro: uma real, um "ok" e um `#interno`.
- Só a real foi repassada: outbox `simulated`, citando a mensagem original, e o pedido foi fechado.
- Uma segunda rodada não repetiu.
- O 04 e o 05 publicados rodam sem erro.
- O caminho com PDF real não foi testado no WhatsApp, porque não houve resposta real com arquivo.

## 12.13 Lembrete do card humano (10 e 30 min)

A equipe responde em 1–6 min na mediana; o prazo de 120 min era alto para servir de aviso. A migração 0018 cria `remind_human_cards()`, que o fluxo 07 chama a cada minuto.

**Como funciona:**
- Se o pedido do card continua `awaiting_human` e ninguém respondeu nem repassou nada, o bot manda no grupo do card, citando o card:
  - aos **10 min**: "Lembrete: este pedido está há N min esperando alguém da equipe…";
  - aos **30 min** (3× o tempo): "Ainda sem resposta há N min. O consultor está aguardando…".
- O tempo é configurável por empresa em `company_config.human_card_reminder_min`, com padrão 10.
- Só roda em horário de atendimento (`em_horario_atendimento()`: seg–sex, 8h–18h de Brasília). Um card das 17:55 é lembrado às 8:00 do dia útil seguinte. Feriados ainda não entram, porque não há tabela de feriados.
- Cada nível é enviado uma vez só (chave `human_card_reminder:<ticket>:<nível>`).

**Teste (07/12, transação desfeita, empresa 8 em sombra):**

| Momento | Resultado |
|---|---|
| 5 min | nada |
| 12 min | lembrete 1, depois nada |
| 31 min | lembrete 2 |
| Com resposta da equipe | nada |

O 07 publicado roda sem erro.

## 12.14 Cancelamento com análise de retenção

O contrato da API está em `docs/13-api-analise-de-retencao.md`, para o colega que está construindo o sistema de análise.

**O que mudou** (`n8n/tools/fluxo_21_retencao.py`, migração 0019):
- **03:**
  - O tema da IA agora vira a intenção do pedido: cancelamento → `cancellation`; também vencimento, reembolso, novo contrato e pagamento não baixado. Antes tudo ficava `other`, e o Ari não conseguia contar cancelamentos de verdade.
  - O card de cancelamento vai para o grupo com o novo papel **Retenção** (`retention`); sem ele, para o Atendimento.
- **Fluxo 21** (a cada minuto):
  - Pega os cancelamentos do último dia que já têm card e ainda não têm análise, das empresas com `retention_api_url`.
  - Chama a API e manda a análise no grupo do card (saída `retention_analysis`, chave `retention:<ticket>`).
- **Tela `/configuracao`:** papel "Retenção" na aba Grupos e as chaves "API de análise de retenção" e "Lembrar card sem resposta após".
- **Variável opcional:** `RETENTION_API_TOKEN`.

**Testes (07/12):** empresa fictícia 8, grupos inativos, modo sombra, mock da API no host.
- Com a API respondendo: análise formatada (recomendação, pontuação, resumo, motivos, dados do associado), com placa e CPF extraídos da mensagem e o resumo do card.
- Com a API fora: pedido novo não recebe nada e tenta de novo; pedido com mais de 10 min recebe o aviso "o sistema de análise não respondeu".
- O fluxo 21 rodou sem erro e os dados de teste foram apagados.

## 12.15 Ari: resumo diário, alertas proativos e áudio no privado

Gerado por `n8n/tools/fluxo_22_ari_avisos.py` e `n8n/tools/ajustes_assistente.py`, com a migração 0020.

**Quem recebe:** usuários do assistente (`assistant_users`) ativos, com `notify = true` (padrão) e conversa 1:1 liberada (grupo direto com o papel Assistente). Quem tem escopo "todas" recebe todas as empresas ativas.

**Resumo do dia** (fluxo 22, seg–sex às 18h), uma vez por dia por pessoa:
```
Resumo de hoje (07/12):
*Ancore*: 3 pedido(s); 2 resolvido(s) pelo bot (67%); 0 para a equipe; 0 cancelamento(s). 1ª resposta em 48 s (mediana).
  Assuntos: boleto 2, situação 1.
Sem movimento: …
Quer detalhes? É só me perguntar.
```
O texto é montado em SQL (`assistant_daily_text`), sem IA: sai barato e sem invenção.

**Alertas proativos** (a cada 5 min, só em horário de atendimento):
- pedido esperando a equipe há 30+ min desde o card (uma vez por pedido);
- pico de cancelamentos: 5 ou mais no dia **e** pelo menos o dobro da média diária dos últimos 30 dias (uma vez por dia por empresa).

**Áudio no privado:**
- No 1:1 do assistente, um áudio agora aciona o Ari.
- O 19 baixa o áudio da Evolution, transcreve (`TRANSCRIBE_MODEL`), grava a transcrição em `messages.text`/`media_analysis` e segue como se fosse texto.
- Em grupo continua só texto com o nome "Ari".
- Se a transcrição falhar, a pergunta vira "(áudio que não consegui entender)" e o Ari pede para repetir.

**Testes (07/12):**
- Resumo de hoje: Ancore com 3 pedidos, 2 resolvidos pelo bot, mediana de 48 s. Não duplica no mesmo dia.
- Alertas, em transação desfeita com a empresa 8: card parado há 35 min e 6 cancelamentos geraram os dois alertas, uma vez só.
- Gravação da transcrição: testada em transação desfeita.
- **O caminho completo do áudio (Evolution → transcrição → resposta) ainda não foi testado no WhatsApp real.**
- O fluxo 22 está ativo. O primeiro resumo real sai hoje às 18h para +55 62 9470-5600.

**Tela:** em `/configuracao` → Assistente, cada pessoa autorizada tem a chave "Receber no privado o resumo das 18h e os alertas" e a coluna "Avisos".

## 12.16 Replay com SGA real (grupo sandbox, 07/12)

Foram as mesmas 300 conversas (seed 42), rodando o caminho ativo completo com consulta real ao Hinova, através de um grupo sandbox (migração 0021).
- **Segurança:** 0 envios reais ligados ao replay. Tudo saiu como `simulated`, inclusive os cards que iriam para o grupo 9.
- **Avaliação automática:** ok 257 · revisar 26 · falha 17.
- **1ª resposta:** p50 25 s · p90 33 s.

| Resultado | Conversas |
|---|---|
| humano | 169 (cancelamento 83, revistoria 36) |
| pediu dados | 61 |
| enviou boleto | 27 (16 de 36 pedidos de boleto com identificador) |
| respondeu | 22 |
| pendente no fim da espera | 10 |
| ignorou | 7 |
| terceirizada | 2 |

**Leitura:**
- Com SGA real, boleto e situação resolvem sozinhos na maioria dos casos com identificador.
- O grosso do "humano" continua sendo cancelamento e revistoria. O cancelamento agora vai para o setor de Retenção com a análise (12.14). A revistoria depende da decisão sobre o outro sistema (2.3).
- Os casos "falha" e "revisar" estão em `.replay/casos.csv`, que não vai para o git.
