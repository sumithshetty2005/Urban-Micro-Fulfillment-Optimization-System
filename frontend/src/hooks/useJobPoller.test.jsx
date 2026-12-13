/* @vitest-environment jsdom */
import React, { useEffect } from 'react';
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const { apiFetchMock } = vi.hoisted(() => ({ apiFetchMock: vi.fn() }));

vi.mock('../api/client', () => ({
  apiFetch: apiFetchMock,
  readApiResponse: async response => response.payload,
}));

import useJobPoller from './useJobPoller';

function PollerHarness() {
  const { runJob, job } = useJobPoller({ timeoutMs: 20000 });

  useEffect(() => {
    runJob('/api/pricing/optimize', {}).catch(() => {});
  }, [runJob]);

  return <div>{job?.status || 'idle'}</div>;
}

describe('useJobPoller', () => {
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it('polls every 2 seconds and retries a 429 after a 3-second backoff', async () => {
    vi.useFakeTimers();
    let statusRequests = 0;
    apiFetchMock.mockImplementation((url, options) => {
      if (options?.method === 'POST') {
        return Promise.resolve({ ok: true, status: 202, payload: { job_id: 'job-1' } });
      }
      statusRequests += 1;
      if (statusRequests === 1) return Promise.resolve({ ok: false, status: 429 });
      return Promise.resolve({ ok: true, status: 200, payload: { status: 'SUCCESS', result: {} } });
    });

    render(<PollerHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(apiFetchMock).toHaveBeenCalledTimes(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1999);
    });
    expect(statusRequests).toBe(0);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(statusRequests).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2999);
    });
    expect(statusRequests).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(statusRequests).toBe(2);
    expect(screen.getByText('SUCCESS')).toBeTruthy();
  });
});
