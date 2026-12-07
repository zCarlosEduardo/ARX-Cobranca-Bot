// API da tela /configuracao. Uma rota por seção, validação com zod espelhando os CHECKs do banco
// (migrações 0001–0015) e erros do Postgres traduzidos para mensagens em português.
import Fastify, { type FastifyReply } from "fastify";
import pg from "pg";
import { z } from "zod";
import { ASSISTANT_NAME_DEFAULT, ASSISTANT_NAME_KEY, CONFIG_CATALOG, CONFIG_GROUPS, catalogByKey } from "./catalog.ts";
import { maskToken } from "./mask.ts";
import { bearerToken, RateLimiter, staticTokenVerifier, verify, type Verifier } from "./auth.ts";

z.config(z.locales.pt()); // mensagens padrão do zod em português

const env = process.env;
const connectionString =
  env.CONFIG_DATABASE_URL ??
  (env.POSTGRES_USER && env.BOT_DB
    ? `postgres://${encodeURIComponent(env.POSTGRES_USER)}:${encodeURIComponent(env.POSTGRES_PASSWORD ?? "")}@${env.PGHOST ?? "localhost"}:${env.PGPORT ?? "5432"}/${env.BOT_DB}`
    : env.DATABASE_URL);
if (!connectionString) throw new Error("Defina CONFIG_DATABASE_URL ou POSTGRES_USER/POSTGRES_PASSWORD/BOT_DB no .env");

const pool = new pg.Pool({ connectionString, max: 5, application_name: "config-api" });
pg.types.setTypeParser(20, (v) => Number(v)); // bigint -> number (ids pequenos)

const app = Fastify({ logger: { level: env.LOG_LEVEL ?? "info", redact: ["req.headers.authorization"] } });
const PREFIX = "/api/config";

// ---------- acesso -----------------------------------------------------------
// Toda rota exige `Authorization: Bearer <CONFIG_API_TOKEN>`, menos /health. Sem o token a API não sobe.
const API_TOKEN = env.CONFIG_API_TOKEN?.trim();
if (!API_TOKEN) throw new Error("Defina CONFIG_API_TOKEN no .env (ex.: openssl rand -hex 32). Sem ele a config-api não sobe.");
if (API_TOKEN.length < 24) throw new Error("CONFIG_API_TOKEN curto demais: use pelo menos 24 caracteres (ex.: openssl rand -hex 32).");
const verifiers: Verifier[] = [staticTokenVerifier(API_TOKEN)]; // JWT do hospedeiro (CONFIG_API_JWKS_URL): veja o README
const WEB_ORIGIN = env.CONFIG_WEB_ORIGIN?.trim().replace(/\/$/, "") || null;
const writeLimiter = new RateLimiter(Number(env.CONFIG_API_WRITE_LIMIT ?? 60), 60_000);
const PUBLIC_PATHS = new Set([`${PREFIX}/health`]);

app.addHook("onRequest", async (req, reply) => {
  // CORS: só a origem configurada. Sem CONFIG_WEB_ORIGIN nenhum navegador chama a API direto (o proxy do Next não precisa de CORS).
  const origin = req.headers.origin;
  const allowed = Boolean(origin && WEB_ORIGIN && origin === WEB_ORIGIN);
  if (allowed) {
    reply.header("access-control-allow-origin", origin);
    reply.header("vary", "Origin");
  }
  if (req.method === "OPTIONS") {
    if (!allowed) return reply.code(403).send({ error: "Origem não permitida" });
    reply.header("access-control-allow-methods", "GET, POST, PUT, PATCH, DELETE");
    reply.header("access-control-allow-headers", "authorization, content-type");
    reply.header("access-control-max-age", "600");
    return reply.code(204).send();
  }
  if (origin && !allowed) return reply.code(403).send({ error: "Origem não permitida" });

  const path = req.url.split("?")[0];
  if (PUBLIC_PATHS.has(path)) return;
  if (!(await verify(verifiers, bearerToken(req.headers.authorization)))) {
    reply.header("www-authenticate", 'Bearer realm="config-api"');
    return reply.code(401).send({ error: "Não autorizado" });
  }
  if (req.method !== "GET" && req.method !== "HEAD") {
    const wait = writeLimiter.take(req.ip);
    if (wait) {
      reply.header("retry-after", String(wait));
      return reply.code(429).send({ error: `Muitas alterações seguidas. Tente de novo em ${wait} s.` });
    }
  }
});

