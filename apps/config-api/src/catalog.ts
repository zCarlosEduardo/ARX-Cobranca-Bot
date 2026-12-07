// Catálogo das chaves de company_config: rótulo em português, tipo, padrão usado pelos fluxos quando a
// chave não existe, e o grupo onde aparece na tela. Chaves fora do catálogo aparecem como "Outras".

export type ConfigType = "bool" | "int" | "text" | "longtext" | "url";

export interface ConfigDef {
  key: string;
  label: string;
  help: string;
  type: ConfigType;
  default: unknown;
  group: string;
  unit?: string;
  min?: number;
  max?: number;
}

export const CONFIG_GROUPS = [
  "Prazos de cobrança",
  "Atendimento e tickets",
  "Consultas ao SGA",
  "Aviso de recebimento",
  "Revistoria",
  "Integrações",
  "Comportamento do bot",
] as const;

export const CONFIG_CATALOG: ConfigDef[] = [
  // Prazos de cobrança
  { key: "outsourcing_after_days", label: "Terceirizada após (dias de atraso)", help: "Boleto vencido há mais que isso vai para a empresa terceirizada.", type: "int", default: null, group: "Prazos de cobrança", unit: "dias", min: 1, max: 3650 },
  { key: "new_contract_after_days", label: "Novo contrato após (dias de atraso)", help: "Acima disso o associado precisa de novo contrato em vez de reativar.", type: "int", default: null, group: "Prazos de cobrança", unit: "dias", min: 1, max: 3650 },
  { key: "boleto_lookback_days", label: "Janela de busca de boletos", help: "Quantos dias para trás o bot olha os boletos do associado.", type: "int", default: 365, group: "Prazos de cobrança", unit: "dias", min: 1, max: 3650 },
  { key: "inadimplente_lookback_days", label: "Janela de busca de inadimplência", help: "Quantos dias para trás a consulta de inadimplentes considera.", type: "int", default: null, group: "Prazos de cobrança", unit: "dias", min: 1, max: 7300 },
  { key: "auto_activate_no_open_boleto", label: "Ativar sozinho quando não há boleto em aberto", help: "Se o associado não tem boleto em aberto, o bot já encaminha a ativação.", type: "bool", default: false, group: "Prazos de cobrança" },
  { key: "outsourcing_after_inspection", label: "Terceirizada só depois da revistoria", help: "Encaminha para a terceirizada apenas após a revistoria ser recebida.", type: "bool", default: false, group: "Prazos de cobrança" },

  // Atendimento e tickets
  { key: "ticket_window_hours", label: "Janela do ticket", help: "Mensagens do mesmo associado dentro desse tempo continuam o mesmo ticket.", type: "int", default: 72, group: "Atendimento e tickets", unit: "horas", min: 1, max: 720 },
  { key: "ticket_close_min", label: "Fechar ticket respondido após", help: "Ticket respondido vira finalizado depois desse tempo sem novidade.", type: "int", default: 30, group: "Atendimento e tickets", unit: "min", min: 1, max: 10080 },
  { key: "awaiting_data_expire_min", label: "Expirar espera por dados após", help: "Quando o bot pediu placa ou CPF e ninguém respondeu.", type: "int", default: 45, group: "Atendimento e tickets", unit: "min", min: 1, max: 10080 },
  { key: "human_card_reminder_min", label: "Lembrar card sem resposta após", help: "Lembra no grupo do card se ninguém respondeu (2º lembrete no triplo do tempo). Só em horário de atendimento.", type: "int", default: 10, group: "Atendimento e tickets", unit: "min", min: 1, max: 240 },
  { key: "registration_auto_apply", label: "Aplicar alteração de cadastro sozinho", help: "Grava a alteração de cadastro no SGA sem esperar a equipe confirmar.", type: "bool", default: false, group: "Atendimento e tickets" },

  // Consultas ao SGA
  { key: "lookup_same_min", label: "Reusar associado anterior até", help: "Até esse tempo, usa direto o associado da consulta anterior.", type: "int", default: 10, group: "Consultas ao SGA", unit: "min", min: 0, max: 1440 },
  { key: "lookup_ask_min", label: "Perguntar se é o mesmo até", help: "Até esse tempo pergunta se é o mesmo associado; acima pede placa ou CPF.", type: "int", default: 60, group: "Consultas ao SGA", unit: "min", min: 0, max: 1440 },
  { key: "lookup_memory_min", label: "Memória de consultas", help: "Por quanto tempo uma consulta ao SGA fica guardada para reuso.", type: "int", default: 120, group: "Consultas ao SGA", unit: "min", min: 0, max: 10080 },

  // Aviso de recebimento
  { key: "notice_enabled", label: "Enviar aviso de recebimento", help: "Mensagem curta avisando que a solicitação está sendo verificada.", type: "bool", default: true, group: "Aviso de recebimento" },
  { key: "notice_interval_min", label: "Intervalo entre avisos", help: "Tempo mínimo entre dois avisos no mesmo grupo.", type: "int", default: 2, group: "Aviso de recebimento", unit: "min", min: 0, max: 1440 },
  { key: "notice_text_first", label: "Texto do primeiro aviso", help: "", type: "text", default: "Já estou verificando sua solicitação.", group: "Aviso de recebimento" },
  { key: "notice_text_next", label: "Texto dos avisos seguintes", help: "", type: "text", default: null, group: "Aviso de recebimento" },

  // Revistoria
  { key: "inspection_expire_hours", label: "Expirar espera de revistoria após", help: "Ticket aguardando revistoria expira depois desse tempo.", type: "int", default: 24, group: "Revistoria", unit: "horas", min: 1, max: 720 },
  { key: "inspection_vendor_webhook", label: "Webhook do sistema de revistoria", help: "Fotos de revistoria são enviadas por POST para essa URL. Vazio: só classifica.", type: "url", default: null, group: "Revistoria" },
  { key: "inspection_panel_url", label: "Painel de revistoria", help: "Link do painel citado nas mensagens de revistoria.", type: "url", default: null, group: "Revistoria" },
  { key: "daily_code_url", label: "Página do código do dia", help: "De onde o fluxo 17 lê o código do dia.", type: "url", default: null, group: "Revistoria" },

  // Integrações
  { key: "evolution_url", label: "URL da Evolution API", help: "Endereço que os fluxos usam para enviar mensagens.", type: "url", default: null, group: "Integrações" },
  { key: "retention_api_url", label: "API de análise de retenção", help: "Pedido de cancelamento: o bot consulta essa API (POST) e manda a análise ao setor de Retenção. Vazio: só o card.", type: "url", default: null, group: "Integrações" },

  // Comportamento do bot
  { key: "bot_instructions", label: "Instruções próprias da associação", help: "Texto extra que entra no prompt da IA para esta empresa.", type: "longtext", default: null, group: "Comportamento do bot" },
];

export const ASSISTANT_NAME_KEY = "assistant_name";
export const ASSISTANT_NAME_DEFAULT = "Ari";

export const catalogByKey = new Map(CONFIG_CATALOG.map((d) => [d.key, d]));
