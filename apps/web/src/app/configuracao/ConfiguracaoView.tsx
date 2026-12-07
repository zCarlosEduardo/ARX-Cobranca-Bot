"use client";
// Layout: cabeçalho com a ligação ao banco (de onde a tela lê e quando gravou por último),
// lista de seções interna à página (não é menu de app) com o estado de cada uma, e o conteúdo ao lado.
// Tokens visuais: os do mockup interativo (arxconnect), em configuracao.css.
import { useCallback, useEffect, useState } from "react";
import { api, SAVED_EVENT, type Company, type Health, type Summary } from "./_lib/api";
import { Icon, ToastProvider, useLoad } from "./_lib/ui";
import { Empresas } from "./_sections/Empresas";
import { Grupos } from "./_sections/Grupos";
import { Assistente } from "./_sections/Assistente";
import { Atendentes } from "./_sections/Atendentes";
import { Regras } from "./_sections/Regras";
import { Sga } from "./_sections/Sga";

type SectionId = "empresas" | "grupos" | "assistente" | "atendentes" | "regras" | "sga";
type Theme = "light" | "dark";

const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;

function sectionList(companies: Company[] | null, s: Summary | null) {
  const activeCompanies = companies?.filter((c) => c.active).length ?? 0;
  return [
    { id: "empresas" as const, label: "Empresas", icon: "building", status: companies ? plural(activeCompanies, "ativa", "ativas") : "" },
    { id: "grupos" as const, label: "Grupos e números", icon: "users", status: s ? `${s.groups_active} de ${s.groups_total} ativos` : "" },
    { id: "assistente" as const, label: "Assistente de dados", icon: "bot", status: s ? `${s.assistant_name}, ${plural(s.assistant_active, "pessoa autorizada", "pessoas autorizadas")}` : "" },
    { id: "atendentes" as const, label: "Atendentes", icon: "headset", status: s ? (s.attendants_active ? plural(s.attendants_active, "ativo", "ativos") : "Nenhum cadastrado") : "" },
    { id: "regras" as const, label: "Regras de cobrança", icon: "sliders", status: s ? plural(s.config_set, "regra definida", "regras definidas") : "" },
    { id: "sga" as const, label: "Integração SGA", icon: "plug", status: s ? (s.sga_configured ? "Token configurado" : "Sem token") : "", warn: s ? !s.sga_configured : false },
  ];
}
const IDS: SectionId[] = ["empresas", "grupos", "assistente", "atendentes", "regras", "sga"];

/**
 * Tema: ?tema=escuro|claro na URL (o sistema que embute decide), senão a última escolha, senão o do sistema.
 * O sistema pai também pode trocar em tempo real: iframe.contentWindow.postMessage({ type: "tema", value: "escuro" }, origem).
 */
function initialTheme(): Theme {
  const q = new URLSearchParams(window.location.search).get("tema");
  if (q === "escuro" || q === "dark") return "dark";
  if (q === "claro" || q === "light") return "light";
  const saved = localStorage.getItem("cfg-tema");
  if (saved === "dark" || saved === "light") return saved;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}
const hhmm = (d: Date) => d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