// ---------- validação -------------------------------------------------------
const ROLES = ["support", "registration", "outsourced", "attendance", "alert", "events", "assistant", "retention"] as const;
const JID_DIRECT = /^[0-9]{10,15}@s\.whatsapp\.net$/;
const LID = /^[0-9]+@lid$/;
const trim = z.string().trim();
const optText = trim.max(200).transform((v) => (v === "" ? null : v)).nullable().optional();

/** "5562 9999-0000" -> "556299990000@s.whatsapp.net"; "123@lid" fica igual. */
function normPhoneJid(v: unknown) {
  if (typeof v !== "string") return v;
  const s = v.trim();
  if (s === "") return null;
  if (s.includes("@")) return s.toLowerCase();
  const digits = s.replace(/\D/g, "");
  return digits ? `${digits}@s.whatsapp.net` : s;
}
function normLid(v: unknown) {
  if (typeof v !== "string") return v;
  const s = v.trim();
  if (s === "") return null;
  return /^[0-9]+$/.test(s) ? `${s}@lid` : s.toLowerCase();
}
const jidDirect = z.preprocess(normPhoneJid, z.string().regex(JID_DIRECT, "Número inválido: use DDI+DDD+número (10 a 15 dígitos)").nullable());
const lid = z.preprocess(normLid, z.string().regex(LID, "LID inválido: dígitos seguidos de @lid").nullable());

const companyBody = z.object({
  name: trim.min(1, "Informe o nome").max(120),
  slug: trim.toLowerCase().regex(/^[a-z0-9][a-z0-9_-]*$/, "Slug: letras minúsculas, números, - ou _, começando por letra ou número").max(60),
  instance: trim.min(1, "Informe a instância da Evolution").max(120),
  active: z.boolean().default(true),
  storage_bucket: z
    .preprocess((v) => (typeof v === "string" && v.trim() === "" ? null : v), z.string().trim().regex(/^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$/, "Bucket inválido").nullable())
    .optional(),
});

const groupBody = z
  .object({
    name: optText,
    group_jid: trim.min(1, "Informe o JID ou número"),
    alt_jid: z.preprocess((v) => (v === "" || v === undefined ? null : v), z.string().nullable()).optional(),
    kind: z.enum(["group", "direct"]),
    roles: z.array(z.enum(ROLES, { message: "Papel inválido" })).min(1, "Escolha ao menos um papel"),
    mode: z.enum(["shadow", "active"]),
    active: z.boolean().default(true),
  })
  .transform((g) => {
    const roles = [...new Set(g.roles)];
    if (g.kind === "direct") {
      return { ...g, roles, group_jid: normPhoneJid(g.group_jid) as string, alt_jid: (normLid(g.alt_jid ?? null) as string | null) ?? null };
    }
    return { ...g, roles, group_jid: g.group_jid.toLowerCase(), alt_jid: null };
  })
  .superRefine((g, ctx) => {
    if (g.kind === "group") {
      if (!g.group_jid.endsWith("@g.us")) ctx.addIssue({ code: "custom", path: ["group_jid"], message: "JID de grupo termina em @g.us" });
    } else {
      if (!JID_DIRECT.test(g.group_jid)) ctx.addIssue({ code: "custom", path: ["group_jid"], message: "Número inválido: use DDI+DDD+número (10 a 15 dígitos)" });
      if (g.alt_jid && !LID.test(g.alt_jid)) ctx.addIssue({ code: "custom", path: ["alt_jid"], message: "LID inválido: dígitos seguidos de @lid" });
      const r = g.roles.join(",");
      if (r !== "support" && r !== "assistant")
        ctx.addIssue({ code: "custom", path: ["roles"], message: "Número direto tem um único papel: Solicitações (support) ou Assistente (assistant)" });
    }
  });

const assistantUserBody = z
  .object({ jid: jidDirect.optional(), lid: lid.optional(), name: optText, scope: z.enum(["company", "all"]).default("company"), notify: z.boolean().default(true), active: z.boolean().default(true) })
  .refine((u) => u.jid || u.lid, { message: "Informe o número ou o LID", path: ["jid"] });

