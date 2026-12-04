# 10 · Playbook do grupo "MATRIZ - BOLETOS/CANCELAMENTOS"

Fonte: export do WhatsApp de 03/08/2026 a 13/11/2026 (~7.100 mensagens, 3.450 delas da equipe).
Objetivo: dizer ao bot o que realmente acontece no grupo, para ele ler o contexto como a equipe lê.

## 1. Quem fala no grupo

| Papel | Quem (no export) | O que faz |
|---|---|---|
| Consultor / associação | números `+55...`, Deyvide, Fabiano | Pede boleto, situação, cancelamento, troca de data/placa |
| Cobrança (1º atendimento) | Ana Lara, Alayne, Anna Clara | Acha o associado, manda boleto, informa débito, marca o setor certo |
| Cancelamento / retenção | Samara, Monike | Só entra quando marcada (@) |
| Terceirizada | Innovare (PIX / boleto) | Gera o valor atualizado de débito antigo |

**Regra de ouro:** o consultor quase nunca escreve a frase completa. Ele manda placa, CPF, vídeo ou encaminha um texto, e o pedido real vem em outra mensagem, às vezes minutos depois e às vezes de outra pessoa. O bot deve juntar essas peças por **associado** (CPF, placa ou nome), não por **remetente**.

## 2. Tipos de pedido (intenções)

| Intenção | Como chega | Resposta da equipe |
|---|---|---|
| `boleto` | "Boleto por favor", "Atualiza o boleto", "Solicitação de boleto!! Nome, CPF", CPF/placa solto com vídeo | "Um instante por gentileza" e depois o PDF com nome do associado. Boleto novo: pagar só após 30 ou 90 min (registro bancário) |
| `situacao` | "Qual a situação desse veículo", "Por gentileza verificar a situação desse associado", "Vê o valor do débito" | Texto padrão de situação (seção 3) |
| `cancelamento_contrato` | "Modelo para Solicitação de Cancelamento" (Associado, CPF, Placa, Contato, Motivo, Associação) | Cobrança marca `@Samara`. Samara: "iremos entrar em contato" |
| `troca_placa` | "veículo vendido, dá para trocar a placa?" | Pode ser feita. Cancelar com fidelidade restante gera multa |
| `alterar_vencimento` | Modelo "DATA VENCIMENTO ORIGINAL / DESEJADA" | Só é efetivada com o débito vigente quitado. Gera rateio proporcional |
| `comprovante` | PDF/imagem de comprovante + "Pago" | "Agradecemos o envio", confere e baixa |
| `revistoria` | Vídeo (muitas vezes encaminhado) | Confere, às vezes pede refazer (vidro aberto, foto tampada, código do dia) |
| `conversa` | "Bom dia", "Obrigado", "Ok", "Mensagem apagada" | Nada a fazer |
| `contestacao` | "Cliente alega estar em dia", "valor errado" | Humano |

## 3. Texto padrão de situação (inadimplência)

A equipe responde sempre num dos formatos abaixo. O bot deve usar o mesmo.

- **Revistoria:** `NOME - CPF - PLACA` + "Associado inadimplente, devido ao débito DD/MM, necessário procedimento de revistoria."
- **Novo contrato:** `NOME - CPF - PLACA` + "Associado inadimplente, devido ao débito DD/MM/AA (verificando valor com a terceirizada), necessário novo contrato." Depois: "Valor atualizado hoje R$ X".
- Associado com duas placas: uma linha por placa.
- Depois da revistoria enviada: "atualizado hoje com o procedimento de revistoria. Segue anexo." (boleto liberado).

### Regra de decisão: revistoria x novo contrato

| Situação | Procedimento |
|---|---|
| Atraso de poucos meses (débito recente, mesmo ano) | **Revistoria** |
| Débito antigo (meses/anos, ex.: 27/12/23, 25/11/25) | **Novo contrato**, valor via terceirizada |
| Pagou sem enviar revistoria e está "SUSPENSO TERCEIRIZADA" | Precisa enviar a revistoria (ou o cancelamento) |

> **A confirmar com a Ana Lara:** o corte exato (em dias/meses) entre revistoria e novo contrato. No export aparecem revistoria para débitos de 10/07, 25/06, 10/08 e 27/05/26, e novo contrato para 12/01/26, 10/12/25 e 26/01/26. Sugestão: o bot **não decide** isso sozinho; ele puxa o débito do SGA, aplica a regra que a equipe confirmar e, na dúvida, manda para humano.

## 4. O que o bot deve entender de contexto (casos reais)

