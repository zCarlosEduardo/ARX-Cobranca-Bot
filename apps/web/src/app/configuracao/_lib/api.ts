// Cliente da config-api. O navegador fala só com o proxy do próprio Next (app/api/config/[...path]/route.ts),
// que acrescenta o token no servidor; o token nunca chega aqui.
const BASE = "/api/config";

export class ApiError extends Error {
  field?: string;
  constructor(message: string, field?: string) {
    super(message);
    this.field = field;
  }
}

export async function api<T = unknown>(path: string, init?: { method?: string; body?: unknown }): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method: init?.method ?? "GET",
      headers: init?.body !== undefined ? { "content-type": "application/json" } : undefined,
      body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
      cache: "no-store",
    });
  } catch {
    throw new ApiError("Sem conexão com a API de configuração");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(data.error ?? `Erro ${res.status}`, data.field);
  // Toda gravação confirmada pelo banco avisa a página (atualiza contagens e "última gravação").
  if (init?.method && init.method !== "GET" && typeof window !== "undefined") window.dispatchEvent(new CustomEvent(SAVED_EVENT));
  return data as T;
}

export const SAVED_EVENT = "cfg:gravado";
export type Health = { ok: boolean; database: string; host: string; server_time: string; sga_key: boolean };
export type Summary = {
  groups_active: number; groups_total: number; assistant_active: number; attendants_active: number;
  config_set: number; sga_configured: boolean; assistant_name: string;
};

export type Company = { id: number; slug: string; name: string; instance: string; active: boolean; storage_bucket: string | null; updated_at: string; shared_with: { id: number; name: string; active: boolean }[] };
export type Instance = { instance: string; companies: string[]; active_companies: number };
export type Role = "support" | "registration" | "outsourced" | "attendance" | "alert" | "events" | "assistant" | "retention";
export type Group = { id: number; company_id: number; group_jid: string; alt_jid: string | null; name: string | null; roles: Role[]; kind: "group" | "direct"; mode: "shadow" | "active"; active: boolean };
export type AssistantUser = { id: number; jid: string | null; lid: string | null; name: string | null; scope: "company" | "all"; notify: boolean; active: boolean };
export type AssistantInfo = { name: string; name_is_default: boolean; default_name: string; users: AssistantUser[]; directs: Group[] };
export type Attendant = { id: number; participant_id: number; name: string | null; active: boolean; jid: string | null; lid: string | null; display_name: string | null };
export type Participant = { id: number; jid: string | null; lid: string | null; display_name: string | null };
export type ConfigItem = {
  key: string; label: string; help: string; type: "bool" | "int" | "text" | "longtext" | "url" | "json";
  default: unknown; group: string; unit?: string; min?: number; max?: number; set: boolean; value: unknown; updated_at: string | null;
};
export type ConfigList = { groups: string[]; items: ConfigItem[] };
export type SgaInfo = { configured: boolean; key_available: boolean; masked?: string | null; decrypt_error?: string | null; key_version?: number; updated_at?: string };

export const ROLE_INFO: Record<Role, { label: string; help: string }> = {
  support: { label: "Solicitações", help: "Onde o bot lê e responde" },
  registration: { label: "Cadastro", help: "Recebe ativações e alterações" },
  outsourced: { label: "Terceirizada", help: "Casos de cobrança terceirizada" },
  attendance: { label: "Atendimento", help: "Cards para atendimento humano" },
  alert: { label: "Alertas", help: "Erros e avisos do sistema" },
  events: { label: "Eventos", help: "Avisos de eventos (sinistros)" },
  assistant: { label: "Assistente", help: "Conversa com o assistente de dados" },
  retention: { label: "Retenção", help: "Cards de cancelamento com a análise de retenção" },
};
export const ROLES = Object.keys(ROLE_INFO) as Role[];

/** "556299990000@s.whatsapp.net" -> "+55 62 99999-0000" (só para leitura). */
export function fmtPhone(jid: string | null | undefined) {
  if (!jid) return "";
  const d = jid.split("@")[0];
  if (!/^\d+$/.test(d) || !jid.endsWith("@s.whatsapp.net")) return jid;
  if (d.startsWith("55") && (d.length === 12 || d.length === 13)) {
    const ddd = d.slice(2, 4), n = d.slice(4);
    return `+55 ${ddd} ${n.slice(0, n.length - 4)}-${n.slice(-4)}`;
  }
  return `+${d}`;
}

export function fmtDate(iso: string | null | undefined) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
}
