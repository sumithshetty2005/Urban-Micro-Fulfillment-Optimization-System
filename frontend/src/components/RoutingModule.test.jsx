/* @vitest-environment jsdom */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

const { apiFetchMock, runJobMock } = vi.hoisted(() => ({
  apiFetchMock: vi.fn(),
  runJobMock: vi.fn(),
}));

vi.mock('../api/client', () => ({
  apiFetch: apiFetchMock,
  readApiResponse: async response => response.payload,
}));

vi.mock('../hooks/useJobPoller', () => ({
  default: () => ({ runJob: runJobMock, loading: false, job: null }),
}));

import RoutingModule from './RoutingModule';

const routingSnapshot = {
  routes: {
    driver_1: {
      stops: [
        { order_id: 'DEPOT', lat: 19.033, lng: 73.0297 },
        { order_id: 'ORDER_1', lat: 19.04, lng: 73.04, stop_number: 1, weight_kg: 2 },
      ],
      geometry: [[73.0297, 19.033], [73.04, 19.04]],
      total_weight_kg: 2,
      max_capacity_kg: 15,
      total_distance_km: 3.2,
    },
  },
  metrics: {
    depot: { name: 'Navi Mumbai Depot', lat: 19.033, lng: 73.0297 },
    total_distance_km: 3.2,
    total_weight_kg: 2,
  },
};

describe('RoutingModule full-view map', () => {
  beforeEach(() => {
    apiFetchMock.mockResolvedValue({ ok: true, status: 200, payload: routingSnapshot });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('portals the expanded map to the viewport and keeps map controls and legend available', async () => {
    render(<RoutingModule currentUser={{ role: 'VIEWER' }} />);

    fireEvent.click(await screen.findByRole('button', { name: 'Full View' }));

    const dialog = await screen.findByRole('dialog', { name: 'Navi Mumbai route map full view' });
    expect(dialog.parentElement).toBe(document.body);
    expect(dialog.className).toContain('z-[9999]');
    expect(dialog.querySelector('svg[viewBox]')).toBeTruthy();
    expect(within(dialog).getByText('Navi Mumbai Distribution Area')).toBeTruthy();
    expect(within(dialog).getByText(/19\.0330°N,\s*73\.0297°E/)).toBeTruthy();
    expect(within(dialog).getByRole('button', { name: 'Exit Full View' })).toBeTruthy();
    expect(within(dialog).getByRole('button', { name: 'Pan map up' })).toBeTruthy();
    expect(within(dialog).getByRole('button', { name: 'TRAFFIC' })).toBeTruthy();
    expect(within(dialog).getByRole('button', { name: 'driver 1' })).toBeTruthy();
    const mapSvg = dialog.querySelector('svg.transition-transform[viewBox]');
    const canvas = mapSvg.parentElement;
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue({
      width: 1280, height: 640, top: 0, right: 1280, bottom: 640, left: 0,
      x: 0, y: 0, toJSON: () => ({}),
    });
    fireEvent(window, new Event('resize'));
    await waitFor(() => expect(mapSvg.getAttribute('viewBox')).toBe('0 0 1280 640'));
    expect(apiFetchMock).toHaveBeenCalledWith('/api/routing/latest');
    expect(runJobMock).not.toHaveBeenCalled();

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Navi Mumbai route map full view' })).toBeNull());
  });

  it('closes the expanded map when the backdrop is clicked', async () => {
    render(<RoutingModule currentUser={{ role: 'VIEWER' }} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Full View' }));
    await screen.findByRole('dialog', { name: 'Navi Mumbai route map full view' });

    fireEvent.click(screen.getByRole('button', { name: 'Close full view' }));

    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Navi Mumbai route map full view' })).toBeNull());
  });
});