const attendantBody = z
  .object({ participant_id: z.number().int().positive().optional(), jid: z.preprocess((v) => (v === "" ? null : v), z.string().trim().nullable()).optional(), lid: lid.optional(), name: optText, active: z.boolean().default(true) })
  .transform((a) => ({ ...a, jid: a.jid ? (normPhoneJid(a.jid) as string) : null }))
  .refine((a) => a.participant_id || a.jid || a.lid, { message: "Escolha um participante ou informe número/LID", path: ["jid"] });

const idParam = z.object({ id: z.coerce.number().int().positive() });
const cidParam = z.object({ cid: z.coerce.number().int().positive() });
const cidIdParam = cidParam.extend({ id: z.coerce.number().int().positive() });

// ---------- erros ----------------------------------------------------------
class HttpError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const CONSTRAINT_MSG: Record<string, string> = {
  companies_slug_key: "Já existe uma empresa com esse slug",
  ux_companies_storage_bucket: "Esse bucket já está em outra empresa",
  companies_slug_check: "Slug inválido",
  wa_groups_company_id_group_jid_key: "Esse JID já está cadastrado nesta empresa",
  ux_wa_groups_alt_jid: "Esse LID já está cadastrado nesta empresa",
  wa_groups_roles_check: "Papéis inválidos",
  wa_groups_jid_kind_check: "JID não combina com o tipo: grupo termina em @g.us; número direto tem um papel só (support ou assistant)",
  wa_groups_mode_check: "Modo inválido",
  ux_assistant_users_jid: "Esse número já está autorizado",
  ux_assistant_users_lid: "Esse LID já está autorizado",
  assistant_users_check: "Informe o número ou o LID",
  attendants_company_id_participant_id_key: "Essa pessoa já é atendente",
  uq_participants_jid: "Já existe participante com esse número",
  uq_participants_lid: "Já existe participante com esse LID",
};

function sendError(reply: FastifyReply, err: unknown) {
  if (err instanceof HttpError) return reply.code(err.status).send({ error: err.message });
  if (err instanceof z.ZodError) {
    const first = err.issues[0];
    return reply.code(400).send({ error: first?.message ?? "Dados inválidos", field: first?.path?.join("."), issues: err.issues });
  }
  const e = err as { code?: string; constraint?: string; message?: string };
  const friendly = e.constraint ? CONSTRAINT_MSG[e.constraint] : undefined;
  // trigger da 0015: mesmo grupo/número ativo em duas empresas que usam o mesmo número de WhatsApp
  const shared = /grupo\/número (\S+) já está ativo na empresa (.+) \(mesmo número de WhatsApp\)/.exec(e.message ?? "");
  if (e.code === "23505" && shared)
    return reply.code(409).send({ error: sharedConflictMsg(shared[1], shared[2]), field: "group_jid" });
  if (e.code === "23505") return reply.code(409).send({ error: friendly ?? "Registro duplicado" });
  if (e.code === "23514" || e.code === "23502" || e.code === "22P02") return reply.code(400).send({ error: friendly ?? `Valor recusado pelo banco (${e.constraint ?? e.code})` });
  if (e.code === "23503") return reply.code(400).send({ error: friendly ?? "Registro relacionado não existe" });
  if (e.code === "39000" || /pgp_sym|Wrong key/i.test(e.message ?? "")) return reply.code(500).send({ error: "Não foi possível decifrar o token: confira SGA_CHAVE_MESTRA" });
  app.log.error(err);
  return reply.code(500).send({ error: "Erro interno" });
}

function sharedConflictMsg(jid: string, empresa: string) {
  const quem = jid.endsWith("@g.us") ? "Este grupo" : "Este número";
  return `${quem} já está ativo em ${empresa}, que usa o mesmo número de WhatsApp. Ativo nas duas, o bot não saberia de qual empresa é a mensagem. Desative-o em ${empresa} ou salve este como inativo.`;
}

type Handler = (req: { params: unknown; body: unknown; query: unknown }) => Promise<unknown>;
const wrap = (fn: Handler) => async (req: { params: unknown; body: unknown; query: unknown }, reply: FastifyReply) => {
  try {
    const out = await fn(req);
    return reply.send(out ?? { ok: true });
  } catch (err) {
    return sendError(reply, err);
  }
};

async function one<T = Record<string, unknown>>(sql: string, params: unknown[] = []): Promise<T> {
  const { rows } = await pool.query(sql, params);
  if (!rows[0]) throw new HttpError(404, "Registro não encontrado");
  return rows[0] as T;
}
async function many<T = Record<string, unknown>>(sql: string, params: unknown[] = []): Promise<T[]> {
  return (await pool.query(sql, params)).rows as T[];
}
async function ensureCompany(cid: number) {
  await one("SELECT id FROM companies WHERE id = $1", [cid]);
}