1. **Pedido em duas partes.** "Bom dia, enviou o boleto por gentileza desse" + "Dessa associada" + CPF encaminhado. É um pedido só.
2. **Identificador sem verbo.** Placa ou CPF isolado, com ou sem vídeo, no grupo de boletos = pedido de boleto/situação.
3. **Bot pergunta, outra pessoa responde.** O bot pede CPF ou nome, e quem responde pode ser outro consultor ("só um min", "é esse aqui"). A resposta vale para o pedido em aberto **daquele grupo**, não só daquela pessoa.
4. **Cancelar o pedido x cancelar o contrato.** "Cancela, já resolvi" / "pode ignorar" = cancelar o pedido em aberto. "Modelo para Solicitação de Cancelamento" = cancelamento de contrato (setor Samara). São duas ações diferentes.
5. **Cancelamento com pendência.** Associado pediu cancelar mas tem boleto aberto: precisa pagar o débito de cancelamento. O boleto de cancelamento é diferente do de novo contrato ("o valor se refere a novo contrato; para cancelamento está correto").
6. **Marcação (@).** Mensagem com @Samara ou @Anna Clara é encaminhamento para humano. O bot não responde nem tenta resolver.
7. **Mensagens encaminhadas** (`[Encaminhada]`) costumam ser o dado do associado, não a fala do consultor.
8. **Mídia.** Vídeo e imagem sem texto: guardar e ligar ao pedido em aberto. Não classificar sozinho.
9. **Mensagem apagada:** ignorar, mas não encerrar o pedido.
10. **Cumprimento + pedido na mesma pessoa** ("Boa tarde" e minutos depois o CPF): ligar os dois.

## 5. O que o bot NÃO deve fazer

- Responder a conversa entre humanos (Fabiano discutindo regra de vidro com a Monike, por exemplo).
- Decidir contestação ("fraude", "alega estar em dia", "valor errado"), exceção de revistoria ou fidelidade. Vai para humano.
- Prometer prazo de cancelamento. Quem fala isso é Samara/retenção.
- Enviar boleto sem identificar o associado (CPF, placa ou nome completo) e sem conferir o dono do pedido.

## 6. Regras de contexto para o prompt

- Montar o contexto **por grupo**, com o quadro "pedidos abertos" (quem pediu, associado, o que falta, estado).
- Linha do tempo das últimas 30–50 mensagens com autor, papel (consultor, cobrança, retenção) e ticket.
- Cada mensagem nova é avaliada em relação ao quadro: complemento de pedido existente, novo pedido, cancelamento do pedido, ou conversa.
- Ações previstas: `boleto`, `situacao`, `pedir_dados`, `complemento`, `cancelar_pedido`, `humano`, `revistoria`, `ignorar`.
- `cancelar_pedido` (muda o ticket para `cancelled`) é diferente de `humano` com motivo `cancelamento` (contrato).

## 7. Revistoria (decisão em aberto)

Ainda não decidido se a revistoria será gravada no banco do bot ou num sistema externo. Independente disso, o bot precisa:

1. Registrar **tudo** que chega no grupo (texto, mídia, encaminhadas, marcações) com autor, hora e ticket.
2. Saber se aquele associado está com revistoria pendente, enviada ou aprovada.
3. Reagir a "vídeo + CPF/placa" como revistoria recebida, ligada ao débito citado.
4. Avisar a equipe quando a revistoria foi recusada e o motivo (vidro aberto, foto tampada, sem código do dia).

## 8. Casos de teste para o modo sombra (tirados do export)

| # | Sequência | Esperado |
|---|---|---|
| 1 | A: "Bom dia enviou o boleto desse" → A: "Dessa associada" → A: CPF | Um pedido de boleto, só pedir dado se faltar |
| 2 | A: placa + "qual a situação" → bot: "CPF ou nome?" → A: "só um min" | Esperar, não abrir novo ticket |
| 3 | A: "boleto do fulano" → bot pergunta placa → B: "é o CPF 123..." | Complemento ao ticket de A |
| 4 | A: "boleto do fulano" → bot pergunta placa → B: "cancela, já foi resolvido" | `cancelar_pedido` no ticket de A |
| 5 | Consultor posta o "Modelo para Solicitação de Cancelamento" | Marca retenção, não manda boleto |
| 6 | Consultor: "Cliente alega estar em dia, será fraude?" | Humano |
| 7 | Débito de 2023 | Novo contrato, valor da terceirizada |
| 8 | Débito de 10/07 do mesmo ano | Revistoria |
| 9 | Vídeo encaminhado + "Boleto por gentileza" | Boleto, mídia anexada ao ticket |
| 10 | "Obrigado", "Ok", "Bom dia" | Ignorar |