export function ConfiguracaoView() {
  const [theme, setTheme] = useState<Theme | null>(null);
  const [section, setSection] = useState<SectionId>("empresas");
  const [cid, setCid] = useState<number | null>(null);
  const [lastSaved, setLastSaved] = useState<Date | null>(null);
  const { data: companies, error, reload } = useLoad(() => api<Company[]>("/companies"), []);
  const { data: health, error: healthErr, reload: reloadHealth } = useLoad(() => api<Health>("/status"), []);
  const { data: summary, reload: reloadSummary } = useLoad(() => (cid ? api<Summary>(`/companies/${cid}/summary`) : Promise.resolve(null)), [cid]);

  useEffect(() => {
    setTheme(initialTheme());
    const fromHash = () => {
      const h = window.location.hash.slice(1) as SectionId;
      if (IDS.includes(h)) setSection(h);
    };
    fromHash();
    const onMsg = (e: MessageEvent) => {
      if (e.data?.type === "tema") setTheme(e.data.value === "escuro" || e.data.value === "dark" ? "dark" : "light");
    };
    window.addEventListener("message", onMsg);
    window.addEventListener("hashchange", fromHash);
    return () => {
      window.removeEventListener("message", onMsg);
      window.removeEventListener("hashchange", fromHash);
    };
  }, []);

  // cada gravação confirmada pelo banco atualiza as contagens e o horário da última gravação
  const onSaved = useCallback(() => {
    setLastSaved(new Date());
    reloadSummary();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    window.addEventListener(SAVED_EVENT, onSaved);
    return () => window.removeEventListener(SAVED_EVENT, onSaved);
  }, [onSaved]);

  useEffect(() => {
    if (!companies?.length || cid) return;
    const q = Number(new URLSearchParams(window.location.search).get("empresa"));
    setCid(companies.find((c) => c.id === q)?.id ?? companies.find((c) => c.active)?.id ?? companies[0].id);
  }, [companies, cid]);

  const pickSection = (id: SectionId) => {
    setSection(id);
    history.replaceState(null, "", `${window.location.pathname}${window.location.search}#${id}`);
  };
  const toggleTheme = () => {
    const t = theme === "dark" ? "light" : "dark";
    setTheme(t);
    localStorage.setItem("cfg-tema", t);
  };

  const company = companies?.find((c) => c.id === cid);
  const sections = sectionList(companies, summary);
  const perCompany = section !== "empresas";

  return (
    <div className={`cfg ${theme === "dark" ? "dark" : ""}`} style={theme ? undefined : { visibility: "hidden" }}>
      <ToastProvider>
        <div className="wrap">
          <header className="page-h">
            <div>
              <h1>Configurações do bot</h1>
              <p className="db-line" aria-live="polite">
                {healthErr ? (
                  <><span className="dot off" aria-hidden="true" />Sem conexão com o banco. Confira se a config-api está rodando.
                    <button className="btn ghost sm" onClick={() => { reloadHealth(); reload(); }}><Icon name="refresh" />Tentar de novo</button></>
                ) : health ? (
                  <><span className="dot" aria-hidden="true" />Lendo e gravando no banco <b>{health.database}</b> em {health.host}
                    {lastSaved && <span className="saved">Última gravação às {hhmm(lastSaved)}</span>}</>
                ) : (
                  <><span className="dot wait" aria-hidden="true" />Conectando ao banco…</>
                )}
              </p>
            </div>
            <div className="h-actions">
              {companies && companies.length > 0 && (
                <label className="company-pick">
                  <span className="muted sm">Empresa</span>
                  <select className="inp" value={cid ?? ""} onChange={(e) => setCid(Number(e.target.value))}>
                    {companies.map((c) => <option key={c.id} value={c.id}>{c.name}{c.active ? "" : " (inativa)"}</option>)}
                  </select>
                </label>
              )}
              <button className="btn outline icon" onClick={toggleTheme} aria-label={theme === "dark" ? "Usar tema claro" : "Usar tema escuro"} title={theme === "dark" ? "Tema claro" : "Tema escuro"}>
                <Icon name={theme === "dark" ? "sun" : "moon"} />
              </button>
            </div>
          </header>

          <div className="layout">
            <nav className="secnav" aria-label="Seções da configuração">
              <ul role="tablist" aria-orientation="vertical">
                {sections.map((s) => (
                  <li key={s.id}>
                    <button role="tab" aria-selected={section === s.id} aria-controls="cfg-panel" onClick={() => pickSection(s.id)}>
                      <Icon name={s.icon} />
                      <span className="txt">
                        <span className="lb">{s.label}</span>
                        <span className={`st ${"warn" in s && s.warn ? "warn" : ""}`}>{s.status || " "}</span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </nav>

            <main id="cfg-panel" role="tabpanel" aria-label={sections.find((s) => s.id === section)?.label}>
              {perCompany && company && !company.active && (
                <div className="note" style={{ marginBottom: "1rem" }}>{company.name} está inativa: o que for salvo aqui fica guardado, mas o bot não atende essa empresa até ela ser reativada em Empresas.</div>
              )}
              {error && <div className="banner">{error}</div>}
              {!companies && !error && <div className="card"><div className="loading">Carregando…</div></div>}
              {companies && section === "empresas" && <Empresas companies={companies} reload={reload} />}
              {companies && perCompany && !cid && <div className="card"><div className="empty">Cadastre uma empresa em Empresas para configurar o resto.</div></div>}
              {cid && section === "grupos" && <Grupos key={cid} cid={cid} />}
              {cid && section === "assistente" && <Assistente key={cid} cid={cid} />}
              {cid && section === "atendentes" && <Atendentes key={cid} cid={cid} />}
              {cid && section === "regras" && <Regras key={cid} cid={cid} />}
              {cid && section === "sga" && <Sga key={cid} cid={cid} companyName={company?.name ?? ""} />}
            </main>
          </div>
        </div>
      </ToastProvider>
    </div>
  );
}
