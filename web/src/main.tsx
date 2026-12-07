import { type ComponentType, StrictMode, Suspense, lazy, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "./index.css";
import { api, setCsrf } from "./api";
import { STATIC } from "./brand";
import { Shell } from "./components/Shell";
import { Notice, Page, Spinner } from "./components/ui";
import { Login } from "./pages/Login";

// Pages load on first visit (one chunk per page file; ECharts and hls.js become shared chunks), so the first screen
// does not download every page.
function page<M, K extends keyof M>(load: () => Promise<M>, name: K) {
  return lazy(() => load().then((m) => ({ default: m[name] as ComponentType<any> })));
}
const overview = () => import("./pages/Overview");
const discover = () => import("./pages/Discover");
const search = () => import("./pages/Search");
const appDetail = () => import("./pages/AppDetail");
const studios = () => import("./pages/Studios");
const market = () => import("./pages/Market");
const adsXray = () => import("./pages/AdsXray");
const googleAds = () => import("./pages/GoogleAds");
const ai = () => import("./pages/AI");
const workspace = () => import("./pages/Workspace");
const admin = () => import("./pages/Admin");
const Overview = page(overview, "Overview");
const Radar = page(discover, "Radar");
const NewReleases = page(discover, "NewReleases");
const Updates = page(discover, "Updates");
const Charts = page(discover, "Charts");
const Movers = page(discover, "Movers");
const Showcase = page(discover, "Showcase");
const AppSearch = page(search, "AppSearch");
const Compare = page(search, "Compare");
const AppDetail = page(appDetail, "AppDetail");
const AppByKey = page(appDetail, "AppByKey");
const Studios = page(studios, "Studios");
const StudioDetail = page(studios, "StudioDetail");
const Publishers = page(studios, "Publishers");
const PublisherDetail = page(studios, "PublisherDetail");
const Transfers = page(studios, "Transfers");
const Pulse = page(market, "Pulse");
const Opportunities = page(market, "Opportunities");
const Tags = page(market, "Tags");
const Steam = page(market, "Steam");
const Ads = page(adsXray, "Ads");
const GoogleCompanies = page(googleAds, "GoogleCompanies");
const GoogleCompany = page(googleAds, "GoogleCompany");
const XRay = page(adsXray, "XRay");
const XRayDetail = page(adsXray, "XRayDetail");
const Playground = page(ai, "Playground");
const Ideas = page(ai, "Ideas");
const IdeaDetail = page(ai, "IdeaDetail");
const Lists = page(workspace, "Lists");
const ListDetail = page(workspace, "ListDetail");
const Saved = page(workspace, "Saved");
const Alerts = page(workspace, "Alerts");
const Health = page(admin, "Health");
const Settings = page(admin, "Settings");

const qc = new QueryClient({ defaultOptions: { queries: { staleTime: 60_000, retry: 1, refetchOnWindowFocus: false } } });

// The online version is read-only: these pages need the full app (its own database, Claude, the X-Ray tools).
function FullAppOnly({ title }: { title: string }) {
  return <Page title={title}><Notice>This page is part of the full app. The online version is read-only: it shows the collected market data, updated about every hour.</Notice></Page>;
}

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
      <Suspense fallback={<Spinner />}>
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
        <Route path="/ads/google" element={<GoogleCompanies />} />
        <Route path="/ads/google/:id" element={<GoogleCompany />} />
        <Route path="/xray" element={<XRay />} />
        <Route path="/xray/:id" element={<XRayDetail />} />
        <Route path="/ai" element={STATIC ? <FullAppOnly title="AI Playground" /> : <Playground />} />
        <Route path="/ideas" element={<Ideas />} />
        <Route path="/ideas/:id" element={<IdeaDetail />} />
        <Route path="/lists" element={STATIC ? <FullAppOnly title="Watchlists" /> : <Lists />} />
        <Route path="/lists/:id" element={STATIC ? <FullAppOnly title="Watchlists" /> : <ListDetail />} />
        <Route path="/saved" element={STATIC ? <FullAppOnly title="Saved Searches" /> : <Saved />} />
        <Route path="/alerts" element={STATIC ? <FullAppOnly title="Alerts" /> : <Alerts />} />
        <Route path="/health" element={<Health user={user} />} />
        <Route path="/settings" element={STATIC ? <FullAppOnly title="Settings & API" /> : <Settings user={user} />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
      </Suspense>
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