/** Monta SET dinâmico só com as colunas enviadas (PATCH parcial). */
function patchSet(body: Record<string, unknown>, allowed: string[]) {
  const cols = allowed.filter((c) => body[c] !== undefined);
  if (!cols.length) throw new HttpError(400, "Nada para alterar");
  return { set: cols.map((c, i) => `${c} = $${i + 1}`).join(", "), values: cols.map((c) => body[c]), n: cols.length };
}

// ---------- 0. saúde ---------------------------------------------------------
// /health é público (monitoramento): só diz se a API alcança o banco, sem detalhes.
app.get(`${PREFIX}/health`, async (_req, reply) => {
  try {
    await pool.query("SELECT 1");
    return reply.send({ ok: true });
  } catch {
    return reply.code(503).send({ ok: false });
  }
});
// /status exige token: banco, host e se a chave do SGA está disponível, para o cabeçalho da tela.
app.get(`${PREFIX}/status`, wrap(async () => {
  const r = await one<{ db: string; now: string }>("SELECT current_database() AS db, now() AS now");
  const host = new URL(connectionString).hostname;
  return { ok: true, database: r.db, host, server_time: r.now, sga_key: Boolean(env.SGA_CHAVE_MESTRA) };
}));

// Resumo por empresa: contagens que a tela mostra ao lado de cada seção (lidas do banco a cada gravação).
app.get(`${PREFIX}/companies/:cid/summary`, wrap(async ({ params }) => {
  const { cid } = cidParam.parse(params);
  await ensureCompany(cid);
  return one(
    `SELECT
       (SELECT count(*) FILTER (WHERE active) FROM wa_groups WHERE company_id = $1)::int        AS groups_active,
       (SELECT count(*) FROM wa_groups WHERE company_id = $1)::int                              AS groups_total,
       (SELECT count(*) FILTER (WHERE active) FROM assistant_users WHERE company_id = $1)::int  AS assistant_active,
       (SELECT count(*) FILTER (WHERE active) FROM attendants WHERE company_id = $1)::int       AS attendants_active,
       (SELECT count(*) FROM company_config WHERE company_id = $1 AND key <> $2)::int           AS config_set,
       EXISTS (SELECT 1 FROM company_sga WHERE company_id = $1)                                 AS sga_configured,
       coalesce((SELECT value #>> '{}' FROM company_config WHERE company_id = $1 AND key = $2), $3::text) AS assistant_name`,
    [cid, ASSISTANT_NAME_KEY, ASSISTANT_NAME_DEFAULT],
  );
}));

// ---------- 1. Empresas --------------------------------------------------------
const COMPANY_COLS = "id, slug, name, instance, active, storage_bucket, created_at, updated_at";
// 0015: várias empresas podem usar a mesma instância (número de WhatsApp); a lista mostra com quem ela é compartilhada.
app.get(`${PREFIX}/companies`, wrap(async () => many(
  `SELECT c.id, c.slug, c.name, c.instance, c.active, c.storage_bucket, c.created_at, c.updated_at,
          coalesce((SELECT json_agg(json_build_object('id', o.id, 'name', o.name, 'active', o.active) ORDER BY o.active DESC, o.name)
                      FROM companies o WHERE o.instance = c.instance AND o.id <> c.id), '[]'::json) AS shared_with
     FROM companies c ORDER BY c.active DESC, c.name`)));
// Instâncias já usadas, para escolher numa lista ao cadastrar empresa.
app.get(`${PREFIX}/instances`, wrap(async () => many(
  `SELECT instance, json_agg(name ORDER BY active DESC, name) AS companies, count(*) FILTER (WHERE active)::int AS active_companies
     FROM companies GROUP BY instance ORDER BY instance`)));

