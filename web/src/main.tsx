import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "./index.css";
import { api, setCsrf } from "./api";
import { Shell } from "./components/Shell";
import { Spinner } from "./components/ui";
import { Login } from "./pages/Login";
import { Overview } from "./pages/Overview";
import { Charts, Movers, NewReleases, Radar, Showcase, Updates } from "./pages/Discover";
import { AppSearch, Compare } from "./pages/Search";
import { AppByKey, AppDetail } from "./pages/AppDetail";
import { PublisherDetail, Publishers, StudioDetail, Studios, Transfers } from "./pages/Studios";
import { Opportunities, Pulse, Steam, Tags } from "./pages/Market";
import { Ads, XRay, XRayDetail } from "./pages/AdsXray";
import { IdeaDetail, Ideas, Playground } from "./pages/AI";
import { Alerts, ListDetail, Lists, Saved } from "./pages/Workspace";
import { Health, Settings } from "./pages/Admin";

const qc = new QueryClient({ defaultOptions: { queries: { staleTime: 60_000, retry: 1, refetchOnWindowFocus: false } } });

function NotFound() {
  return <div className="p-10 text-center text-ink-2">Page not found.</div>;
}

function App() {
  const [user, setUser] = useState<any>(undefined);
  useEffect(() => {
    document.documentElement.dataset.theme = localStorage.getItem("scout-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    api("/api/auth/me").then((u) => { setCsrf(u.csrf); setUser(u); }).catch(() => setUser(null));
    const out = () => { setUser(null); qc.clear(); };
    window.addEventListener("scout:logout", out);
    return () => window.removeEventListener("scout:logout", out);
  }, []);
  if (user === undefined) return <Spinner />;
  if (!user) return <Login onLogin={(u) => { setCsrf(u.csrf); setUser(u); }} />;
  return (
    <Shell user={user}>
      <Routes>
        <Route path="/" element={<Overview />} />
        <Route path="/radar" element={<Radar />} />
        <Route path="/new" element={<NewReleases />} />
        <Route path="/updates" element={<Updates />} />
        <Route path="/charts" element={<Charts />} />
        <Route path="/movers" element={<Movers />} />
        <Route path="/showcase" element={<Showcase />} />
        <Route path="/search" element={<AppSearch />} />
        <Route path="/compare" element={<Compare />} />
        <Route path="/apps/:id" element={<AppDetail />} />
        <Route path="/apps/:platform/:storeId" element={<AppByKey />} />
        <Route path="/studios" element={<Studios />} />
        <Route path="/studios/:id" element={<StudioDetail />} />
        <Route path="/publishers" element={<Publishers />} />
        <Route path="/publishers/:slug" element={<PublisherDetail />} />
        <Route path="/transfers" element={<Transfers />} />
        <Route path="/pulse" element={<Pulse />} />
        <Route path="/opportunities" element={<Opportunities />} />
        <Route path="/tags" element={<Tags />} />
        <Route path="/steam" element={<Steam />} />
        <Route path="/ads" element={<Ads />} />
        <Route path="/xray" element={<XRay />} />
        <Route path="/xray/:id" element={<XRayDetail />} />
        <Route path="/ai" element={<Playground />} />
        <Route path="/ideas" element={<Ideas />} />
        <Route path="/ideas/:id" element={<IdeaDetail />} />
        <Route path="/lists" element={<Lists />} />
        <Route path="/lists/:id" element={<ListDetail />} />
        <Route path="/saved" element={<Saved />} />
        <Route path="/alerts" element={<Alerts />} />
        <Route path="/health" element={<Health user={user} />} />
        <Route path="/settings" element={<Settings user={user} />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Shell>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={qc}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
