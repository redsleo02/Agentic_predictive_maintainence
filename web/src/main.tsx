import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, NavLink, Route, Routes } from "react-router-dom";
import { api } from "./api";
import { useData } from "./components/common";
import { Dashboard } from "./pages/Dashboard";
import { Fleet } from "./pages/Fleet";
import { Inbox } from "./pages/Inbox";
import { Jobs } from "./pages/Jobs";
import { Kpis } from "./pages/Kpis";
import { Machine } from "./pages/Machine";
import { Schedule } from "./pages/Schedule";
import { Inventory } from "./pages/Inventory";
import { CustomerPicker, CustomerPortal } from "./pages/customer/CustomerPortal";
import "./styles.css";

function Root() {
  return (
    <Routes>
      <Route path="/customer" element={<CustomerPicker />} />
      <Route path="/customer/:cid/*" element={<CustomerPortal />} />
      <Route path="/*" element={<App />} />
    </Routes>
  );
}

function App() {
  const summary = useData(() => api.summary());
  const pending = summary.data ? summary.data.inbox.notification_drafts + summary.data.inbox.purchase_orders : 0;
  return (
    <div className="app">
      <aside className="sidebar">
        <img className="brand-logo" src="/brand/aerocomp-logo.png" alt="AeroComp AG" />
        <div className="brand-sub">Connected Care · service portal</div>
        <nav className="nav">
          <NavLink to="/" end>Overview</NavLink>
          <NavLink to="/kpis">KPI board</NavLink>
          <NavLink to="/fleet">Fleet &amp; customers</NavLink>
          <NavLink to="/jobs">Jobs</NavLink>
          <NavLink to="/schedule">Schedule</NavLink>
          <NavLink to="/parts">Spare parts</NavLink>
          <NavLink to="/inbox">Agent &amp; approvals {pending > 0 && <span className="badge-count">{pending}</span>}</NavLink>
        </nav>
        <p className="small muted" style={{ padding: "20px 10px" }}><a href="/customer">Customer portal (demo) →</a></p>
      </aside>
      <main>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/kpis" element={<Kpis />} />
          <Route path="/fleet" element={<Fleet />} />
          <Route path="/machines/:id" element={<Machine />} />
          <Route path="/jobs" element={<Jobs />} />
          <Route path="/schedule" element={<Schedule />} />
          <Route path="/parts" element={<Inventory />} />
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
      <Root />
    </BrowserRouter>
  </StrictMode>,
);
