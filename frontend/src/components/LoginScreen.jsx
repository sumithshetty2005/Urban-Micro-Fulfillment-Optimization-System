import React, { useState } from 'react';
import { ArrowUpRight, LockKeyhole, LoaderCircle, ShieldCheck } from 'lucide-react';
import pricingDashboard from '../assets/pricing_tab.png';
import { apiFetch, readApiResponse, saveTokens } from '../api/client';
import './LoginScreen.css';

export default function LoginScreen({ onAuthenticated }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [mode, setMode] = useState('signin');
  const [tenantId, setTenantId] = useState('mfc_navi_mumbai');
  const [role, setRole] = useState('VIEWER');

  const demoLoginEnabled = import.meta.env.VITE_ENABLE_DEMO_LOGIN === 'true';
  const demoPassword = import.meta.env.VITE_DEMO_USER_PASSWORD || 'DemoPass123!';
  const demoAccounts = [
    { email: 'analyst@demo.urbanmfc.io', label: 'Demo: Pricing Analyst' },
    { email: 'dispatcher@demo.urbanmfc.io', label: 'Demo: Dispatcher' },
    { email: 'viewer@demo.urbanmfc.io', label: 'Demo: Read-Only Viewer' },
  ];

  const submit = async (event, demoAccount = null) => {
    event?.preventDefault();
    const credentials = demoAccount || { email, password };
    if (credentials.email) setEmail(credentials.email);
    if (credentials.password || demoAccount) setPassword(credentials.password || demoPassword);
    setLoading(true);
    setError('');
    try {
      const creatingAccount = mode === 'signup' && !demoAccount;
      const response = creatingAccount
        ? await apiFetch('/api/auth/register', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email: credentials.email.trim().toLowerCase(), password: credentials.password, tenant_id: tenantId.trim() || 'mfc_navi_mumbai', role }),
        })
        : await apiFetch('/api/auth/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
          body: new URLSearchParams({
            username: credentials.email.trim().toLowerCase(),
            password: credentials.password || demoPassword,
          }),
        });
      const data = await readApiResponse(response);
      if (!response.ok) throw new Error(data.detail || (creatingAccount ? 'Account creation failed' : 'Sign-in failed'));
      saveTokens(data);
      onAuthenticated(data.user);
    } catch (err) {
      setError(err.message || 'Could not sign in. Try again.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="auth-landing grid min-h-screen grid-cols-1 bg-[#0B1120] lg:h-screen lg:grid-cols-2 lg:overflow-hidden">
      <section className="showcase-panel relative flex min-h-[560px] flex-col overflow-hidden bg-gradient-to-br from-[#0F172A] via-[#1E293B] to-[#1D4ED8] p-6 text-white sm:p-8 lg:h-full lg:min-h-0 lg:p-8 xl:p-10" aria-label="Urban MFC operations workspace">
        <div className="showcase-brand">
          <div className="showcase-brand-mark"><ShieldCheck aria-hidden="true" /></div>
          <div>
            <p className="showcase-brand-name">URBAN MFC</p>
            <p className="showcase-brand-caption">OPERATIONS WORKSPACE</p>
          </div>
        </div>

        <div className="showcase-copy">
          <p className="showcase-eyebrow">PRICING INTELLIGENCE · URBAN LOGISTICS</p>
          <h1>Price with confidence.<br />Deliver with precision.</h1>
          <p>Causal pricing and road-aware fulfillment, together in one operations workspace.</p>
        </div>

        <figure className="showcase-preview">
          <img
            src={pricingDashboard}
            alt="Urban MFC pricing elasticity dashboard preview"
            className="max-h-[340px] w-full object-contain"
          />
          <figcaption><span className="showcase-preview-dot" /> Pricing elasticity workspace</figcaption>
        </figure>
      </section>

      <section className="auth-panel flex items-center justify-center bg-white p-5 sm:p-8 lg:h-full lg:min-h-0 lg:overflow-hidden lg:p-6 xl:p-8" aria-labelledby="signin-title">
        <div className="auth-card max-w-md w-full rounded-2xl bg-white p-6">
          <div className="auth-brand">
            <div className="auth-brand-mark"><ShieldCheck aria-hidden="true" /></div>
            <div>
              <p className="auth-brand-name">URBAN MFC</p>
              <p className="auth-brand-caption">FULFILLMENT OPTIMIZATION</p>
            </div>
          </div>

          <div className="auth-mode-toggle" role="tablist" aria-label="Account access mode">
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'signin'}
              className={mode === 'signin' ? 'is-active' : ''}
              onClick={() => { setMode('signin'); setError(''); }}
            >Sign in</button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'signup'}
              className={mode === 'signup' ? 'is-active' : ''}
              onClick={() => { setMode('signup'); setError(''); }}
            >Create account</button>
          </div>

          <div className="auth-heading">
            <h1 id="signin-title">{mode === 'signup' ? 'Create your account' : 'Welcome back'}</h1>
            <p>{mode === 'signup' ? 'Join your Urban MFC workspace.' : 'Sign in to continue to your workspace.'}</p>
          </div>

          <form className="auth-form" onSubmit={submit}>
            <label className="auth-field">
              <span>Work email</span>
              <input
                autoComplete="email"
                type="email"
                required
                value={email}
                onChange={event => setEmail(event.target.value)}
                placeholder="you@company.com"
              />
            </label>
            <label className="auth-field">
              <span>Password</span>
              <div className="auth-password-wrap">
                <LockKeyhole aria-hidden="true" />
                <input
                  autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
                  type="password"
                  required
                  minLength={mode === 'signup' ? 8 : undefined}
                  value={password}
                  onChange={event => setPassword(event.target.value)}
                  placeholder="Enter your password"
                />
              </div>
            </label>

            {mode === 'signup' && (
              <>
                <label className="auth-field">
                  <span>Workspace (tenant_id)</span>
                  <input
                    type="text"
                    required
                    value={tenantId}
                    onChange={event => setTenantId(event.target.value)}
                  />
                </label>
                <label className="auth-field">
                  <span>Role</span>
                  <select className="auth-role-select" value={role} onChange={event => setRole(event.target.value)}>
                    <option value="PRICING_ANALYST">Pricing Analyst</option>
                    <option value="DISPATCHER">Dispatcher</option>
                    <option value="VIEWER">Read-Only Viewer</option>
                  </select>
                </label>
              </>
            )}

            {error && <p role="alert" className="auth-error">{error}</p>}

            <button disabled={loading} className="auth-submit" type="submit">
              {loading && <LoaderCircle aria-hidden="true" className="auth-spinner" />}
              {loading ? (mode === 'signup' ? 'Creating account…' : 'Signing in…') : (mode === 'signup' ? 'Create account' : 'Sign in')}
              {!loading && <ArrowUpRight aria-hidden="true" />}
            </button>

            {mode === 'signin' && demoLoginEnabled && (
              <div className="demo-access">
                <p>Explore a demo role</p>
                <div className="demo-role-list">
                  {demoAccounts.map(account => (
                    <button
                      key={account.email}
                      type="button"
                      disabled={loading}
                      onClick={() => submit(null, { ...account, password: demoPassword })}
                    >
                      {account.label}<ArrowUpRight aria-hidden="true" />
                    </button>
                  ))}
                </div>
              </div>
            )}
          </form>
          <p className="auth-card-footer"><LockKeyhole aria-hidden="true" /> Protected workspace</p>
        </div>
      </section>
    </main>
  );
}
