/* @vitest-environment jsdom */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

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

import PricingEngine, { formatNumber, predictBoundedDemand } from './PricingEngine';

const guardrailConflictResult = {
  sku_id: 'SKU_001',
  optimal_price: 120,
  recommended_price: 120,
  unconstrained_optimal_price: 98,
  current_price: 100,
  floor_price: 120,
  ceiling_price: 90,
  expected_profit: 320,
  expected_margin: 0.166667,
  price_elasticity: -1.2,
  elasticity: -1.2,
  r_squared: 0.84,
  first_stage_f_stat: 18.2,
  elasticity_ci_low: -1.5,
  elasticity_ci_high: -0.9,
  estimation_method: '2SLS',
  unit_cost: 100,
  guardrail_audit: {
    binding_constraint: 'GUARDRAIL_CONFLICT',
    guardrail_conflict: true,
    guardrail_warning: 'GUARDRAIL_CONFLICT: Minimum margin floor exceeds daily delta cap',
    margin_floor: 120,
    daily_delta_max: 105,
    max_daily_delta: 0.05,
    competitor_ceiling: 90,
  },
  coefs: {
    beta_0: 3,
    beta_1: -1.2,
    beta_2: 0.2,
    beta_3: 0.1,
    beta_temp: 0.01,
    beta_rain: -0.1,
    beta_weekend: 0.2,
    beta_festival: 0.3,
    beta_holiday: 0.1,
    beta_tod_afternoon: 0.1,
    beta_tod_evening: 0.2,
    beta_tod_night: -0.1,
  },
  stats: {
    p_values: { Intercept: 0.01, Price: 0.02, Competitor_Price: 0.1, Promotion_Active: 0.03 },
    t_stats: { Intercept: 2.1, Price: -3.2, Competitor_Price: 1.2, Promotion_Active: 2.4 },
  },
  baselines: {
    mean_comp_price: 110,
    mean_promo: 0.1,
    mean_temp: 25,
    mean_rain: 0.2,
    mean_weekend: 0.3,
    mean_festival: 0.05,
    mean_holiday: 0.04,
    prop_afternoon: 0.25,
    prop_evening: 0.25,
    prop_night: 0.25,
  },
  metrics: {
    current_price: 100,
    optimal_price: 120,
    current_predicted_demand: 10,
    optimal_predicted_demand: 8,
    current_predicted_revenue: 1000,
    optimal_predicted_revenue: 960,
    current_predicted_profit: 0,
    optimal_predicted_profit: 320,
    profit_uplift: 320,
    profit_uplift_pct: 0,
  },
  curve: [
    { price: 98, predicted_demand: 10, predicted_revenue: 980, predicted_profit: 100 },
    { price: 100, predicted_demand: 9, predicted_revenue: 900, predicted_profit: 200 },
    { price: 120, predicted_demand: 8, predicted_revenue: 960, predicted_profit: 320 },
  ],
};

describe('PricingEngine guardrail-conflict result', () => {
  beforeEach(() => {
    apiFetchMock.mockResolvedValue({ ok: true, payload: { skus: ['SKU_001'] } });
    runJobMock.mockResolvedValue(guardrailConflictResult);
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    };
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('renders the conflict result and safety warning without throwing', async () => {
    render(<PricingEngine currentUser={{ role: 'PRICING_ANALYST' }} />);

    expect(await screen.findByText('Pricing guardrail conflict')).toBeTruthy();
    expect(screen.getByText(/prioritizes the safety floor/)).toBeTruthy();
    expect(
      screen.getByText((content, element) => element.tagName === 'P' && element.textContent === '₹120.00'),
    ).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Full View/ })).toBeNull();
  });

  it('loads viewer pricing snapshots with GET and disables the simulator controls', async () => {
    apiFetchMock.mockImplementation(url => Promise.resolve({
      ok: true,
      payload: url === '/api/skus' ? { skus: ['SKU_001'] } : guardrailConflictResult,
    }));

    render(<PricingEngine currentUser={{ role: 'VIEWER' }} />);

    expect(await screen.findByText('Pricing guardrail conflict')).toBeTruthy();
    expect(apiFetchMock).toHaveBeenCalledWith('/api/pricing/latest/SKU_001');
    expect(runJobMock).not.toHaveBeenCalled();
    expect(document.querySelector('fieldset[disabled]')).not.toBeNull();
  });

  it('formats missing or non-finite result fields safely', () => {
    expect(formatNumber(undefined)).toBe('—');
    expect(formatNumber(Number.NaN, 3)).toBe('—');
  });

  it('bounds simulated demand and marginal contribution calculations in log space', () => {
    const result = { prediction_log_min: Math.log1p(3), prediction_log_max: Math.log1p(900) };
    expect(predictBoundedDemand(100, result)).toBeCloseTo(900);
    expect(predictBoundedDemand(-100, result)).toBeCloseTo(3);
  });
});
