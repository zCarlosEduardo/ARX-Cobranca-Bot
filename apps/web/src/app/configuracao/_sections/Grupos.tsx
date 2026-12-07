"use client";
import { useState } from "react";
import { api, ApiError, fmtPhone, ROLE_INFO, ROLES, type Group, type Role } from "../_lib/api";
import { Field, Icon, Modal, SectionHeader, StatusBadge, Switch, useConfirm, useLoad, useToast } from "../_lib/ui";

type Form = { id?: number; kind: "group" | "direct"; name: string; group_jid: string; alt_jid: string; roles: Role[]; mode: "shadow" | "active"; active: boolean };

export function ModeBadge({ mode }: { mode: Group["mode"] }) {
  return mode === "active" ? <span className="badge blue">Respondendo</span> : <span className="badge yellow">Sombra</span>;
}
export function RoleChips({ roles }: { roles: Role[] }) {
  return <div className="chips">{roles.map((r) => <span key={r} className="badge secondary">{ROLE_INFO[r]?.label ?? r}</span>)}</div>;
}

export function Grupos({ cid }: { cid: number }) {
  const toast = useToast();
  const confirm = useConfirm();
  const { data, error, reload } = useLoad(() => api<Group[]>(`/companies/${cid}/groups`), [cid]);
  const [form, setForm] = useState<Form | null>(null);
  const [err, setErr] = useState<{ msg: string; field?: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const open = (g?: Group) => {
    setErr(null);
    setForm(
      g
        ? { id: g.id, kind: g.kind, name: g.name ?? "", group_jid: g.group_jid, alt_jid: g.alt_jid ?? "", roles: g.roles, mode: g.mode, active: g.active }
        : { kind: "group", name: "", group_jid: "", alt_jid: "", roles: ["support"], mode: "shadow", active: true },
    );
  };
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((f) => (f ? { ...f, [k]: v } : f));
  const setKind = (kind: Form["kind"]) =>
    setForm((f) => (f ? { ...f, kind, roles: kind === "direct" ? [f.roles.includes("assistant") ? "assistant" : "support"] : f.roles, alt_jid: kind === "group" ? "" : f.alt_jid } : f));
  const toggleRole = (r: Role) =>
    setForm((f) => {
      if (!f) return f;
      if (f.kind === "direct") return { ...f, roles: [r] };
      const has = f.roles.includes(r);
      return { ...f, roles: has ? f.roles.filter((x) => x !== r) : [...f.roles, r] };
    });

  const save = async () => {
    if (!form) return;
    setBusy(true);
    setErr(null);
    try {
      const body = { kind: form.kind, name: form.name, group_jid: form.group_jid, alt_jid: form.kind === "direct" ? form.alt_jid : null, roles: form.roles, mode: form.mode, active: form.active };
      if (form.id) await api(`/companies/${cid}/groups/${form.id}`, { method: "PATCH", body });
      else await api(`/companies/${cid}/groups`, { method: "POST", body });
      toast(form.id ? "Grupo salvo" : "Grupo cadastrado");
      setForm(null);
      reload();
    } catch (e) {
      const a = e as ApiError;
      setErr({ msg: a.message, field: a.field });
    } finally {
      setBusy(false);
    }
  };
  const toggle = async (g: Group) => {
    if (g.active && !(await confirm.ask(`Desativar ${g.name ?? g.group_jid}?`, "O bot deixa de ler e de enviar para esse grupo ou número. O histórico continua no banco.", "Desativar"))) return;
    try {
      await api(`/companies/${cid}/groups/${g.id}`, { method: "PATCH", body: { active: !g.active } });
      toast(g.active ? "Desativado" : "Reativado");
      reload();
    } catch (e) {
      toast((e as Error).message, "error");
    }
  };
  const fe = (f: string) => (err?.field === f ? err.msg : undefined);

  return (
    <div className="card">
      <SectionHeader title="Grupos e números" desc="Onde o bot lê solicitações e para onde encaminha cada tipo de caso. Em modo sombra ele lê e decide, mas não envia.">
        <button className="btn default" onClick={() => open()}><Icon name="plus" />Novo grupo ou número</button>
      </SectionHeader>
      {error && <div className="pad"><div className="banner">{error}</div></div>}
      {!data && !error && <div className="loading">Carregando…</div>}
      {data && (
        <div className="scroll-x">
          <table className="tbl">
            <thead><tr><th>Grupo ou número</th><th>Papéis</th><th>Modo</th><th>Status</th><th /></tr></thead>
            <tbody>
              {data.map((g) => (
                <tr key={g.id} className={g.active ? "" : "off"}>
                  <td style={{ minWidth: "16rem" }}>
                    <span className="name">{g.name ?? <span className="muted">Sem nome</span>}</span>
                    <span className="sub"><span className="badge outline" style={{ marginRight: ".375rem" }}>{g.kind === "group" ? "Grupo" : "Privado"}</span>
                      <span className="mono">{g.kind === "direct" ? fmtPhone(g.group_jid) : g.group_jid}</span>{g.alt_jid && <span className="mono"> / {g.alt_jid}</span>}</span>
                  </td>
                  <td><RoleChips roles={g.roles} /></td>
                  <td><ModeBadge mode={g.mode} /></td>
                  <td><StatusBadge active={g.active} /></td>
                  <td className="act">
                    <button className="btn ghost sm" onClick={() => open(g)}><Icon name="pencil" />Editar</button>
                    <button className={`btn sm ${g.active ? "destructive" : "outline"}`} onClick={() => toggle(g)}><Icon name="power" />{g.active ? "Desativar" : "Reativar"}</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!data.length && <div className="empty">Nenhum grupo cadastrado para esta empresa.</div>}
        </div>
      )}

      {form && (
        <Modal title={form.id ? "Editar grupo ou número" : "Novo grupo ou número"} onClose={() => setForm(null)}
          footer={<><button className="btn outline" onClick={() => setForm(null)}>Cancelar</button><button className="btn default" disabled={busy} onClick={save}>{busy ? "Salvando…" : "Salvar"}</button></>}>
          <div className="form">
            {err && !["name", "group_jid", "alt_jid", "roles"].includes(err.field ?? "") && <div className="banner">{err.msg}</div>}
            <div className="field">
              <span className="lbl">Tipo</span>
              <div className="seg" role="group" aria-label="Tipo">
                <button type="button" aria-pressed={form.kind === "group"} onClick={() => setKind("group")}>Grupo</button>
                <button type="button" aria-pressed={form.kind === "direct"} onClick={() => setKind("direct")}>Número direto (privado)</button>
              </div>
            </div>
            <Field label="Nome" htmlFor="g-name" error={fe("name")}>
              <input id="g-name" className="inp" value={form.name} onChange={(e) => set("name", e.target.value)} placeholder={form.kind === "group" ? "Ex.: Solicitações" : "Ex.: Fulano (privado)"} />
            </Field>
            {form.kind === "group" ? (
              <Field label="JID do grupo" htmlFor="g-jid" hint="Termina em @g.us. Aparece no Evolution em Grupos." error={fe("group_jid")}>
                <input id="g-jid" className="inp mono" value={form.group_jid} onChange={(e) => set("group_jid", e.target.value)} placeholder="120363000000000000@g.us" />
              </Field>
            ) : (
              <div className="two">
                <Field label="Número" htmlFor="g-jid" hint="DDI + DDD + número, ex.: 5562999990000" error={fe("group_jid")}>
                  <input id="g-jid" className="inp mono" value={form.group_jid} onChange={(e) => set("group_jid", e.target.value)} placeholder="5562999990000" />
                </Field>
                <Field label="LID (opcional)" htmlFor="g-lid" hint="Identificador @lid da mesma pessoa" error={fe("alt_jid")}>
                  <input id="g-lid" className="inp mono" value={form.alt_jid} onChange={(e) => set("alt_jid", e.target.value)} placeholder="123456789@lid" />
                </Field>
              </div>
            )}
            <div className="field">
              <span className="lbl">{form.kind === "direct" ? "Papel (um só no privado)" : "Papéis"}</span>
              <div className="checks">
                {(form.kind === "direct" ? (["support", "assistant"] as Role[]) : ROLES).map((r) => (
                  <label key={r} className={`check box ${form.roles.includes(r) ? "on" : ""}`}>
                    <input type={form.kind === "direct" ? "radio" : "checkbox"} name="roles" checked={form.roles.includes(r)} onChange={() => toggleRole(r)} />
                    <span>{ROLE_INFO[r].label}<small>{ROLE_INFO[r].help}</small></span>
                  </label>
                ))}
              </div>
              {fe("roles") && <span className="err">{fe("roles")}</span>}
            </div>
            <div className="two">
              <Field label="Modo" htmlFor="g-mode" hint="Sombra: lê e decide, não envia.">
                <select id="g-mode" className="inp" value={form.mode} onChange={(e) => set("mode", e.target.value as Form["mode"])}>
                  <option value="shadow">Sombra</option>
                  <option value="active">Respondendo</option>
                </select>
              </Field>
              <div className="field" style={{ justifyContent: "flex-end" }}>
                <label className="check" style={{ height: "2rem" }}><Switch checked={form.active} onChange={(v) => set("active", v)} label="Ativo" />Ativo</label>
              </div>
            </div>
          </div>
        </Modal>
      )}
      {confirm.node}
    </div>
  );
}
