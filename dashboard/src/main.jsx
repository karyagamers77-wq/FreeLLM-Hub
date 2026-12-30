import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { getToken, setToken, usePoll } from "./api.js";
import { Agents, Dashboard, Logs, Models, Providers, Resources, Settings, Tasks } from "./pages.jsx";
import "./style.css";

const PAGES = {
  Dashboard, "AI Providers": Providers, Models, Agents, "Task Queue": Tasks,
  "Resource Monitor": Resources, Logs, Settings,
};

function App() {
  const current = () => decodeURIComponent(location.hash.slice(2)) || "Dashboard";
  const [page, setPage] = useState(current);
  useEffect(() => {
    const onHash = () => setPage(current());
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);
  const status = usePoll("status");

  if (!getToken() || status.error?.status === 401) {
    return (
      <form className="login" onSubmit={(e) => { e.preventDefault(); setToken(e.target.token.value.trim()); location.reload(); }}>
        <h1>FreeLLM-Hub</h1>
        <label>Access token (data/token.txt)<input name="token" type="password" required autoFocus /></label>
        <button>Open dashboard</button>
        {status.error?.status === 401 && getToken() && <p className="bad">Token rejected.</p>}
      </form>
    );
  }
  const Page = PAGES[page] || Dashboard;
  return (
    <>
      <nav>
        <b>FreeLLM-Hub</b>
        {Object.keys(PAGES).map((name) => (
          <a key={name} href={"#/" + name} aria-current={name === page ? "page" : undefined}>{name}</a>
        ))}
      </nav>
      <main>
        <h1>{PAGES[page] ? page : "Dashboard"}</h1>
        {status.error && <p className="bad" role="alert">API unreachable: {status.error.message}</p>}
        <Page status={status.data} />
      </main>
    </>
  );
}

createRoot(document.getElementById("root")).render(<App />);
