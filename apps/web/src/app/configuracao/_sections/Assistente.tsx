"use client";
import { useEffect, useState } from "react";
import { api, ApiError, fmtPhone, type AssistantInfo, type AssistantUser, type Group } from "../_lib/api";
import { Field, Icon, Modal, SectionHeader, StatusBadge, Switch, useConfirm, useLoad, useToast } from "../_lib/ui";

type Form = { id?: number; name: string; jid: string; lid: string; scope: "company" | "all"; notify: boolean; active: boolean };

export function Assistente({ cid }: { cid: number }) {
  const toast = useToast();
  const confirm = useConfirm();
  const { data, error, reload } = useLoad(() => api<AssistantInfo>(`/companies/${cid}/assistant`), [cid]);
  const [botName, setBotName] = useState("");
  const [nameErr, setNameErr] = useState<string | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [err, setErr] = useState<{ msg: string; field?: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { if (data) setBotName(data.name); }, [data]);

  const saveName = async () => {
    setNameErr(null);
    try {
      await api(`/companies/${cid}/assistant/name`, { method: "PUT", body: { name: botName } });
      toast(`Assistente agora se chama ${botName.trim()}`);
      reload();
    } catch (e) {
      setNameErr((e as Error).message);
    }
  };

  const open = (u?: AssistantUser) => {
    setErr(null);
    setForm(u ? { id: u.id, name: u.name ?? "", jid: u.jid?.split("@")[0] ?? "", lid: u.lid ?? "", scope: u.scope, notify: u.notify ?? true, active: u.active } : { name: "", jid: "", lid: "", scope: "company", notify: true, active: true });
  };
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((f) => (f ? { ...f, [k]: v } : f));
  const save = async () => {
    if (!form) return;
    setBusy(true);
    setErr(null);
    try {
      const body = { name: form.name, jid: form.jid, lid: form.lid, scope: form.scope, notify: form.notify, active: form.active };
      if (form.id) await api(`/companies/${cid}/assistant/users/${form.id}`, { method: "PATCH", body });
      else await api(`/companies/${cid}/assistant/users`, { method: "POST", body });
      toast(form.id ? "Pessoa salva" : "Pessoa autorizada");
      setForm(null);
      reload();
    } catch (e) {
      const a = e as ApiError;
      setErr({ msg: a.message, field: a.field });
    } finally {
      setBusy(false);
    }
  };
  const toggle = async (u: AssistantUser) => {
    if (u.active && !(await confirm.ask(`Tirar o acesso de ${u.name ?? fmtPhone(u.jid) ?? u.lid}?`, "A pessoa deixa de poder perguntar ao assistente, no grupo e no privado.", "Desativar"))) return;
    try {
      await api(`/companies/${cid}/assistant/users/${u.id}`, { method: "PATCH", body: { active: !u.active } });
      toast(u.active ? "Acesso desativado" : "Acesso reativado");
      reload();
    } catch (e) {
      toast((e as Error).message, "error");
    }
  };

  const directOf = (u: AssistantUser): Group | undefined => data?.directs.find((g) => g.group_jid === u.jid);
  const togglePrivate = async (u: AssistantUser) => {
    const g = directOf(u);
    try {
      if (g) {
        await api(`/companies/${cid}/groups/${g.id}`, { method: "PATCH", body: { active: !g.active } });
        toast(g.active ? "Privado bloqueado" : "Privado liberado");
      } else {
        await api(`/companies/${cid}/groups`, {
          method: "POST",
          body: { kind: "direct", name: `${u.name ?? fmtPhone(u.jid)} (assistente)`, group_jid: u.jid, alt_jid: u.lid ?? "", roles: ["assistant"], mode: "active", active: true },
        });
        toast("Privado liberado");
      }
      reload();
    } catch (e) {
      toast((e as Error).message, "error");
    }
  };

  const fe = (f: string) => (err?.field === f ? err.msg : undefined);
  if (error) return <div className="card"><div className="pad"><div className="banner">{error}</div></div></div>;
  if (!data) return <div className="card"><div className="loading">Carregando…</div></div>;
  const display = data.name;

  return (
    <div className="stack">
      <div className="card">
        <SectionHeader title="Nome do assistente" desc={<>Como as pessoas chamam o assistente de dados no grupo: “{display}, quantos boletos vencem hoje?”. No privado não precisa chamar pelo nome.</>} />
        <div className="pad" style={{ paddingTop: 0 }}>
          <div style={{ display: "flex", gap: ".5rem", alignItems: "flex-start", flexWrap: "wrap" }}>
            <div className="field" style={{ width: "16rem" }}>
              <input aria-label="Nome do assistente" className="inp" value={botName} onChange={(e) => setBotName(e.target.value)} aria-invalid={!!nameErr} />
              {nameErr ? <span className="err">{nameErr}</span> : <span className="hint">{data.name_is_default ? `Usando o padrão (${data.default_name}).` : `Padrão: ${data.default_name}.`}</span>}
            </div>
            <button className="btn default" disabled={!botName.trim() || botName.trim() === data.name} onClick={saveName}>Salvar nome</button>
          </div>
        </div>
      </div>

      <div className="card">
        <SectionHeader title="Quem pode perguntar" desc={<>Só essas pessoas recebem resposta do {display}. No grupo, chamando pelo nome; no privado, depois de liberar a conversa (cria um número direto com o papel Assistente).</>}>
          <button className="btn default" onClick={() => open()}><Icon name="plus" />Autorizar pessoa</button>
        </SectionHeader>
        <div className="scroll-x">
          <table className="tbl">
            <thead><tr><th>Pessoa</th><th>Número</th><th>LID</th><th>Enxerga</th><th>Privado</th><th>Avisos</th><th>Status</th><th /></tr></thead>
            <tbody>
              {data.users.map((u) => {
                const g = directOf(u);
                const priv = g?.active;
                return (
                  <tr key={u.id} className={u.active ? "" : "off"}>
                    <td><span className="name">{u.name ?? <span className="muted">Sem nome</span>}</span></td>
                    <td className="mono">{fmtPhone(u.jid) || <span className="muted">—</span>}</td>
                    <td className="mono">{u.lid ?? <span className="muted">—</span>}</td>
                    <td>{u.scope === "all" ? <span className="badge blue">Todas as empresas</span> : <span className="badge outline">Esta empresa</span>}</td>
                    <td>
                      {priv ? <span className="badge green">Liberado</span> : <span className="badge outline">Fechado</span>}
                    </td>
                    <td>{u.notify ? <span className="badge green" title="Resumo das 18h e alertas no privado">Recebe</span> : <span className="badge outline">Não recebe</span>}</td>
                    <td><StatusBadge active={u.active} /></td>
                    <td className="act">
                      <button className="btn ghost sm" disabled={!u.jid} title={u.jid ? "" : "Precisa do número para liberar o privado"} onClick={() => togglePrivate(u)}>
                        <Icon name="message" />{priv ? "Fechar privado" : "Liberar privado"}
                      </button>
                      <button className="btn ghost sm" onClick={() => open(u)}><Icon name="pencil" />Editar</button>
                      <button className={`btn sm ${u.active ? "destructive" : "outline"}`} onClick={() => toggle(u)}><Icon name="power" />{u.active ? "Desativar" : "Reativar"}</button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {!data.users.length && <div className="empty">Ninguém autorizado ainda. Sem ninguém aqui, o assistente não responde.</div>}
        </div>
        <div className="ft xs muted">
          “Todas as empresas” deixa a pessoa consultar dados de todas as empresas ativas; “Esta empresa”, só desta.
        </div>
      </div>

      {form && (
        <Modal title={form.id ? "Editar pessoa" : "Autorizar pessoa"} desc="Informe o número, o LID ou os dois. O LID aparece nas mensagens de grupo quando o WhatsApp esconde o número." onClose={() => setForm(null)}
          footer={<><button className="btn outline" onClick={() => setForm(null)}>Cancelar</button><button className="btn default" disabled={busy} onClick={save}>{busy ? "Salvando…" : "Salvar"}</button></>}>
          <div className="form">
            {err && !["name", "jid", "lid"].includes(err.field ?? "") && <div className="banner">{err.msg}</div>}
            <Field label="Nome" htmlFor="u-name" error={fe("name")}>
              <input id="u-name" className="inp" value={form.name} onChange={(e) => set("name", e.target.value)} autoFocus />
            </Field>
            <div className="two">
              <Field label="Número" htmlFor="u-jid" hint="DDI + DDD + número" error={fe("jid")}>
                <input id="u-jid" className="inp mono" value={form.jid} onChange={(e) => set("jid", e.target.value)} placeholder="5562999990000" />
              </Field>
              <Field label="LID" htmlFor="u-lid" hint="Ex.: 262676206903376@lid" error={fe("lid")}>
                <input id="u-lid" className="inp mono" value={form.lid} onChange={(e) => set("lid", e.target.value)} />
              </Field>
            </div>
            <div className="field">
              <span className="lbl">Enxerga</span>
              <div className="seg" role="group" aria-label="Escopo">
                <button type="button" aria-pressed={form.scope === "company"} onClick={() => set("scope", "company")}>Esta empresa</button>
                <button type="button" aria-pressed={form.scope === "all"} onClick={() => set("scope", "all")}>Todas as empresas</button>
              </div>
            </div>
            <label className="check"><Switch checked={form.notify} onChange={(v) => set("notify", v)} label="Receber avisos" />Receber no privado o resumo das 18h e os alertas (pedido parado, pico de cancelamentos)</label>
            <label className="check"><Switch checked={form.active} onChange={(v) => set("active", v)} label="Ativo" />Ativo</label>
          </div>
        </Modal>
      )}
      {confirm.node}
    </div>
  );
}
