import { useState } from "react";
import { api, usePoll } from "./api.js";

const Card = ({ label, children, meter }) => (
  <div className="card">
    <small>{label}</small>
    <strong>{children}</strong>
    {meter !== undefined && <progress max="100" value={meter} aria-label={label} />}
  </div>
);

function Table({ columns, rows, empty = "Nothing here yet." }) {
  if (!rows) return <p>Loading…</p>;
  if (!rows.length) return <p>{empty}</p>;
  return (
    <div className="scroll">
      <table>
        <thead><tr>{columns.map(([title]) => <th key={title}>{title}</th>)}</tr></thead>
        <tbody>{rows.map((row, i) => <tr key={row.id ?? row.name ?? row.route ?? i}>{columns.map(([title, cell]) => <td key={title}>{cell(row)}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

const cooldownColumns = [
  ["Provider", (c) => c.provider], ["Key", (c) => c.key], ["Model", (c) => c.model],
  ["Reason", (c) => <span className="bad">{c.reason}</span>], ["Seconds left", (c) => c.seconds],
];

const ramPercent = (r) => Math.round((r.ram_used_mb / r.ram_total_mb) * 100);
const gb = (mb) => (mb / 1024).toFixed(1) + " GB";

function Meters({ status }) {
  const r = status.resources;
  const { guard } = status;
  const problem = guard.critical ? "Critical RAM" : guard.waiting || guard.blocked;
  return (
    <>
      <Card label="CPU" meter={r.cpu}>{r.cpu.toFixed(0)}%</Card>
      <Card label="RAM used" meter={ramPercent(r)}>{gb(r.ram_used_mb)} / {gb(r.ram_total_mb)}</Card>
      <Card label="RAM available">{gb(r.ram_free_mb)}</Card>
      <Card label="Resource Guard">
        <span className={problem ? "bad" : "good"}>{problem ? "Holding: " + problem : "Ready"}</span>
      </Card>
    </>
  );
}

export function Dashboard({ status }) {
  if (!status) return <p>Loading…</p>;
  const last = status.last_request;
  return (
    <>
      <div className="cards">
        <Meters status={status} />
        <Card label="Active agent">{status.running.map((t) => t.agent).join(", ") || "none"}</Card>
        <Card label="Running / queued">{status.running.length} / {status.queued}</Card>
        <Card label="Last provider / model">{last ? `${last.provider} / ${last.model}` : "none yet"}</Card>
        <Card label="API">
          <span className={last && !last.status.startsWith("2") ? "bad" : "good"}>{last ? "last status " + last.status : "up"}</span>
        </Card>
        <Card label="Tokens in / out">{status.tokens.i} / {status.tokens.o}</Card>
        <Card label="Requests">{status.tokens.n}</Card>
        <Card label="Errors / rate limits">{status.tokens.errors} / {status.tokens.limited}</Card>
      </div>
      <h2>Cooldowns</h2>
      <Table columns={cooldownColumns} rows={status.cooldowns} empty="No provider is cooling down." />
    </>
  );
}

export function Providers() {
  const { data } = usePoll("providers");
  return (
    <>
      <p>Keys are read from <code>.env</code> and never sent to this page. Free tiers have quotas.</p>
      <Table rows={data} columns={[
        ["Provider", (p) => p.name], ["Base URL", (p) => p.base_url],
        ["Keys", (p) => (p.keys === null ? "not needed" : p.keys ? p.keys : <span className="bad">none ({p.key_env})</span>)],
        ["Models", (p) => p.models.join(", ")],
        ["State", (p) => (p.cooldowns.length ? <span className="bad">{p.cooldowns[0].reason}</span> : "ok")],
      ]} />
    </>
  );
}

export function Models() {
  const { data } = usePoll("models", 0);
  return (
    <>
      <p>A route is chosen by task type. Targets are tried left to right. Edit <code>providers.json</code> and restart to change them.</p>
      <Table rows={data} columns={[["Route", (m) => m.route], ["Fallback order", (m) => m.order.join(" → ")]]} />
    </>
  );
}

export function Agents() {
  const { data } = usePoll("agents", 0);
  return <Table rows={data} columns={[
    ["Agent", (a) => a.name], ["Integration", (a) => a.kind],
    ["Status", (a) => (a.installed ? <span className="good">installed</span> : a.supported ? "not installed" : <span className="bad">not supported here</span>)],
    ["Install / note", (a) => (a.installed ? a.note : a.note + " " + a.install)],
  ]} />;
}

export function Tasks() {
  const { data, reload } = usePoll("tasks");
  const agents = usePoll("agents", 0).data;
  const routes = usePoll("models", 0).data;
  const [error, setError] = useState("");
  const [log, setLog] = useState(null);
  const act = (promise) => promise.then(() => { setError(""); reload(); }, (e) => setError(e.message));

  function submit(e) {
    e.preventDefault();
    const form = e.target;
    const f = Object.fromEntries(new FormData(form));
    act(api("tasks", "POST", { ...f, priority: +f.priority, max_attempts: +f.max_attempts }).then(() => form.reset()));
  }
  function approve(t) {
    const ok = confirm(`Run ${t.agent} in ${t.workspace}?\n\nThe agent edits files and runs commands there without asking again. It is not sandboxed.\n\n${t.prompt}`);
    if (ok) act(api(`tasks/${t.id}/approve`, "POST"));
  }
  return (
    <>
      <form onSubmit={submit}>
        <label>Task<textarea name="prompt" rows="3" required /></label>
        <label>Agent<select name="agent" required>{agents?.filter((a) => a.installed).map((a) => <option key={a.name}>{a.name}</option>)}</select></label>
        <label>Route<select name="route">{routes?.map((r) => <option key={r.route}>{r.route}</option>)}</select></label>
        <label>Workspace folder<input name="workspace" defaultValue="default" required /></label>
        <label>Priority (-10 to 10)<input name="priority" type="number" min="-10" max="10" defaultValue="0" /></label>
        <label>Max attempts<input name="max_attempts" type="number" min="1" max="5" defaultValue="1" /></label>
        <button>Add task</button>
      </form>
      {error && <p className="bad" role="alert">{error}</p>}
      <h2>Queue and history</h2>
      <Table rows={data} columns={[
        ["#", (t) => t.id], ["Agent", (t) => t.agent], ["Task", (t) => t.prompt.slice(0, 80)],
        ["Priority", (t) => t.priority],
        ["Status", (t) => <>{t.status.replace("_", " ")}<br /><small>{t.note}</small></>],
        ["Actions", (t) => (
          <>
            {t.status === "awaiting_approval" && <button onClick={() => approve(t)}>Approve</button>}{" "}
            {["awaiting_approval", "queued", "running"].includes(t.status) && <button onClick={() => act(api(`tasks/${t.id}/cancel`, "POST"))}>Cancel</button>}{" "}
            <button onClick={() => api(`tasks/${t.id}/log`).then((r) => setLog({ id: t.id, text: r.log }), (e) => setError(e.message))}>Log</button>
          </>
        )],
      ]} />
      {log && <><h2>Log of task {log.id}</h2><pre>{log.text || "(empty)"}</pre></>}
    </>
  );
}

export function Resources({ status }) {
  if (!status) return <p>Loading…</p>;
  return <div className="cards"><Meters status={status} /></div>;
}

export function Logs() {
  const { data } = usePoll("logs");
  return <Table rows={data} empty="No requests yet." columns={[
    ["Time", (r) => new Date(r.ts * 1000).toLocaleString()], ["Provider", (r) => r.provider], ["Model", (r) => r.model],
    ["Status", (r) => <span className={r.status.startsWith("2") ? "good" : "bad"}>{r.status}</span>],
    ["In", (r) => r.tokens_in], ["Out", (r) => r.tokens_out], ["ms", (r) => r.ms],
  ]} />;
}

const LIMITS = {
  max_cpu: "Do not start an agent above this CPU %",
  min_free_mb: "Do not start an agent below this free RAM (MB)",
  critical_free_mb: "Stop the agent below this free RAM (MB)",
  agent_mem_mb: "Agent memory cap, Windows only (MB, 0 = off)",
  agent_cpu_percent: "Agent CPU cap, Windows only (%, 100 = off)",
};

export function Settings() {
  const { data } = usePoll("settings", 0);
  const [message, setMessage] = useState("");
  if (!data) return <p>Loading…</p>;
  function save(e) {
    e.preventDefault();
    const body = Object.fromEntries([...new FormData(e.target)].map(([k, v]) => [k, +v]));
    api("settings", "PUT", body).then(() => setMessage("Saved."), (err) => setMessage(err.message));
  }
  return (
    <form onSubmit={save}>
      {Object.entries(LIMITS).map(([key, label]) => (
        <label key={key}>{label}<input name={key} type="number" defaultValue={data[key]} required /></label>
      ))}
      <button>Save limits</button>
      <p role="status">{message}</p>
      <p>Listening on {data.host}:{data.port}. Workspaces: {data.workspaces}. Max active agents: {data.max_agents}.</p>
    </form>
  );
}
