/* @vitest-environment jsdom */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';

const { apiFetchMock, clearTokensMock } = vi.hoisted(() => ({
  apiFetchMock: vi.fn(),
  clearTokensMock: vi.fn(),
}));

vi.mock('./api/client', () => ({
  apiFetch: apiFetchMock,
  clearTokens: clearTokensMock,
  readApiResponse: async response => response.payload,
}));
vi.mock('./components/LoginScreen', () => ({
  default: ({ onAuthenticated }) => (
    <div>
      {['PRICING_ANALYST', 'DISPATCHER', 'VIEWER', 'ADMIN'].map(role => (
        <button
          key={role}
          onClick={() => onAuthenticated({ role, tenant_id: 'mfc_demo', email: `${role.toLowerCase()}@example.com` })}
        >
          Mock sign in as {role}
        </button>
      ))}
    </div>
  ),
}));
vi.mock('./components/PricingEngine', () => ({ default: () => <div>Protected pricing dashboard</div> }));
vi.mock('./components/RoutingModule', () => ({ default: () => <div>Protected routing dashboard</div> }));

import App from './App';

describe('App authentication boundary', () => {
  beforeEach(() => {
    sessionStorage.clear();
    clearTokensMock.mockClear();
    apiFetchMock.mockImplementation(url => Promise.resolve({
      ok: true,
      payload: url === '/api/auth/me'
        ? { role: 'VIEWER', tenant_id: 'mfc_demo', email: 'viewer@example.com' }
        : { skus: [] },
    }));
    vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1));
    vi.stubGlobal('cancelAnimationFrame', vi.fn());
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      clearRect: vi.fn(), beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(),
      stroke: vi.fn(), arc: vi.fn(), fill: vi.fn(),
    });
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it('keeps the dashboard protected until authentication and returns to sign-in on logout', async () => {
    render(<App />);
    expect(screen.queryByText('Protected pricing dashboard')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Mock sign in as VIEWER' }));
    expect(await screen.findByText('Protected pricing dashboard')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(await screen.findByRole('button', { name: 'Mock sign in as VIEWER' })).toBeTruthy();
  });

  it.each([
    ['PRICING_ANALYST', 'pricing', true, false],
    ['DISPATCHER', 'routing', false, true],
    ['VIEWER', 'pricing', true, true],
    ['ADMIN', 'pricing', true, true],
  ])('limits %s navigation to permitted modules and defaults to %s', async (role, defaultModule, pricingAllowed, routingAllowed) => {
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: `Mock sign in as ${role}` }));

    expect(await screen.findByText(`Protected ${defaultModule} dashboard`)).toBeTruthy();
    expect(Boolean(screen.queryByRole('button', { name: 'Pricing Elasticity' }))).toBe(pricingAllowed);
    expect(Boolean(screen.queryByRole('button', { name: 'Logistics & Routing' }))).toBe(routingAllowed);

    if (pricingAllowed && routingAllowed) {
      fireEvent.click(screen.getByRole('button', { name: 'Logistics & Routing' }));
      expect(await screen.findByText('Protected routing dashboard')).toBeTruthy();
      fireEvent.click(screen.getByRole('button', { name: 'Pricing Elasticity' }));
      expect(await screen.findByText('Protected pricing dashboard')).toBeTruthy();
    }
  });

  it.each([
    ['PRICING_ANALYST', 'pricing'],
    ['DISPATCHER', 'routing'],
    ['VIEWER', 'pricing'],
    ['ADMIN', 'pricing'],
  ])('restores a %s session to its default module after refresh', async (role, defaultModule) => {
    sessionStorage.setItem('urban_mfc_access_token', 'existing-token');
    apiFetchMock.mockResolvedValue({
      ok: true,
      payload: { role, tenant_id: 'mfc_demo', email: `${role.toLowerCase()}@example.com` },
    });

    render(<App />);
    expect(await screen.findByText(`Protected ${defaultModule} dashboard`)).toBeTruthy();
    await waitFor(() => expect(apiFetchMock).toHaveBeenCalledWith('/api/auth/me'));
  });
});
