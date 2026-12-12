/* @vitest-environment jsdom */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';

const { apiFetchMock, saveTokensMock, onAuthenticatedMock } = vi.hoisted(() => ({
  apiFetchMock: vi.fn(),
  saveTokensMock: vi.fn(),
  onAuthenticatedMock: vi.fn(),
}));

vi.mock('../api/client', () => ({
  apiFetch: apiFetchMock,
  readApiResponse: async response => response.payload,
  saveTokens: saveTokensMock,
}));

import LoginScreen from './LoginScreen';

describe('LoginScreen authentication handoff', () => {
  beforeEach(() => {
    vi.stubEnv('VITE_ENABLE_DEMO_LOGIN', 'true');
    vi.stubEnv('VITE_DEMO_USER_PASSWORD', 'DemoPass123!');
    apiFetchMock.mockResolvedValue({
      ok: true,
      payload: { access_token: 'access-token', refresh_token: 'refresh-token', user: { role: 'PRICING_ANALYST' } },
    });
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllEnvs();
    vi.clearAllMocks();
  });

  it('submits entered credentials and hands the authenticated user to the existing app', async () => {
    render(<LoginScreen onAuthenticated={onAuthenticatedMock} />);
    fireEvent.change(screen.getByLabelText('Work email'), { target: { value: 'analyst@urbanmfc.io' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'secret-password' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));

    await waitFor(() => expect(onAuthenticatedMock).toHaveBeenCalledWith({ role: 'PRICING_ANALYST' }));
    expect(apiFetchMock).toHaveBeenCalledWith('/api/auth/login', expect.objectContaining({ method: 'POST' }));
    expect(saveTokensMock).toHaveBeenCalledWith(expect.objectContaining({ access_token: 'access-token' }));
  });

  it.each([
    ['Demo: Pricing Analyst', 'analyst@demo.urbanmfc.io'],
    ['Demo: Dispatcher', 'dispatcher@demo.urbanmfc.io'],
    ['Demo: Read-Only Viewer', 'viewer@demo.urbanmfc.io'],
  ])('immediately submits the %s demo account', async (roleLabel, expectedEmail) => {
    render(<LoginScreen onAuthenticated={onAuthenticatedMock} />);
    fireEvent.click(screen.getByRole('button', { name: roleLabel }));

    await waitFor(() => expect(onAuthenticatedMock).toHaveBeenCalled());
    const submittedBody = apiFetchMock.mock.calls[0][1].body;
    expect(submittedBody.get('username')).toBe(expectedEmail);
    expect(submittedBody.get('password')).toBe('DemoPass123!');
  });

  it('switches to account creation and submits the registration fields', async () => {
    render(<LoginScreen onAuthenticated={onAuthenticatedMock} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Create account' }));
    fireEvent.change(screen.getByLabelText('Work email'), { target: { value: 'new@urbanmfc.io' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'new-password' } });
    fireEvent.change(screen.getByLabelText('Workspace (tenant_id)'), { target: { value: 'mfc_test' } });
    fireEvent.change(screen.getByLabelText('Role'), { target: { value: 'DISPATCHER' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }));

    await waitFor(() => expect(onAuthenticatedMock).toHaveBeenCalled());
    expect(apiFetchMock).toHaveBeenCalledWith('/api/auth/register', expect.objectContaining({
      method: 'POST',
      body: JSON.stringify({
        email: 'new@urbanmfc.io',
        password: 'new-password',
        tenant_id: 'mfc_test',
        role: 'DISPATCHER',
      }),
    }));
    expect(screen.queryByRole('button', { name: 'Demo: Pricing Analyst' })).toBeNull();
  });
});
