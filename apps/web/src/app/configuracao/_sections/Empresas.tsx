"use client";
import { useState } from "react";
import { api, ApiError, type Company } from "../_lib/api";
import { Field, Icon, Modal, SectionHeader, StatusBadge, Switch, useConfirm, useToast } from "../_lib/ui";

type Form = { id?: number; name: string; slug: string; instance: string; storage_bucket: string; active: boolean };
const empty: Form = { name: "", slug: "", instance: "", storage_bucket: "", active: true };

export function Empresas({ companies, reload }: { companies: Company[]; reload: () => void }) {
  const toast = useToast();
  const confirm = useConfirm();
  const [form, setForm] = useState<Form | null>(null);
  const [err, setErr] = useState<{ msg: string; field?: string } | null>(null);
  const [busy, setBusy] = useState(false);

  // 0015: a mesma instância (número de WhatsApp) pode atender várias empresas
  const instances = [...new Set(companies.map((c) => c.instance))].sort((a, b) => a.localeCompare(b, "pt-BR"));
  const sharers = (instance: string, selfId?: number) =>
    companies.filter((c) => c.instance === instance.trim() && c.id !== selfId).map((c) => (c.active ? c.name : `${c.name} (inativa)`));

  const open = (c?: Company) => {
    setErr(null);
    setForm(c ? { id: c.id, name: c.name, slug: c.slug, instance: c.instance, storage_bucket: c.storage_bucket ?? "", active: c.active } : empty);
  };
  const save = async () => {
    if (!form) return;
    setBusy(true);
    setErr(null);
    try {
      const body = { name: form.name, slug: form.slug, instance: form.instance, storage_bucket: form.storage_bucket, active: form.active };
      if (form.id) await api(`/companies/${form.id}`, { method: "PATCH", body });
      else await api(`/companies`, { method: "POST", body });
      toast(form.id ? "Empresa salva" : "Empresa criada");
      setForm(null);
      reload();
    } catch (e) {
      const a = e as ApiError;
      setErr({ msg: a.message, field: a.field });
    } finally {
      setBusy(false);
    }
  };
  const toggle = async (c: Company) => {
    if (c.active && !(await confirm.ask(`Desativar ${c.name}?`, "Os fluxos param de atender essa empresa. Nada é apagado; dá para reativar depois.", "Desativar"))) return;
    try {
      await api(`/companies/${c.id}`, { method: "PATCH", body: { active: !c.active } });
      toast(c.active ? "Empresa desativada" : "Empresa reativada");
      reload();
    } catch (e) {
      toast((e as Error).message, "error");
    }
  };
  const set = (k: keyof Form, v: string | boolean) => setForm((f) => (f ? { ...f, [k]: v } : f));
  const fe = (f: string) => (err?.field === f ? err.msg : undefined);

  return (
    <div className="card">
      <SectionHeader title="Empresas" desc="Cada associação atendida pelo bot e a instância da Evolution que envia as mensagens dela.">
        <button className="btn default" onClick={() => open()}><Icon name="plus" />Nova empresa</button>
      </SectionHeader>
      <div className="scroll-x">
        <table className="tbl">
          <thead><tr><th>Empresa</th><th>Slug</th><th>Instância Evolution</th><th>Bucket</th><th>Status</th><th /></tr></thead>
          <tbody>
            {companies.map((c) => (
              <tr key={c.id} className={c.active ? "" : "off"}>
                <td><span className="name">{c.name}</span><span className="sub">#{c.id}</span></td>
                <td className="mono">{c.slug}</td>
                <td>
                  <span className="mono">{c.instance}</span>
                  {c.shared_with.length > 0 && (
                    <span className="sub">Número compartilhado com: {c.shared_with.map((o) => (o.active ? o.name : `${o.name} (inativa)`)).join(", ")}</span>
                  )}
                </td>
                <td className="mono">{c.storage_bucket ?? <span className="muted">—</span>}</td>
                <td><StatusBadge active={c.active} /></td>
                <td className="act">
                  <button className="btn ghost sm" onClick={() => open(c)}><Icon name="pencil" />Editar</button>
                  <button className={`btn sm ${c.active ? "destructive" : "outline"}`} onClick={() => toggle(c)}><Icon name="power" />{c.active ? "Desativar" : "Reativar"}</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!companies.length && <div className="empty">Nenhuma empresa cadastrada.</div>}
      </div>

      {form && (
        <Modal title={form.id ? "Editar empresa" : "Nova empresa"} onClose={() => setForm(null)}
          footer={<><button className="btn outline" onClick={() => setForm(null)}>Cancelar</button><button className="btn default" disabled={busy} onClick={save}>{busy ? "Salvando…" : "Salvar"}</button></>}>
          <div className="form">
            {err && !err.field && <div className="banner">{err.msg}</div>}
            <Field label="Nome" htmlFor="c-name" error={fe("name")}>
              <input id="c-name" className="inp" value={form.name} onChange={(e) => set("name", e.target.value)} autoFocus />
            </Field>
            <div className="two">
              <Field label="Slug" htmlFor="c-slug" hint="Minúsculas, números, - ou _" error={fe("slug")}>
                <input id="c-slug" className="inp mono" value={form.slug} onChange={(e) => set("slug", e.target.value)} />
              </Field>
              <Field label="Instância da Evolution" htmlFor="c-inst" error={fe("instance")}
                hint={sharers(form.instance, form.id).length
                  ? <>Número compartilhado com: {sharers(form.instance, form.id).join(", ")}. A empresa de cada mensagem sai do grupo onde ela chegou.</>
                  : "Escolha uma instância já usada ou digite o nome de uma nova, igual ao da Evolution."}>
                <input id="c-inst" className="inp mono" list="cfg-instancias" autoComplete="off" value={form.instance} onChange={(e) => set("instance", e.target.value)} />
                <datalist id="cfg-instancias">{instances.map((i) => <option key={i} value={i} />)}</datalist>
              </Field>
            </div>
            <Field label="Bucket de mídias" htmlFor="c-bucket" hint="Opcional. Vazio usa o bucket padrão." error={fe("storage_bucket")}>
              <input id="c-bucket" className="inp mono" value={form.storage_bucket} onChange={(e) => set("storage_bucket", e.target.value)} />
            </Field>
            <label className="check"><Switch checked={form.active} onChange={(v) => set("active", v)} label="Empresa ativa" />Empresa ativa</label>
          </div>
        </Modal>
      )}
      {confirm.node}
    </div>
  );
}
