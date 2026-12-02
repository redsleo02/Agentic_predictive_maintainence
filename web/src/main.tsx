import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, NavLink, Route, Routes } from "react-router-dom";
import { api } from "./api";
import { useData } from "./components/common";
import { Dashboard } from "./pages/Dashboard";
import { Fleet } from "./pages/Fleet";
import { Inbox } from "./pages/Inbox";
import { Jobs } from "./pages/Jobs";
import { Machine } from "./pages/Machine";
import { Schedule } from "./pages/Schedule";
import "./styles.css";

function App() {
  const summary = useData(() => api.summary());
  const pending = summary.data ? summary.data.inbox.notification_drafts + summary.data.inbox.purchase_orders : 0;
  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">AeroComp</div>
        <div className="brand-sub">Connected Care · internal</div>
        <nav className="nav">
          <NavLink to="/" end>Overview</NavLink>
          <NavLink to="/fleet">Fleet &amp; customers</NavLink>
          <NavLink to="/jobs">Jobs</NavLink>
          <NavLink to="/schedule">Schedule</NavLink>
          <NavLink to="/inbox">Agent &amp; approvals {pending > 0 && <span className="badge-count">{pending}</span>}</NavLink>
        </nav>
      </aside>
      <main>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/fleet" element={<Fleet />} />
          <Route path="/machines/:id" element={<Machine />} />
          <Route path="/jobs" element={<Jobs />} />
          <Route path="/schedule" element={<Schedule />} />
          <Route path="/inbox" element={<Inbox onChange={summary.reload} />} />
          <Route path="*" element={<p>Page not found.</p>} />
        </Routes>
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