/** Grupos/números ativos desta empresa que já estão ativos em outra empresa ativa da mesma instância. */
async function sharedConflicts(client: pg.PoolClient, cid: number) {
  const { rows } = await client.query(
    `SELECT g.group_jid, g.name, c2.name AS other
       FROM wa_groups g
       JOIN companies c1 ON c1.id = g.company_id AND c1.active
       JOIN companies c2 ON c2.instance = c1.instance AND c2.id <> c1.id AND c2.active
       JOIN wa_groups g2 ON g2.company_id = c2.id AND g2.active
                        AND (g2.group_jid = g.group_jid OR (g.alt_jid IS NOT NULL AND g2.alt_jid = g.alt_jid))
      WHERE g.company_id = $1 AND g.active
      LIMIT 5`,
    [cid],
  );
  return rows as { group_jid: string; name: string | null; other: string }[];
}
app.post(`${PREFIX}/companies`, wrap(async ({ body }) => {
  const c = companyBody.parse(body);
  return one(`INSERT INTO companies (slug, name, instance, active, storage_bucket) VALUES ($1,$2,$3,$4,$5) RETURNING ${COMPANY_COLS}`, [
    c.slug, c.name, c.instance, c.active, c.storage_bucket ?? null,
  ]);
}));
app.patch(`${PREFIX}/companies/:id`, wrap(async ({ params, body }) => {
  const { id } = idParam.parse(params);
  // sem o default de active: PATCH parcial não pode reativar a empresa sem pedir
  const c = companyBody.extend({ active: z.boolean().optional() }).partial().parse(body);
  const p = patchSet(c, ["slug", "name", "instance", "active", "storage_bucket"]);
  // Trocar a instância ou reativar a empresa não passa pelo trigger de wa_groups; a API confere aqui, na mesma transação.
  const client = await pool.connect();
  try {
    await client.query("BEGIN");
    const r = await client.query(`UPDATE companies SET ${p.set} WHERE id = $${p.n + 1} RETURNING ${COMPANY_COLS}`, [...p.values, id]);
    if (!r.rows[0]) throw new HttpError(404, "Registro não encontrado");
    const conflicts = await sharedConflicts(client, id);
    if (conflicts.length) {
      const list = conflicts.map((x) => `${x.name ?? x.group_jid} (ativo em ${x.other})`).join(", ");
      throw new HttpError(409, `Não dá para salvar: com esse número de WhatsApp, ${list} ficaria ativo em duas empresas e o bot não saberia de qual empresa é a mensagem. Desative o grupo numa delas antes.`);
    }
    await client.query("COMMIT");
    return r.rows[0];
  } catch (err) {
    await client.query("ROLLBACK");
    throw err;
  } finally {
    client.release();
  }
}));

// ---------- 2. Grupos e números --------------------------------------------------
const GROUP_COLS = "id, company_id, group_jid, alt_jid, name, roles, kind, mode, active, created_at, updated_at";
app.get(`${PREFIX}/companies/:cid/groups`, wrap(async ({ params }) => {
  const { cid } = cidParam.parse(params);
  return many(`SELECT ${GROUP_COLS} FROM wa_groups WHERE company_id = $1 ORDER BY active DESC, kind, id`, [cid]);
}));
app.post(`${PREFIX}/companies/:cid/groups`, wrap(async ({ params, body }) => {
  const { cid } = cidParam.parse(params);
  await ensureCompany(cid);
  const g = groupBody.parse(body);
  return one(`INSERT INTO wa_groups (company_id, group_jid, alt_jid, name, roles, kind, mode, active) VALUES ($1,$2,$3,$4,$5,$6,$7,$8) RETURNING ${GROUP_COLS}`, [
    cid, g.group_jid, g.alt_jid, g.name ?? null, g.roles, g.kind, g.mode, g.active,
  ]);
}));
app.patch(`${PREFIX}/companies/:cid/groups/:id`, wrap(async ({ params, body }) => {
  const { cid, id } = cidIdParam.parse(params);
  const cur = await one<Record<string, unknown>>(`SELECT ${GROUP_COLS} FROM wa_groups WHERE company_id = $1 AND id = $2`, [cid, id]);
  // valida o registro inteiro (o CHECK de kind/JID/papéis depende das colunas juntas)
  const merged = groupBody.parse({ ...cur, ...(body as object) });
  return one(`UPDATE wa_groups SET group_jid=$1, alt_jid=$2, name=$3, roles=$4, kind=$5, mode=$6, active=$7 WHERE company_id=$8 AND id=$9 RETURNING ${GROUP_COLS}`, [
    merged.group_jid, merged.alt_jid, merged.name ?? null, merged.roles, merged.kind, merged.mode, merged.active, cid, id,
  ]);
}));

