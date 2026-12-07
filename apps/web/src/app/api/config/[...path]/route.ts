// Proxy do lado do servidor para a config-api. O navegador chama /api/config/*; aqui o Next acrescenta
// `Authorization: Bearer <CONFIG_API_TOKEN>`, que nunca chega ao navegador.
// Este proxy não tem login próprio: quem embute a tela precisa proteger /configuracao e /api/config/*.
import type { NextRequest } from "next/server";

const TARGET = (process.env.CONFIG_API_URL ?? "http://127.0.0.1:3101").replace(/\/$/, "");
const PASS_BACK = ["content-type", "retry-after"];

async function proxy(req: NextRequest, ctx: RouteContext<"/api/config/[...path]">) {
  const token = process.env.CONFIG_API_TOKEN;
  if (!token) return Response.json({ error: "CONFIG_API_TOKEN não definido no servidor da tela" }, { status: 500 });

  const { path } = await ctx.params;
  const url = `${TARGET}/api/config/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;
  const headers = new Headers({ authorization: `Bearer ${token}` });
  const ct = req.headers.get("content-type");
  if (ct) headers.set("content-type", ct);
  const hasBody = req.method !== "GET" && req.method !== "HEAD";

  let res: Response;
  try {
    res = await fetch(url, {
      method: req.method,
      headers,
      body: hasBody ? await req.arrayBuffer() : undefined,
      cache: "no-store",
      redirect: "manual",
    });
  } catch {
    return Response.json({ error: "Sem conexão com a API de configuração" }, { status: 502 });
  }
  const out = new Headers({ "cache-control": "no-store" });
  for (const h of PASS_BACK) {
    const v = res.headers.get(h);
    if (v) out.set(h, v);
  }
  return new Response(res.body, { status: res.status, headers: out });
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE };
