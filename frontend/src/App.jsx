import React, { useState, useEffect } from 'react';
import PricingEngine from './components/PricingEngine';
import RoutingModule from './components/RoutingModule';
import LoginScreen from './components/LoginScreen';
import { apiFetch, clearTokens, readApiResponse } from './api/client';
import { 
  TrendingUp, 
  Map, 
  Database, 
  Cpu, 
  Activity, 
  Menu,
  ChevronLeft,
  LogOut
} from 'lucide-react';

export default function App() {
  const [activeTab, setActiveTab] = useState('pricing'); // 'pricing' or 'routing'
  const [backendStatus, setBackendStatus] = useState('connecting'); // 'connected', 'error', 'connecting'
  const [globalCounts, setGlobalCounts] = useState({ skus: 0, orders: 0, drivers: 0 });
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);
  const [currentUser, setCurrentUser] = useState(null);
  const [authLoading, setAuthLoading] = useState(true);
  const canAccessPricing = ['ADMIN', 'PRICING_ANALYST', 'VIEWER'].includes(currentUser?.role);
  const canAccessRouting = ['ADMIN', 'DISPATCHER', 'VIEWER'].includes(currentUser?.role);
  const roleLabel = {
    ADMIN: 'Admin',
    PRICING_ANALYST: 'Pricing Analyst',
    DISPATCHER: 'Dispatcher',
    VIEWER: 'Read-Only Viewer',
  }[currentUser?.role] || currentUser?.role;
  const defaultTab = currentUser?.role === 'DISPATCHER' ? 'routing' : 'pricing';
  const visibleTab = activeTab === 'pricing'
    ? (canAccessPricing ? 'pricing' : defaultTab)
    : (canAccessRouting ? 'routing' : defaultTab);

  useEffect(() => {
    setActiveTab(defaultTab);
  }, [defaultTab]);

  useEffect(() => {
    const expired = () => { clearTokens(); setCurrentUser(null); };
    window.addEventListener('urban-mfc-session-expired', expired);
    if (sessionStorage.getItem('urban_mfc_access_token')) {
      apiFetch('/api/auth/me').then(async response => {
        if (!response.ok) throw new Error('Session expired');
        setCurrentUser(await readApiResponse(response));
      }).catch(expired).finally(() => setAuthLoading(false));
    } else setAuthLoading(false);
    return () => window.removeEventListener('urban-mfc-session-expired', expired);
  }, []);

  // Monitor API health and retrieve header stats
  useEffect(() => {
    // 1. Fetch SKUs list
    if (!currentUser) return;
    apiFetch('/api/skus')
      .then(async response => {
        if (!response.ok) throw new Error('Workspace status request failed');
        return readApiResponse(response);
      })
      .then(data => {
        setGlobalCounts(prev => ({ ...prev, skus: data.skus?.length || 0 }));
        setBackendStatus('connected');
      })
      .catch(() => {
        setBackendStatus('error');
      });
  }, [currentUser]);

  if (authLoading) return <div className="min-h-screen grid place-items-center text-sm text-slate-600">Checking secure session…</div>;
  if (!currentUser) return <LoginScreen onAuthenticated={setCurrentUser} />;
  if (!canAccessPricing && !canAccessRouting) {
    return <div role="alert" className="min-h-screen grid place-items-center text-sm text-rose-700">Your account is not authorized to access this workspace.</div>;
  }

  return (
    <div className="app-shell flex h-screen overflow-hidden bg-[#FAFAFA] font-sans text-[#18181B]">
      {/* Sidebar Navigation */}
      <aside className={`app-sidebar transition-all duration-300 ${isSidebarCollapsed ? 'w-0 opacity-0 overflow-hidden' : 'w-64'} flex shrink-0 flex-col justify-between border-r border-[#EFE6E4] bg-[#FBF6F5]`}>
        
        {/* Brand Header */}
        <div>
          <div className="app-sidebar-header flex items-center justify-between gap-3 px-5 pb-4 pt-5">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-[#18181B] p-1.5 text-white">
                <Cpu className="h-5 w-5" />
              </div>
              <div>
                <h1 className="text-sm font-bold tracking-tight text-[#18181B]">
                  Urban MFC
                </h1>
                <p className="mt-0.5 text-[10px] font-medium text-[#71717A]">
                  Optimizer workspace
                </p>
              </div>
            </div>
            <button 
              onClick={() => setIsSidebarCollapsed(true)} 
              className="flex items-center justify-center rounded-lg p-2 text-[#71717A] transition hover:bg-white hover:text-[#18181B]"
              title="Collapse Sidebar"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
          </div>

          <div className="px-5 pb-5">
            <div className="inline-flex max-w-full items-center gap-1.5 rounded-full bg-[#E8F0FE] px-3 py-1.5 text-[11px] font-medium text-[#2563EB]">
              <span className="truncate font-mono">{currentUser.tenant_id}</span>
              <span aria-hidden="true">·</span>
              <span className="whitespace-nowrap">{roleLabel}</span>
            </div>
          </div>

          {/* Navigation Links */}
          <nav className="app-sidebar-nav space-y-1 px-3">
            <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.12em] text-[#A1A1AA]">
              Workspace
            </p>
            
            {canAccessPricing && (
              <button
                onClick={() => setActiveTab('pricing')}
                className={`flex w-full items-center justify-between rounded-xl px-3 py-2.5 text-sm transition ${
                  visibleTab === 'pricing'
                    ? 'bg-[#EBF3FE] font-semibold text-[#18181B]'
                    : 'text-[#71717A] hover:bg-white/80 hover:text-[#18181B]'
                }`}
              >
                <div className="flex items-center gap-3">
                  <TrendingUp className={`h-4 w-4 transition ${visibleTab === 'pricing' ? 'text-[#3B82F6]' : 'text-[#71717A]'}`} />
                  <span>Pricing Elasticity</span>
                </div>
                {globalCounts.skus > 0 && (
                  <span className="rounded-full bg-white px-2 py-0.5 font-mono text-[10px] font-semibold tabular-nums text-[#52525B]">
                    {globalCounts.skus}
                  </span>
                )}
              </button>
            )}

            {canAccessRouting && (
              <button
                onClick={() => setActiveTab('routing')}
                className={`flex w-full items-center justify-between rounded-xl px-3 py-2.5 text-sm transition ${
                  visibleTab === 'routing'
                    ? 'bg-[#EBF3FE] font-semibold text-[#18181B]'
                    : 'text-[#71717A] hover:bg-white/80 hover:text-[#18181B]'
                }`}
              >
                <div className="flex items-center gap-3">
                  <Map className={`h-4 w-4 transition ${visibleTab === 'routing' ? 'text-[#3B82F6]' : 'text-[#71717A]'}`} />
                  <span>Logistics & Routing</span>
                </div>
                {globalCounts.orders > 0 && (
                  <span className="rounded-full bg-white px-2 py-0.5 font-mono text-[10px] font-semibold tabular-nums text-[#52525B]">
                    {globalCounts.orders}
                  </span>
                )}
              </button>
            )}
          </nav>
        </div>

        {/* Lower Metadata Info */}
        <div className="app-sidebar-footer space-y-4 border-t border-[#EFE6E4] p-4">
          
          {/* Health Status Indicator */}
          <div className="flex items-center justify-between rounded-xl border border-[#EFE6E4] bg-white/80 p-3">
            <div className="flex items-center gap-2">
              <Database className="h-3.5 w-3.5 text-[#71717A]" />
              <span className="text-[11px] font-medium text-[#71717A]">Workspace API</span>
            </div>
            
            <div className="flex items-center gap-1.5">
              <span className={`h-2 w-2 rounded-full ${
                backendStatus === 'connected' 
                  ? 'bg-emerald-500 animate-pulse' 
                  : backendStatus === 'connecting'
                  ? 'bg-amber-500'
                  : 'bg-rose-500'
              }`} />
              <span className="text-[9px] font-semibold uppercase tracking-wide text-[#52525B]">
                {backendStatus === 'connected' ? 'Online' : backendStatus === 'connecting' ? 'Syncing' : 'Offline'}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-3 px-2">
            <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-[#8B5CF6] text-xs font-semibold text-white">
              {currentUser.email?.charAt(0).toUpperCase() || 'U'}
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-semibold text-[#18181B]">{currentUser.email}</p>
              <p className="mt-0.5 truncate text-[10px] text-[#71717A]">{roleLabel}</p>
            </div>
            <button
              type="button"
              aria-label="Sign out"
              title="Sign out"
              onClick={() => { clearTokens(); setCurrentUser(null); }}
              className="rounded-lg p-2 text-[#71717A] transition hover:bg-white hover:text-[#18181B]"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>

          <div className="flex justify-between px-2 text-[9px] font-medium uppercase text-[#A1A1AA]">
            <span className="flex items-center gap-1">
              <Activity className="h-3 w-3 text-[#3B82F6]" />
              Operations
            </span>
            <span>v2.0</span>
          </div>

        </div>
      </aside>

      {/* Main Workspace Frame */}
      <main className="flex min-w-0 flex-1 flex-col overflow-hidden">
        
        {/* Global Dashboard Header */}
        <header className="app-header z-10 border-b border-[#EBEBEB] bg-white px-6 py-4 lg:px-8">
          <div className="flex min-h-10 items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            {isSidebarCollapsed && (
              <button 
                onClick={() => setIsSidebarCollapsed(false)} 
                className="flex items-center justify-center rounded-lg border border-[#E4E4E7] bg-white p-2 text-[#71717A] transition hover:text-[#18181B]"
                title="Expand Sidebar"
              >
                <Menu className="w-4 h-4" />
              </button>
            )}
            <div>
              <div className="flex items-center gap-2 text-[11px] font-medium text-[#A1A1AA]">
                <span>Pages</span>
                <span>/</span>
                <span className="text-[#71717A]">{visibleTab === 'pricing' ? 'Econometric Model' : 'CVRP Solver'}</span>
              </div>
              <h2 className="mt-1 text-xl font-semibold tracking-tight text-[#18181B]">
                {visibleTab === 'pricing' ? 'Revenue Optimizer' : 'Route Allocation'}
              </h2>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <div className={`flex items-center gap-2 rounded-full border border-[#E4E4E7] bg-white px-3 py-1.5 text-xs font-medium ${backendStatus === 'connected' ? 'text-[#3F3F46]' : 'text-[#71717A]'}`}>
              <span className={`h-2 w-2 rounded-full ${backendStatus === 'connected' ? 'bg-emerald-500 shadow-[0_0_0_3px_rgba(16,185,129,0.12)]' : backendStatus === 'connecting' ? 'bg-amber-400' : 'bg-rose-500'}`} />
              {backendStatus === 'connected' ? 'Operational' : backendStatus === 'connecting' ? 'Connecting' : 'Offline'}
            </div>
          </div>
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border border-[#E4E4E7] bg-[#F4F4F5] px-4 py-2 text-xs text-[#3F3F46]">
            <span className="font-semibold">{globalCounts.skus} active SKUs</span>
            <span aria-hidden="true" className="text-[#A1A1AA]">·</span>
            <span>{backendStatus === 'connected' ? 'Workspace data connected' : 'Workspace connection status is being checked'}</span>
            <span aria-hidden="true" className="text-[#A1A1AA]">·</span>
            <span>Optimization jobs run asynchronously</span>
          </div>
        </header>

        {/* Scrollable Viewport Frame */}
        <div className="app-content flex-1 overflow-y-auto p-5 sm:p-6 lg:p-8">

          {/* Render Active Module */}
          <div className="mx-auto max-w-7xl">
            {visibleTab === 'pricing' && canAccessPricing ? (
              <PricingEngine currentUser={currentUser} />
            ) : visibleTab === 'routing' && canAccessRouting ? (
              <RoutingModule 
                currentUser={currentUser}
                onDriversChange={(count) => setGlobalCounts(prev => ({ ...prev, drivers: count }))}
                onOrdersChange={(count) => setGlobalCounts(prev => ({ ...prev, orders: count }))}
              />
            ) : <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">This module is not available for your role.</div>}
          </div>
        </div>

      </main>

    </div>
  );
}