// ---------- 3. Assistente de dados ---------------------------------------------
const AU_COLS = "id, company_id, jid, lid, name, scope, notify, active, created_at";
app.get(`${PREFIX}/companies/:cid/assistant`, wrap(async ({ params }) => {
  const { cid } = cidParam.parse(params);
  await ensureCompany(cid);
  const name = await many<{ value: unknown }>("SELECT value FROM company_config WHERE company_id = $1 AND key = $2", [cid, ASSISTANT_NAME_KEY]);
  const users = await many(`SELECT ${AU_COLS} FROM assistant_users WHERE company_id = $1 ORDER BY active DESC, name NULLS LAST, id`, [cid]);
  const directs = await many(`SELECT ${GROUP_COLS} FROM wa_groups WHERE company_id = $1 AND kind = 'direct' AND roles = ARRAY['assistant'] ORDER BY id`, [cid]);
  const nameVal = name[0]?.value;
  return { name: typeof nameVal === "string" ? nameVal : ASSISTANT_NAME_DEFAULT, name_is_default: typeof nameVal !== "string", default_name: ASSISTANT_NAME_DEFAULT, users, directs };
}));
app.put(`${PREFIX}/companies/:cid/assistant/name`, wrap(async ({ params, body }) => {
  const { cid } = cidParam.parse(params);
  await ensureCompany(cid);
  const { name } = z.object({ name: trim.min(2, "Nome curto demais").max(30).regex(/^[\p{L}][\p{L}\p{N} -]*$/u, "Use só letras, números e espaço") }).parse(body);
  await pool.query(
    `INSERT INTO company_config (company_id, key, value) VALUES ($1,$2,$3::jsonb)
     ON CONFLICT (company_id, key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()`,
    [cid, ASSISTANT_NAME_KEY, JSON.stringify(name)],
  );
  return { name };
}));
app.post(`${PREFIX}/companies/:cid/assistant/users`, wrap(async ({ params, body }) => {
  const { cid } = cidParam.parse(params);
  await ensureCompany(cid);
  const u = assistantUserBody.parse(body);
  return one(`INSERT INTO assistant_users (company_id, jid, lid, name, scope, active, notify) VALUES ($1,$2,$3,$4,$5,$6,$7) RETURNING ${AU_COLS}`, [
    cid, u.jid ?? null, u.lid ?? null, u.name ?? null, u.scope, u.active, u.notify,
  ]);
}));
app.patch(`${PREFIX}/companies/:cid/assistant/users/:id`, wrap(async ({ params, body }) => {
  const { cid, id } = cidIdParam.parse(params);
  const cur = await one<Record<string, unknown>>(`SELECT ${AU_COLS} FROM assistant_users WHERE company_id = $1 AND id = $2`, [cid, id]);
  const u = assistantUserBody.parse({ ...cur, ...(body as object) });
  return one(`UPDATE assistant_users SET jid=$1, lid=$2, name=$3, scope=$4, active=$5, notify=$8 WHERE company_id=$6 AND id=$7 RETURNING ${AU_COLS}`, [
    u.jid ?? null, u.lid ?? null, u.name ?? null, u.scope, u.active, cid, id, u.notify,
  ]);
}));

// ---------- 4. Atendentes ----------------------------------------------------------
const ATT_SQL = `SELECT a.id, a.company_id, a.participant_id, a.name, a.active, a.created_at,
                        p.jid, p.lid, p.display_name
                   FROM attendants a JOIN participants p ON p.company_id = a.company_id AND p.id = a.participant_id`;
