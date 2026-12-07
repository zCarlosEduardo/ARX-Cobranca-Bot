"use client";
import { useEffect, useState } from "react";
import { api, ApiError, fmtPhone, type Attendant, type Participant } from "../_lib/api";
import { Field, Icon, Modal, SectionHeader, StatusBadge, Switch, useConfirm, useLoad, useToast } from "../_lib/ui";

type Form = { id?: number; mode: "pick" | "manual"; participant_id?: number; name: string; jid: string; lid: string; active: boolean };

function who(p: { jid: string | null; lid: string | null }) {
  return p.jid ? fmtPhone(p.jid) : p.lid ?? "";
}

export function Atendentes({ cid }: { cid: number }) {
  const toast = useToast();
  const confirm = useConfirm();
  const { data, error, reload } = useLoad(() => api<Attendant[]>(`/companies/${cid}/attendants`), [cid]);
  const [form, setForm] = useState<Form | null>(null);
  const [err, setErr] = useState<{ msg: string; field?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Participant[]>([]);

  useEffect(() => {
    if (!form || form.id || form.mode !== "pick") return;
    const t = setTimeout(() => {
      api<Participant[]>(`/companies/${cid}/participants?q=${encodeURIComponent(q)}`).then(setFound).catch(() => setFound([]));
    }, 250);
    return () => clearTimeout(t);
  }, [q, form, cid]);

  const open = (a?: Attendant) => {
    setErr(null);
    setQ("");
    setForm(a ? { id: a.id, mode: "pick", participant_id: a.participant_id, name: a.name ?? "", jid: a.jid ?? "", lid: a.lid ?? "", active: a.active } : { mode: "pick", name: "", jid: "", lid: "", active: true });
  };
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((f) => (f ? { ...f, [k]: v } : f));
  const save = async () => {
    if (!form) return;
    setBusy(true);
    setErr(null);
    try {
      if (form.id) await api(`/companies/${cid}/attendants/${form.id}`, { method: "PATCH", body: { name: form.name, active: form.active } });
      else
        await api(`/companies/${cid}/attendants`, {
          method: "POST",
          body: form.mode === "pick" ? { participant_id: form.participant_id, name: form.name, active: form.active } : { jid: form.jid, lid: form.lid, name: form.name, active: form.active },
        });
      toast(form.id ? "Atendente salvo" : "Atendente cadastrado");
      setForm(null);
      reload();
    } catch (e) {
      const a = e as ApiError;
      setErr({ msg: a.message, field: a.field });
    } finally {
      setBusy(false);
    }
  };
  const toggle = async (a: Attendant) => {
    if (a.active && !(await confirm.ask(`Desativar ${a.name ?? a.display_name ?? "atendente"}?`, "As próximas mensagens dessa pessoa passam a contar como de associado ou consultor.", "Desativar"))) return;
    try {
      await api(`/companies/${cid}/attendants/${a.id}`, { method: "PATCH", body: { active: !a.active } });
      toast(a.active ? "Atendente desativado" : "Atendente reativado");
      reload();
    } catch (e) {
      toast((e as Error).message, "error");
    }
  };
  const fe = (f: string) => (err?.field === f ? err.msg : undefined);

  return (
    <div className="card">
      <SectionHeader title="Atendentes" desc="Pessoas da equipe que respondem nos grupos. As mensagens delas entram no banco como de atendente, não de associado ou consultor.">
        <button className="btn default" onClick={() => open()}><Icon name="plus" />Novo atendente</button>
      </SectionHeader>
      {error && <div className="pad"><div className="banner">{error}</div></div>}
      {!data && !error && <div className="loading">Carregando…</div>}
      {data && (
        <div className="scroll-x">
          <table className="tbl">
            <thead><tr><th>Atendente</th><th>Número / LID</th><th>Nome no WhatsApp</th><th>Status</th><th /></tr></thead>
            <tbody>
              {data.map((a) => (
                <tr key={a.id} className={a.active ? "" : "off"}>
                  <td><span className="name">{a.name ?? <span className="muted">Sem nome</span>}</span></td>
                  <td><span className="mono">{who(a)}</span>{a.jid && a.lid && <span className="sub mono">{a.lid}</span>}</td>
                  <td>{a.display_name ?? <span className="muted">—</span>}</td>
                  <td><StatusBadge active={a.active} /></td>
                  <td className="act">
                    <button className="btn ghost sm" onClick={() => open(a)}><Icon name="pencil" />Editar</button>
                    <button className={`btn sm ${a.active ? "destructive" : "outline"}`} onClick={() => toggle(a)}><Icon name="power" />{a.active ? "Desativar" : "Reativar"}</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!data.length && <div className="empty">Nenhum atendente cadastrado.</div>}
        </div>
      )}

      {form && (
        <Modal title={form.id ? "Editar atendente" : "Novo atendente"} onClose={() => setForm(null)}
          footer={<><button className="btn outline" onClick={() => setForm(null)}>Cancelar</button>
            <button className="btn default" disabled={busy || (!form.id && form.mode === "pick" && !form.participant_id)} onClick={save}>{busy ? "Salvando…" : "Salvar"}</button></>}>
          <div className="form">
            {err && !["name", "jid", "lid"].includes(err.field ?? "") && <div className="banner">{err.msg}</div>}
            {!form.id && (
              <>
                <div className="seg" role="group" aria-label="Origem">
                  <button type="button" aria-pressed={form.mode === "pick"} onClick={() => set("mode", "pick")}>Escolher quem já falou no grupo</button>
                  <button type="button" aria-pressed={form.mode === "manual"} onClick={() => set("mode", "manual")}>Informar número</button>
                </div>
                {form.mode === "pick" ? (
                  <Field label="Buscar participante" htmlFor="a-q" hint="Nome, número ou LID de quem já mandou mensagem">
                    <input id="a-q" className="inp" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Digite para buscar" autoFocus />
                  </Field>
                ) : (
                  <div className="two">
                    <Field label="Número" htmlFor="a-jid" hint="DDI + DDD + número" error={fe("jid")}>
                      <input id="a-jid" className="inp mono" value={form.jid} onChange={(e) => set("jid", e.target.value)} placeholder="5562999990000" />
                    </Field>
                    <Field label="LID" htmlFor="a-lid" hint="Opcional" error={fe("lid")}>
                      <input id="a-lid" className="inp mono" value={form.lid} onChange={(e) => set("lid", e.target.value)} placeholder="123456789@lid" />
                    </Field>
                  </div>
                )}
                {form.mode === "pick" && (
                  <div className="checks" style={{ gridTemplateColumns: "1fr", maxHeight: "12rem", overflowY: "auto" }}>
                    {found.map((p) => (
                      <label key={p.id} className={`check box ${form.participant_id === p.id ? "on" : ""}`}>
                        <input type="radio" name="participant" checked={form.participant_id === p.id}
                          onChange={() => setForm((f) => (f ? { ...f, participant_id: p.id, name: f.name || p.display_name || "" } : f))} />
                        <span>{p.display_name ?? "Sem nome"}<small className="mono">{who(p)}</small></span>
                      </label>
                    ))}
                    {!found.length && <span className="hint">Ninguém encontrado.</span>}
                  </div>
                )}
              </>
            )}
            {form.id && <div className="note">Pessoa: <span className="mono">{who(form)}</span>. Para trocar a pessoa, desative e cadastre outra.</div>}
            <Field label="Nome do atendente" htmlFor="a-name" error={fe("name")}>
              <input id="a-name" className="inp" value={form.name} onChange={(e) => set("name", e.target.value)} />
            </Field>
            <label className="check"><Switch checked={form.active} onChange={(v) => set("active", v)} label="Ativo" />Ativo</label>
          </div>
        </Modal>
      )}
      {confirm.node}
    </div>
  );
}
