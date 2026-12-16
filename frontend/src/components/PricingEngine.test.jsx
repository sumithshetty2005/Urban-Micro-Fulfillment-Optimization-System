/* @vitest-environment jsdom */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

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

import PricingEngine, {
  buildSimulatorPriceCurve,
  calculateDemandAttributions,
  formatNumber,
  predictBoundedDemand,
} from './PricingEngine';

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

  it('does not clamp counterfactual demand to observed training bounds', () => {
    const result = { prediction_log_min: Math.log1p(3), prediction_log_max: Math.log1p(900) };
    expect(predictBoundedDemand(Math.log1p(40), result)).toBeCloseTo(40);
    expect(predictBoundedDemand(-100, result)).toBe(0);
    expect(predictBoundedDemand(100, result)).toBeCloseTo(1_000_000);
  });

  it('decomposes the live demand change into eight additive Shapley contributions', () => {
    const result = calculateDemandAttributions({
      ...guardrailConflictResult,
      prediction_log_min: Math.log1p(20),
      prediction_log_max: Math.log1p(21),
    }, {
      price: 40,
      compPrice: 99,
      promo: 1,
      temp: 34,
      rain: 1,
      weekend: 1,
      festival: 0,
      holiday: 1,
      timeOfDay: 'Evening',
    });

    expect(result.contributions).toHaveLength(8);
    expect(result.contributions.reduce((sum, item) => sum + item.value, 0))
      .toBeCloseTo(result.demand - result.baselineDemand, 9);
    expect(result.contributions.some(item => item.value !== 0)).toBe(true);
  });

  it('anchors counterfactuals to the backend forecast instead of exploding on raw control coefficients', () => {
    const pricingData = {
      ...guardrailConflictResult,
      coefs: {
        ...guardrailConflictResult.coefs,
        beta_0: 12.436,
        beta_1: -0.3658,
        beta_2: 8.7,
        beta_3: 0.276,
      },
      baselines: { ...guardrailConflictResult.baselines, mean_comp_price: 16.49 },
      metrics: {
        ...guardrailConflictResult.metrics,
        current_price: 18.04,
        current_predicted_demand: 136,
      },
    };
    const result = calculateDemandAttributions(pricingData, {
      price: 21.37,
      compPrice: 16.48,
      promo: 0,
      temp: 32.8,
      rain: 1,
      weekend: 0,
      festival: 0,
      holiday: 0,
      timeOfDay: 'Evening',
    });

    expect(result.demand).toBeGreaterThan(0);
    expect(result.demand).toBeLessThan(1000);
    expect(result.contributions.some(item => item.value !== 0)).toBe(true);
    expect(result.contributions.reduce((sum, item) => sum + item.value, 0))
      .toBeCloseTo(result.demand - result.baselineDemand, 9);
  });

  it('builds a numerically sorted price sweep from the live simulator inputs', () => {
    const inputs = {
      price: 105,
      compPrice: 99,
      promo: 1,
      temp: 33,
      rain: 1,
      weekend: 0,
      festival: 0,
      holiday: 0,
      timeOfDay: 'Evening',
      inventory: 250,
    };
    const curve = buildSimulatorPriceCurve(guardrailConflictResult, inputs);
    const selectedPoint = curve.find(point => point.price === inputs.price);
    const simulation = calculateDemandAttributions(guardrailConflictResult, inputs);

    expect(curve.map(point => point.price)).toEqual([98, 100, 105, 120]);
    expect(selectedPoint.predicted_demand).toBeCloseTo(simulation.demand);
    expect(selectedPoint.predicted_revenue).toBeCloseTo(simulation.revenue);
    expect(selectedPoint.predicted_profit).toBeCloseTo(simulation.profit);
  });

  it('updates the live causal narrative when a What-If slider changes', async () => {
    const { container } = render(<PricingEngine currentUser={{ role: 'PRICING_ANALYST' }} />);

    await screen.findByText('Pricing guardrail conflict');
    expect(screen.getByText('Live Causal Summary')).toBeTruthy();

    const priceSlider = container.querySelector('input[type="range"]');
    fireEvent.change(priceSlider, { target: { value: '120' } });

    expect(screen.getByText(/Higher unit price/)).toBeTruthy();
    expect(screen.getByText((_, element) => (
      element.tagName === 'P' && element.textContent.includes('Net effect: projected demand shifts by')
    ))).toBeTruthy();
  });

  it('sends scenario assistant requests with the updated simulator values and attributions', async () => {
    render(<PricingEngine currentUser={{ role: 'PRICING_ANALYST' }} />);

    await screen.findByText('Pricing guardrail conflict');
    screen.getByRole('button', { name: /Competitor drops price by 10%/ }).click();

    await vi.waitFor(() => {
      expect(apiFetchMock).toHaveBeenCalledWith('/api/pricing/strategy', expect.objectContaining({
        method: 'POST',
      }));
    });
    const [, options] = apiFetchMock.mock.calls.find(([url]) => url === '/api/pricing/strategy');
    const body = JSON.parse(options.body);
    expect(body.user_question).toMatch(/competitor drops its price by 10%/);
    expect(body.comp_price).toBeCloseTo(99);
    expect(Object.keys(body.xai_contributions)).toHaveLength(8);
  });
});