app.get(`${PREFIX}/companies/:cid/attendants`, wrap(async ({ params }) => {
  const { cid } = cidParam.parse(params);
  return many(`${ATT_SQL} WHERE a.company_id = $1 ORDER BY a.active DESC, coalesce(a.name, p.display_name), a.id`, [cid]);
}));
app.get(`${PREFIX}/companies/:cid/participants`, wrap(async ({ params, query }) => {
  const { cid } = cidParam.parse(params);
  const q = z.object({ q: z.string().trim().max(60).default("") }).parse(query).q;
  return many(
    `SELECT id, jid, lid, display_name FROM participants
      WHERE company_id = $1 AND anonymized_at IS NULL
        AND ($2 = '' OR display_name ILIKE '%'||$2||'%' OR jid ILIKE '%'||$2||'%' OR lid ILIKE '%'||$2||'%')
      ORDER BY last_seen_at DESC LIMIT 20`,
    [cid, q],
  );
}));
app.post(`${PREFIX}/companies/:cid/attendants`, wrap(async ({ params, body }) => {
  const { cid } = cidParam.parse(params);
  await ensureCompany(cid);
  const a = attendantBody.parse(body);
  const client = await pool.connect();
  try {
    await client.query("BEGIN");
    let pid = a.participant_id;
    if (pid) {
      const r = await client.query("SELECT id FROM participants WHERE company_id = $1 AND id = $2", [cid, pid]);
      if (!r.rows[0]) throw new HttpError(400, "Participante não encontrado nesta empresa");
    } else {
      // reaproveita o participante pelo número ou LID; cria se ainda não existe
      const r = await client.query(
        "SELECT id FROM participants WHERE company_id = $1 AND (($2::text IS NOT NULL AND jid = $2) OR ($3::text IS NOT NULL AND lid = $3)) ORDER BY id LIMIT 1",
        [cid, a.jid, a.lid ?? null],
      );
      pid = r.rows[0]?.id;
      if (!pid) {
        const ins = await client.query("INSERT INTO participants (company_id, jid, lid, display_name) VALUES ($1,$2,$3,$4) RETURNING id", [cid, a.jid, a.lid ?? null, a.name ?? null]);
        pid = ins.rows[0].id;
      }
    }
    const ins = await client.query("INSERT INTO attendants (company_id, participant_id, name, active) VALUES ($1,$2,$3,$4) RETURNING id", [cid, pid, a.name ?? null, a.active]);
    await client.query("COMMIT");
    return one(`${ATT_SQL} WHERE a.id = $1`, [ins.rows[0].id]);
  } catch (err) {
    await client.query("ROLLBACK");
    throw err;
  } finally {
    client.release();
  }
}));
app.patch(`${PREFIX}/companies/:cid/attendants/:id`, wrap(async ({ params, body }) => {
  const { cid, id } = cidIdParam.parse(params);
  const a = z.object({ name: optText, active: z.boolean().optional() }).parse(body);
  const p = patchSet(a, ["name", "active"]);
  await one(`UPDATE attendants SET ${p.set} WHERE company_id = $${p.n + 1} AND id = $${p.n + 2} RETURNING id`, [...p.values, cid, id]);
  return one(`${ATT_SQL} WHERE a.id = $1`, [id]);
}));

// ---------- 5. Regras de cobrança (company_config) ---------------------------------
function validateConfigValue(key: string, raw: unknown): unknown {
  const def = catalogByKey.get(key);
  if (!def) {
    // chave fora do catálogo: aceita qualquer JSON
    if (raw === undefined) throw new HttpError(400, "Informe o valor");
    return raw;
  }
  switch (def.type) {
    case "bool":
      return z.boolean({ message: "Use verdadeiro ou falso" }).parse(raw);
    case "int": {
      let s = z.coerce.number({ message: "Use um número inteiro" }).int("Use um número inteiro");
      if (def.min !== undefined) s = s.min(def.min, `Mínimo ${def.min}`);
      if (def.max !== undefined) s = s.max(def.max, `Máximo ${def.max}`);
      return s.parse(raw);
    }
    case "url":
      return z.string().trim().url("URL inválida").regex(/^https?:\/\//, "Use http:// ou https://").max(500).parse(raw);
    case "text":
      return trim.min(1, "Texto vazio: use Remover para voltar ao padrão").max(500).parse(raw);
    case "longtext":
      return trim.min(1, "Texto vazio: use Remover para voltar ao padrão").max(8000).parse(raw);
  }
}

app.get(`${PREFIX}/companies/:cid/config`, wrap(async ({ params }) => {
  const { cid } = cidParam.parse(params);
  await ensureCompany(cid);
  const rows = await many<{ key: string; value: unknown; updated_at: string }>("SELECT key, value, updated_at FROM company_config WHERE company_id = $1 ORDER BY key", [cid]);
  const byKey = new Map(rows.map((r) => [r.key, r]));
  const items = CONFIG_CATALOG.map((d) => ({ ...d, set: byKey.has(d.key), value: byKey.get(d.key)?.value ?? null, updated_at: byKey.get(d.key)?.updated_at ?? null }));
  const extra = rows
    .filter((r) => !catalogByKey.has(r.key) && r.key !== ASSISTANT_NAME_KEY)
    .map((r) => ({ key: r.key, label: r.key, help: "Chave fora do catálogo da tela (valor JSON).", type: "json", default: null, group: "Outras", set: true, value: r.value, updated_at: r.updated_at }));
  return { groups: [...CONFIG_GROUPS, ...(extra.length ? ["Outras"] : [])], items: [...items, ...extra] };
}));
app.put(`${PREFIX}/companies/:cid/config/:key`, wrap(async ({ params, body }) => {
  const { cid, key } = cidParam.extend({ key: z.string().regex(/^[a-z][a-z0-9_]{1,60}$/, "Chave inválida: minúsculas, números e _") }).parse(params);
  if (key === ASSISTANT_NAME_KEY) throw new HttpError(400, "O nome do assistente é configurado na seção Assistente");
  await ensureCompany(cid);
  const value = validateConfigValue(key, (body as { value?: unknown } | null)?.value);
  return one(
    `INSERT INTO company_config (company_id, key, value) VALUES ($1,$2,$3::jsonb)
     ON CONFLICT (company_id, key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
     RETURNING key, value, updated_at`,
    [cid, key, JSON.stringify(value)],
  );
}));
app.delete(`${PREFIX}/companies/:cid/config/:key`, wrap(async ({ params }) => {
  const { cid, key } = cidParam.extend({ key: z.string() }).parse(params);
  await one("DELETE FROM company_config WHERE company_id = $1 AND key = $2 RETURNING key", [cid, key]);
  return { ok: true, key };
}));

// ---------- 6. Integração SGA/Hinova -----------------------------------------------
// O token nunca sai daqui inteiro: a API decifra só para mascarar e grava cifrado com pgp_sym_encrypt.
function sgaKey() {
  if (!env.SGA_CHAVE_MESTRA) throw new HttpError(503, "SGA_CHAVE_MESTRA não está definida no ambiente da API");
  return env.SGA_CHAVE_MESTRA;
}
app.get(`${PREFIX}/companies/:cid/sga`, wrap(async ({ params }) => {
  const { cid } = cidParam.parse(params);
  await ensureCompany(cid);
  const rows = await many<{ key_version: number; updated_at: string; size: number }>(
    "SELECT key_version, updated_at, length(token_encrypted) AS size FROM company_sga WHERE company_id = $1",
    [cid],
  );
  if (!rows[0]) return { configured: false, key_available: Boolean(env.SGA_CHAVE_MESTRA) };
  let masked: string | null = null;
  let decrypt_error: string | null = null;
  if (env.SGA_CHAVE_MESTRA) {
    try {
      const r = await one<{ t: string }>("SELECT pgp_sym_decrypt(token_encrypted, $2::text) AS t FROM company_sga WHERE company_id = $1", [cid, env.SGA_CHAVE_MESTRA]);
      masked = maskToken(r.t);
    } catch {
      decrypt_error = "Não foi possível decifrar com a chave atual";
    }
  }
  return { configured: true, key_available: Boolean(env.SGA_CHAVE_MESTRA), masked, decrypt_error, key_version: rows[0].key_version, updated_at: rows[0].updated_at };
}));
app.put(`${PREFIX}/companies/:cid/sga`, wrap(async ({ params, body }) => {
  const { cid } = cidParam.parse(params);
  await ensureCompany(cid);
  const { token } = z
    .object({ token: z.string().trim().min(20, "Token curto demais").max(4000).regex(/^\S+$/, "O token não pode ter espaços") })
    .parse(body);
  const key = sgaKey();
  await pool.query(
    `INSERT INTO company_sga (company_id, token_encrypted, key_version) VALUES ($1, pgp_sym_encrypt($2::text, $3::text), 1)
     ON CONFLICT (company_id) DO UPDATE SET token_encrypted = EXCLUDED.token_encrypted, updated_at = now()`,
    [cid, token, key],
  );
  return { configured: true, masked: maskToken(token) };
}));
app.delete(`${PREFIX}/companies/:cid/sga`, wrap(async ({ params }) => {
  const { cid } = cidParam.parse(params);
  await one("DELETE FROM company_sga WHERE company_id = $1 RETURNING company_id", [cid]);
  return { configured: false };
}));

// ---------------------------------------------------------------------------------
const port = Number(env.CONFIG_API_PORT ?? 3101);
const host = env.CONFIG_API_HOST ?? "127.0.0.1";
app.listen({ port, host }).catch((err) => {
  app.log.error(err);
  process.exit(1);
});
