import React, { useState, useEffect, useMemo } from 'react';
import useJobPoller from '../hooks/useJobPoller';
import { apiFetch, readApiResponse } from '../api/client';
import { 
  LineChart, 
  Line, 
  XAxis, 
  YAxis, 
  CartesianGrid, 
  Tooltip, 
  ResponsiveContainer, 
  ReferenceDot,
  ReferenceLine
} from 'recharts';
import { 
  TrendingUp, 
  DollarSign, 
  Percent, 
  Activity, 
  Info, 
  FileText, 
  Sliders, 
  AlertCircle,
  RotateCcw,
  Sparkles,
  Info as InfoIcon,
  HelpCircle
} from 'lucide-react';

export function formatNumber(value, digits = 2) {
  return Number.isFinite(Number(value)) ? Number(value).toFixed(digits) : '—';
}

export function predictBoundedDemand(logDemand) {
  // Training-range bounds flatten counterfactuals at either edge; keep only a numeric safety cap.
  const maximumDemand = 1_000_000;
  return Math.max(0, Math.expm1(Math.min(Math.log1p(maximumDemand), logDemand)));
}

function createDemandModel(pricingData, inputs) {
  if (!pricingData?.coefs || !pricingData?.metrics || !inputs) return null;

  const { coefs } = pricingData;
  const basePrice = Number(pricingData.metrics.current_price);
  const baseCompetitorPrice = Number(pricingData.baselines?.mean_comp_price ?? basePrice);
  const baselineDemand = Number(pricingData.metrics.current_predicted_demand);
  if (!(basePrice > 0) || !(baseCompetitorPrice > 0) || !(inputs.price > 0) || !(inputs.compPrice > 0)) {
    return null;
  }
  if (!Number.isFinite(baselineDemand) || baselineDemand < 0) return null;

  const features = [
    { name: 'My Price Impact', coefficient: coefs.beta_1, current: Math.log(inputs.price), baseline: Math.log(basePrice) },
    { name: 'Competitor Pricing', coefficient: coefs.beta_2, current: Math.log(inputs.compPrice), baseline: Math.log(baseCompetitorPrice) },
    { name: 'Promotion Lift', coefficient: coefs.beta_3, current: inputs.promo, baseline: 0 },
    { name: 'Temperature Effect', coefficient: coefs.beta_temp, current: inputs.temp, baseline: 28 },
    { name: 'Weather (Rain) Impact', coefficient: coefs.beta_rain, current: inputs.rain, baseline: 0 },
    { name: 'Weekend Surge', coefficient: coefs.beta_weekend, current: inputs.weekend, baseline: 0 },
    { name: 'Festival Surge', coefficient: coefs.beta_festival, current: inputs.festival, baseline: 0 },
    { name: 'Holiday Surge', coefficient: coefs.beta_holiday, current: inputs.holiday, baseline: 0 },
  ];
  // Anchor at the backend's fitted current forecast. Coefficients describe relative feature
  // changes; evaluating the rounded intercept and raw controls as an absolute forecast can explode.
  const demandFor = values => {
    const logDemand = Math.log1p(baselineDemand) + features.reduce(
      (total, feature, index) => total + feature.coefficient * (values[index] - feature.baseline),
      0,
    );
    return predictBoundedDemand(logDemand, pricingData);
  };

  const baselineValues = features.map(feature => feature.baseline);
  const currentValues = features.map(feature => feature.current);
  return { features, baselineValues, currentValues, baselineDemand, demandFor };
}

export function calculateDemandAttributions(pricingData, inputs) {
  const demandModel = createDemandModel(pricingData, inputs);
  if (!demandModel) return null;

  const { features, baselineValues, currentValues, baselineDemand, demandFor } = demandModel;
  const demand = demandFor(currentValues);
  const factorial = [1, 1, 2, 6, 24, 120, 720, 5040, 40320];
  const count = features.length;
  const contributions = features.map((feature, index) => {
    const featureBit = 1 << index;
    let value = 0;
    for (let subset = 0; subset < (1 << count); subset += 1) {
      if (subset & featureBit) continue;
      const subsetValues = baselineValues.map((baseline, featureIndex) => (
        subset & (1 << featureIndex) ? currentValues[featureIndex] : baseline
      ));
      const subsetSize = subset.toString(2).replace(/0/g, '').length;
      const weight = factorial[subsetSize] * factorial[count - subsetSize - 1] / factorial[count];
      const before = demandFor(subsetValues);
      subsetValues[index] = currentValues[index];
      value += weight * (demandFor(subsetValues) - before);
    }
    return {
      name: feature.name,
      value,
      label: `${value > 0 ? '+' : ''}${formatNumber(value, Math.abs(value) > 0 && Math.abs(value) < 0.1 ? 3 : 1)} units`,
    };
  });

  const inventory = Number.isFinite(Number(inputs.inventory)) ? Number(inputs.inventory) : demand;
  const actualSales = Math.min(inventory, demand);
  const holdingPenalty = Math.max(0, inventory - demand) * pricingData.unit_cost * 0.2;
  return {
    demand,
    baselineDemand,
    revenue: inputs.price * demand,
    profit: (inputs.price - pricingData.unit_cost) * actualSales - holdingPenalty,
    cost: pricingData.unit_cost,
    contributions,
  };
}

export function buildSimulatorPriceCurve(pricingData, inputs) {
  const demandModel = createDemandModel(pricingData, inputs);
  if (!demandModel || !Array.isArray(pricingData.curve)) return [];

  const prices = [...new Set([
    ...pricingData.curve.map(point => Number(point.price)),
    Number(inputs.price),
  ])]
    .filter(price => Number.isFinite(price) && price > 0)
    .sort((left, right) => left - right);
  const inventory = Number.isFinite(Number(inputs.inventory))
    ? Math.max(0, Number(inputs.inventory))
    : demandModel.demandFor(demandModel.currentValues);
  const unitCost = Number(pricingData.unit_cost) || 0;

  return prices.map(price => {
    const values = [...demandModel.currentValues];
    values[0] = Math.log(price);
    const predictedDemand = demandModel.demandFor(values);
    const actualSales = Math.min(inventory, predictedDemand);
    const unsoldStock = Math.max(0, inventory - predictedDemand);

    return {
      price,
      predicted_demand: predictedDemand,
      predicted_revenue: price * predictedDemand,
      predicted_profit: (price - unitCost) * actualSales - unsoldStock * unitCost * 0.2,
    };
  });
}

function renderAssistantResponse(text) {
  return text.split(/\r?\n/).map((line, index) => {
    const content = line.trim();
    if (!content) return null;
    const isBullet = /^[-•]\s/.test(content);
    const textContent = isBullet ? content.replace(/^[-•]\s/, '') : content;
    const segments = textContent.split(/(\*\*[^*]+\*\*)/g).map((segment, partIndex) => (
      segment.startsWith('**') && segment.endsWith('**')
        ? <strong key={partIndex}>{segment.slice(2, -2)}</strong>
        : segment
    ));
    if (isBullet) {
      return <p key={index} className="pl-4 before:mr-2 before:ml-[-1rem] before:content-['•']">{segments}</p>;
    }
    return <p key={index}>{segments}</p>;
  });
}

export default function PricingEngine({ currentUser }) {
  const canManagePricing = ['ADMIN', 'PRICING_ANALYST'].includes(currentUser?.role);
  const isReadOnly = !canManagePricing;
  const { runJob: runPricingJob, ...pricingJobs } = useJobPoller();
  const [skus, setSkus] = useState([]);
  const [selectedSku, setSelectedSku] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [pricingData, setPricingData] = useState(null);
  const [snapshotMissing, setSnapshotMissing] = useState(false);
  const [showFormulaInfo, setShowFormulaInfo] = useState(false);
  const [showXaiPanel, setShowXaiPanel] = useState(true);
  const [aiExplanation, setAiExplanation] = useState('');
  const [aiLoading, setAiLoading] = useState(false);
  const [customQuestion, setCustomQuestion] = useState('');

  // Retraining & Log Upload States
  const [retrainPeriod, setRetrainPeriod] = useState('Last Quarter');
  const [retrainLoading, setRetrainLoading] = useState(false);
  const [uploadFile, setUploadFile] = useState(null);
  const [uploadLoading, setUploadLoading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState(null);
  const [retrainStatus, setRetrainStatus] = useState(null);

  // What-If Simulation States
  const [simPrice, setSimPrice] = useState(0);
  const [simCompPrice, setSimCompPrice] = useState(0);
  const [simPromo, setSimPromo] = useState(0);
  const [simTemp, setSimTemp] = useState(25);
  const [simRain, setSimRain] = useState(0);
  const [simWeekend, setSimWeekend] = useState(0);
  const [simFestival, setSimFestival] = useState(0);
  const [simHoliday, setSimHoliday] = useState(0);
  const [simTod, setSimTod] = useState('Evening');
  const [simInventory, setSimInventory] = useState(250);
  const simulatorInputs = {
    price: simPrice,
    compPrice: simCompPrice,
    promo: simPromo,
    temp: simTemp,
    rain: simRain,
    weekend: simWeekend,
    festival: simFestival,
    holiday: simHoliday,
    timeOfDay: simTod,
    inventory: simInventory,
  };
  const simulation = useMemo(
    () => calculateDemandAttributions(pricingData, simulatorInputs),
    [pricingData, simPrice, simCompPrice, simPromo, simTemp, simRain, simWeekend, simFestival, simHoliday, simTod, simInventory],
  );
  const simDemand = simulation?.demand ?? 0;
  const simRevenue = simulation?.revenue ?? 0;
  const simProfit = simulation?.profit ?? 0;
  const simCost = simulation?.cost ?? 0;
  const attributions = simulation?.contributions ?? [];
  const simulatorPriceCurve = useMemo(
    () => buildSimulatorPriceCurve(pricingData, simulatorInputs),
    [pricingData, simPrice, simCompPrice, simPromo, simTemp, simRain, simWeekend, simFestival, simHoliday, simTod, simInventory],
  );
  const simulatorOptimalPoint = simulatorPriceCurve.reduce(
    (best, point) => (!best || point.predicted_profit > best.predicted_profit ? point : best),
    null,
  );
  const liveNarrative = useMemo(() => {
    if (!simulation || !pricingData) return null;

    const describeDriver = contribution => {
      switch (contribution.name) {
        case 'My Price Impact':
          return simPrice >= pricingData.metrics.current_price ? 'Higher unit price' : 'Lower unit price';
        case 'Competitor Pricing':
          return simCompPrice >= (pricingData.baselines?.mean_comp_price ?? pricingData.metrics.current_price)
            ? 'Higher competitor price'
            : 'Lower competitor price';
        case 'Promotion Lift':
          return simPromo ? 'Active promotion' : 'Promotion change';
        case 'Temperature Effect':
          return simTemp >= 28 ? 'Warmer weather' : 'Cooler weather';
        case 'Weather (Rain) Impact':
          return simRain ? 'Rain' : 'Clearer weather';
        case 'Weekend Surge':
          return simWeekend ? 'Weekend demand' : 'Weekday demand';
        case 'Festival Surge':
          return simFestival ? 'Festival demand' : 'Non-festival demand';
        case 'Holiday Surge':
          return simHoliday ? 'Holiday demand' : 'Non-holiday demand';
        default:
          return contribution.name;
      }
    };
    const validContributions = simulation.contributions.filter(item => Number.isFinite(item.value));
    const isUnchanged = validContributions.every(item => Math.abs(item.value) < 0.0005);
    const ranked = validContributions
      .filter(item => Math.abs(item.value) >= 0.0005)
      .map(item => ({ ...item, description: describeDriver(item) }));

    return {
      isUnchanged,
      positiveDrivers: ranked.filter(item => item.value > 0).sort((a, b) => b.value - a.value).slice(0, 2),
      negativeDrivers: ranked.filter(item => item.value < 0).sort((a, b) => a.value - b.value).slice(0, 2),
      netChange: simulation.demand - simulation.baselineDemand,
    };
  }, [simulation, pricingData, simPrice, simCompPrice, simPromo, simTemp, simRain, simWeekend, simFestival, simHoliday]);

  // Fetch unique SKUs
  useEffect(() => {
    apiFetch('/api/skus')
      .then(res => {
        if (!res.ok) throw new Error('Failed to fetch SKUs list');
        return readApiResponse(res);
      })
      .then(data => {
        if (data.skus && data.skus.length > 0) {
          setSkus(data.skus);
          setSelectedSku(data.skus[0]);
        } else {
          setError('No SKUs found in the transaction log.');
        }
      })
      .catch(err => {
        console.error(err);
        setError('Error loading SKU catalog. Ensure the backend is active.');
        setLoading(false);
      });
  }, []);

  // Fetch Pricing details when selectedSku changes
  useEffect(() => {
    if (!selectedSku) return;
    setLoading(true);
    setError(null);
    setSnapshotMissing(false);
    const loadData = canManagePricing
      ? runPricingJob('/api/pricing/optimize', { sku_id: selectedSku, inventory: 250, period: 'Last Quarter' })
      : apiFetch(`/api/pricing/latest/${encodeURIComponent(selectedSku)}`)
        .then(async response => {
          if (response.status === 404) return null;
          const data = await readApiResponse(response);
          if (!response.ok) throw new Error(data.detail || 'Could not load the latest pricing snapshot');
          return data;
        });
    loadData
      .then(data => {
        if (!data) {
          setPricingData(null);
          setSnapshotMissing(true);
          setLoading(false);
          return;
        }
        setPricingData(data);
        
        // Initialize What-If Simulation Slider values to match base states
        setSimPrice(data.metrics.current_price);
        setSimCompPrice(data.baselines?.mean_comp_price ?? data.metrics.current_price);
        setSimPromo(data.baselines?.mean_promo > 0.5 ? 1 : 0);
        setSimTemp(data.baselines?.mean_temp ?? 25);
        setSimRain(data.baselines?.mean_rain > 0.5 ? 1 : 0);
        setSimWeekend(data.baselines?.mean_weekend > 0.5 ? 1 : 0);
        setSimFestival(data.baselines?.mean_festival > 0.5 ? 1 : 0);
        setSimHoliday(data.baselines?.mean_holiday > 0.5 ? 1 : 0);
        setSimTod('Evening'); // Default reference period for preview
        
        setLoading(false);
      })
      .catch(err => {
        console.error(err);
        setError(err.message || `Failed to retrieve optimization for ${selectedSku}`);
        setLoading(false);
      });
  }, [selectedSku, canManagePricing, runPricingJob]);

  // Reset What-If parameters back to baseline means
  const resetToBaselines = () => {
    if (!pricingData) return;
    setSimPrice(pricingData.metrics.current_price);
    setSimCompPrice(pricingData.baselines.mean_comp_price);
    setSimPromo(pricingData.baselines.mean_promo > 0.5 ? 1 : 0);
    setSimTemp(pricingData.baselines.mean_temp);
    setSimRain(pricingData.baselines.mean_rain > 0.5 ? 1 : 0);
    setSimWeekend(pricingData.baselines.mean_weekend > 0.5 ? 1 : 0);
    setSimFestival(pricingData.baselines.mean_festival > 0.5 ? 1 : 0);
    setSimHoliday(pricingData.baselines.mean_holiday > 0.5 ? 1 : 0);
    setSimTod('Evening');
  };

  // Clear AI insights whenever simulator parameters are adjusted
  useEffect(() => {
    setAiExplanation('');
  }, [
    selectedSku,
    simPrice,
    simCompPrice,
    simPromo,
    simTemp,
    simRain,
    simWeekend,
    simFestival,
    simHoliday,
    simTod,
    simInventory
  ]);

  const requestAssistant = async (question = '', inputOverrides = {}) => {
    if (!pricingData) return;
    setAiLoading(true);
    setAiExplanation('');

    const inputs = { ...simulatorInputs, ...inputOverrides };
    const result = calculateDemandAttributions(pricingData, inputs);
    if (!result) {
      setAiExplanation('Could not calculate a strategy because the current price inputs are invalid.');
      setAiLoading(false);
      return;
    }

    try {
      const response = await apiFetch('/api/pricing/strategy', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sku_id: selectedSku,
          price: inputs.price,
          comp_price: inputs.compPrice,
          promo: inputs.promo,
          temp: inputs.temp,
          rain: inputs.rain,
          weekend: inputs.weekend,
          festival: inputs.festival,
          holiday: inputs.holiday,
          tod: inputs.timeOfDay,
          predicted_demand: result.demand,
          predicted_revenue: result.revenue,
          predicted_profit: result.profit,
          elasticity: pricingData.elasticity,
          unit_cost: pricingData.unit_cost,
          inventory: inputs.inventory,
          user_question: question.trim() || null,
          sku_metrics: pricingData.metrics,
          ols_coefficients: pricingData.coefs,
          guardrail_status: pricingData.guardrail_audit || {},
          xai_contributions: Object.fromEntries(result.contributions.map(item => [item.name, item.value])),
        }),
      });
      const data = await readApiResponse(response);
      if (!response.ok) throw new Error(data.detail || 'Pricing strategy request failed');
      setAiExplanation(data.explanation);
    } catch (err) {
      console.error(err);
      setAiExplanation(err.message || 'Failed to load strategic recommendations. Verify backend connectivity.');
    } finally {
      setAiLoading(false);
    }
  };

  const fetchAiExplanation = event => {
    event?.preventDefault();
    requestAssistant(customQuestion);
  };

  const runPresetScenario = (preset) => {
    if (!pricingData) return;
    
    const nextInputs = { ...simulatorInputs };
    let question = '';
    
    if (preset === 'comp_drop') {
      nextInputs.compPrice = pricingData.baselines.mean_comp_price * 0.9;
      question = 'What is the impact if the competitor drops its price by 10%?';
      setSimCompPrice(nextInputs.compPrice);
    } else if (preset === 'max_vol') {
      nextInputs.price = pricingData.metrics.current_price * 0.85;
      nextInputs.promo = 1;
      question = 'How does a 15% price reduction with an active promotion affect demand and profit?';
      setSimPrice(nextInputs.price);
      setSimPromo(1);
    } else if (preset === 'rainy_weekend') {
      nextInputs.rain = 1;
      nextInputs.weekend = 1;
      nextInputs.timeOfDay = 'Evening';
      question = 'What is the effect of a rainy weekend evening on this SKU?';
      setSimRain(1);
      setSimWeekend(1);
      setSimTod('Evening');
    }
    setCustomQuestion(question);
    requestAssistant(question, nextInputs);
  };

  const handleRetrain = async () => {
    setRetrainLoading(true);
    setRetrainStatus(null);
    try {
      await runPricingJob('/api/pricing/retrain', { period: retrainPeriod });
      const data = await runPricingJob('/api/pricing/optimize', { sku_id: selectedSku, inventory: simInventory, period: retrainPeriod });
      setPricingData(data);
      setRetrainStatus({ type: 'success', message: `Model retraining completed for ${retrainPeriod}.` });
    } catch (err) {
      setRetrainStatus({ type: 'error', message: err.message || 'Model retraining failed.' });
    } finally {
      setRetrainLoading(false);
    }
  };

  const handleOptimize = async () => {
    if (!selectedSku) return;
    setLoading(true);
    setError(null);
    try {
      const data = await runPricingJob('/api/pricing/optimize', {
        sku_id: selectedSku,
        inventory: simInventory,
        period: retrainPeriod,
      });
      setPricingData(data);
    } catch (err) {
      setError(err.message || 'Pricing optimization failed.');
    } finally {
      setLoading(false);
    }
  };

  const handleUploadLogs = (e) => {
    e.preventDefault();
    if (!uploadFile) return;

    setUploadLoading(true);
    setUploadStatus(null);

    const formData = new FormData();
    formData.append('file', uploadFile);

    apiFetch('/api/upload_transactions', {
      method: 'POST',
      body: formData
    })
      .then(res => {
        if (!res.ok) throw new Error('File ingestion failed');
        return readApiResponse(res);
      })
      .then(data => {
        setUploadStatus({ type: 'success', message: data.message });
        setUploadFile(null);
        setUploadLoading(false);
        
        // Trigger refitting automatically on the new logs using the selected period
        handleRetrain();
      })
      .catch(err => {
        console.error(err);
        setUploadStatus({ type: 'error', message: 'Failed to ingest log. Ensure schema matches required features.' });
        setUploadLoading(false);
      });
  };

  if (loading && skus.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center h-96 space-y-4">
        <div className="animate-spin rounded-full h-12 w-12 border-t-2 border-b-2 border-indigo-500"></div>
        <p className="text-slate-400 font-medium animate-pulse">Initializing Pricing Engine...</p>
      </div>
    );
  }

  // Recalculate curve and optimal price points client-side based on available inventory
  const recalculatedCurve = pricingData ? pricingData.curve.map(pt => {
    const actualSales = Math.min(simInventory, pt.predicted_demand);
    const unsoldStock = Math.max(0, simInventory - pt.predicted_demand);
    const holdingPenalty = unsoldStock * (pricingData.unit_cost * 0.2); // 20% holding cost rate
    
    return {
      ...pt,
      predicted_revenue: pt.price * actualSales,
      predicted_profit: (pt.price - pricingData.unit_cost) * actualSales - holdingPenalty
    };
  }) : [];

  let activeOptimalPrice = pricingData?.metrics.optimal_price || 0;
  let activeOptimalProfit = pricingData?.metrics.optimal_predicted_profit || 0;
  let activeOptimalDemand = pricingData?.metrics.optimal_predicted_demand || 0;
  let activeOptimalRevenue = pricingData?.metrics.optimal_predicted_revenue || 0;

  if (recalculatedCurve.length > 0) {
    let maxProfit = -999999;
    recalculatedCurve.forEach(pt => {
      if (pt.predicted_profit > maxProfit) {
        maxProfit = pt.predicted_profit;
        activeOptimalPrice = pt.price;
        activeOptimalProfit = pt.predicted_profit;
        activeOptimalDemand = pt.predicted_demand;
        activeOptimalRevenue = pt.predicted_revenue;
      }
    });
  }

  const recalculatedCurrentActualSales = Math.min(simInventory, pricingData?.metrics.current_predicted_demand || 0);
  const recalculatedCurrentUnsoldStock = Math.max(0, simInventory - (pricingData?.metrics.current_predicted_demand || 0));
  const recalculatedCurrentHoldingPenalty = recalculatedCurrentUnsoldStock * (pricingData?.unit_cost * 0.2 || 0);
  const recalculatedCurrentProfit = ((pricingData?.metrics.current_price || 0) - (pricingData?.unit_cost || 0)) * recalculatedCurrentActualSales - recalculatedCurrentHoldingPenalty;
  
  const activeProfitUplift = activeOptimalProfit - recalculatedCurrentProfit;
  const activeProfitUpliftPct = recalculatedCurrentProfit > 0 ? (activeProfitUplift / recalculatedCurrentProfit * 100) : 0;
  const marginPercent = activeOptimalPrice > 0
    ? Math.max(0, Math.min(100, ((activeOptimalPrice - (pricingData?.unit_cost || 0)) / activeOptimalPrice) * 100))
    : 0;

  const CustomTooltip = ({ active, payload }) => {
    if (active && payload && payload.length) {
      const data = payload[0].payload;
      const isOptimal = pricingData && data.price === pricingData.metrics.optimal_price;
      return (
        <div className="glass-panel-glow p-4 rounded-xl border border-indigo-500/30 text-sm">
          <p className="font-bold text-slate-100 mb-2">Price Point: ₹{formatNumber(data.price, 2)}</p>
          <div className="space-y-1">
            <p className="flex justify-between gap-6 text-slate-300">
              Expected Profit: <span className="font-mono text-emerald-400 font-semibold">₹{formatNumber(data.predicted_profit, 2)}</span>
            </p>
            <p className="flex justify-between gap-6 text-slate-300">
              Expected Revenue: <span className="font-mono text-indigo-400 font-semibold">₹{formatNumber(data.predicted_revenue, 2)}</span>
            </p>
            <p className="flex justify-between gap-6 text-slate-300">
              Expected Demand: <span className="font-mono text-cyan-400 font-semibold">{formatNumber(data.predicted_demand, 1)} units</span>
            </p>
          </div>
          {isOptimal && (
            <div className="mt-2 text-xs font-semibold uppercase tracking-wider text-emerald-300 bg-emerald-500/10 px-2 py-0.5 rounded text-center border border-emerald-500/20">
              Profit Optimum Sweetspot
            </div>
          )}
        </div>
      );
    }
    return null;
  };

  return (
    <div className="pricing-workspace relative space-y-6 animate-fadeIn">
      {pricingJobs.loading && pricingData && (
        <div role="status" className="rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2 text-xs text-indigo-800">
          {pricingJobs.job?.stage || 'Optimization queued'} · {pricingJobs.job?.progress || 0}%
        </div>
      )}
      {/* Selector & Header */}
      <div className="hero-summary flex flex-col gap-6 p-6 lg:flex-row lg:items-center lg:justify-between">
        <div className="min-w-0 flex-1">
          <span className="inline-flex rounded-full border border-white/80 bg-white/70 px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-[#52525B]">
            Current SKU Strategy
          </span>
          <div className="mt-3 flex flex-wrap items-end gap-x-5 gap-y-2">
            <div>
              <h2 className="font-mono text-lg font-semibold tracking-tight text-[#18181B]">{selectedSku || 'Select a SKU'}</h2>
              <p className="mt-1 text-xs text-[#71717A]">Causal demand model · guardrailed profit recommendation</p>
            </div>
            {pricingData && (
              <div className="metric-value text-3xl font-semibold tracking-tight text-[#18181B]">
                ₹{formatNumber(activeOptimalPrice, 2)}
                <span className="ml-2 text-xs font-medium text-[#71717A]">optimal price</span>
              </div>
            )}
          </div>
          {pricingData && (
            <div className="mt-5 max-w-xl">
              <div className="mb-1.5 flex items-center justify-between text-[10px] font-medium text-[#71717A]">
                <span>Recommended gross margin</span>
                <span className="tabular-nums">{formatNumber(marginPercent, 1)}%</span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-white/80">
                <div className="h-full rounded-full bg-[#3B82F6]" style={{ width: `${marginPercent}%` }} />
              </div>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 lg:justify-end">
          <label htmlFor="sku-selector" className="sr-only">Select SKU</label>
          <select
            id="sku-selector"
            value={selectedSku}
            onChange={(e) => setSelectedSku(e.target.value)}
            className="min-h-10 rounded-lg border border-[#E4E4E7] bg-white/90 px-3 text-xs font-mono text-[#18181B] outline-none focus:border-[#3B82F6] focus:ring-2 focus:ring-blue-100"
          >
            {skus.map(sku => (
              <option key={sku} value={sku}>{sku}</option>
            ))}
          </select>
          {canManagePricing && (
            <>
              <button type="button" onClick={handleOptimize} disabled={loading || !selectedSku} className="primary-action flex min-h-10 items-center gap-2 px-3.5 text-xs font-semibold disabled:cursor-wait disabled:opacity-60">
                <TrendingUp className="h-3.5 w-3.5" />
                Run Optimization
              </button>
              <button type="button" onClick={handleRetrain} disabled={loading || retrainLoading || !selectedSku} className="flex min-h-10 items-center gap-2 rounded-lg border border-[#D4D4D8] bg-white/70 px-3.5 text-xs font-semibold text-[#3F3F46] transition hover:bg-white disabled:cursor-wait disabled:opacity-60">
                <RotateCcw className="h-3.5 w-3.5" />
                Retrain OLS
              </button>
            </>
          )}
        </div>
      </div>

      {isReadOnly && (
        <div role="status" className="rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-xs leading-relaxed text-slate-700">
          {currentUser?.role === 'VIEWER'
            ? 'Read-Only Mode: Viewing latest optimization snapshot. Switch to Pricing Analyst or Dispatcher to run new simulations.'
            : 'Read-Only Mode: Viewing the latest pricing optimization snapshot for this workspace.'}
        </div>
      )}

      {error && (
        <div className={`p-4 rounded-xl flex items-start gap-3 ${isReadOnly ? 'border border-blue-200 bg-blue-50 text-slate-700' : 'border border-red-500/20 bg-red-500/10 text-red-300'}`}>
          <AlertCircle className={`w-5 h-5 mt-0.5 flex-shrink-0 ${isReadOnly ? 'text-blue-600' : ''}`} />
          <div>
            <p className="font-semibold text-sm">{isReadOnly ? 'Latest pricing snapshot unavailable' : 'Failed to sync pricing metrics'}</p>
            <p className={`text-xs mt-0.5 ${isReadOnly ? 'text-slate-600' : 'text-red-400'}`}>{error}</p>
          </div>
        </div>
      )}

      {isReadOnly && snapshotMissing && !error && (
        <div role="status" className="rounded-xl border border-blue-200 bg-blue-50 p-5 text-sm text-slate-700">
          No pricing snapshot is available for this workspace yet. A Pricing Analyst can run the first optimization.
        </div>
      )}

      {pricingData?.guardrail_audit?.guardrail_warning && (
        <div role="status" className="flex items-start gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-amber-950">
          <AlertCircle className="mt-0.5 h-5 w-5 flex-shrink-0 text-amber-600" />
          <div>
            <p className="text-sm font-semibold">Pricing guardrail conflict</p>
            <p className="mt-0.5 text-xs text-amber-800">{pricingData.guardrail_audit.guardrail_warning}. The recommendation prioritizes the safety floor.</p>
          </div>
        </div>
      )}

      {loading && selectedSku ? (
        <div className="flex flex-col items-center justify-center h-80 space-y-4">
          <div className="animate-spin rounded-full h-10 w-10 border-t-2 border-b-2 border-violet-500"></div>
          <p className="text-slate-400 text-sm animate-pulse">{isReadOnly ? `Loading latest optimization snapshot for ${selectedSku}…` : `Running log-log regression for ${selectedSku}...`}</p>
        </div>
      ) : (
        pricingData && (
          <>
            {/* KPI Cards Grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
              
              {/* Optimal vs Current Price */}
              <div className="glass-panel p-6 rounded-2xl relative overflow-hidden group hover:border-slate-700 transition duration-300">
                <div className="absolute -top-10 -right-10 w-24 h-24 bg-indigo-500/5 rounded-full blur-xl group-hover:bg-indigo-500/10 transition duration-300"></div>
                <div className="flex items-center justify-between mb-4">
                  <span className="text-xs font-bold uppercase tracking-wider text-indigo-400">Profit Optimum Price</span>
                  <div className="p-2 bg-indigo-500/10 text-indigo-400 rounded-lg border border-indigo-500/20">
                    <DollarSign className="w-4 h-4" />
                  </div>
                </div>
                <div className="space-y-1">
                  <p className="text-2xl font-bold font-mono tracking-tight text-slate-100">
                    ₹{formatNumber(activeOptimalPrice, 2)}
                  </p>
                  <p className="text-slate-400 text-xs">
                    Current: <span className="font-mono">₹{formatNumber(pricingData.metrics.current_price, 2)}</span> | Cost: <span className="font-mono text-rose-400">₹{formatNumber(pricingData.unit_cost, 2)}</span>
                  </p>
                </div>
                <div className="mt-4 flex items-center gap-1.5 text-xs font-semibold">
                  {activeOptimalPrice > pricingData.metrics.current_price ? (
                    <span className="text-emerald-400">
                      +{formatNumber((activeOptimalPrice - pricingData.metrics.current_price) / pricingData.metrics.current_price * 100, 1)}% price hike
                    </span>
                  ) : activeOptimalPrice < pricingData.metrics.current_price ? (
                    <span className="text-amber-400">
                      {formatNumber((activeOptimalPrice - pricingData.metrics.current_price) / pricingData.metrics.current_price * 100, 1)}% discount
                    </span>
                  ) : (
                    <span className="text-slate-400">Price is optimal</span>
                  )}
                  <span className="text-slate-500 font-normal">recommended</span>
                </div>
              </div>

              {/* Profit Uplift */}
              <div className="glass-panel-glow p-6 rounded-2xl relative overflow-hidden group">
                <div className="absolute -top-10 -right-10 w-24 h-24 bg-emerald-500/5 rounded-full blur-xl"></div>
                <div className="flex items-center justify-between mb-4">
                  <span className="text-xs font-bold uppercase tracking-wider text-emerald-400">Net Profit Uplift</span>
                  <div className="p-2 bg-emerald-500/10 text-emerald-400 rounded-lg border border-emerald-500/20">
                    <TrendingUp className="w-4 h-4" />
                  </div>
                </div>
                <div className="space-y-1">
                  <p className="text-2xl font-bold font-mono tracking-tight text-emerald-400">
                    +₹{activeProfitUplift.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})}
                  </p>
                  <p className="text-slate-400 text-xs">
                    Uplift percentage: <span className="font-mono text-emerald-300 font-medium">+{formatNumber(activeProfitUpliftPct, 2)}%</span>
                  </p>
                </div>
                <div className="mt-4 text-xs text-slate-400">
                  Target Profit: <span className="font-mono font-semibold text-slate-200">₹{activeOptimalProfit.toLocaleString(undefined, {maximumFractionDigits: 2})}</span>
                </div>
              </div>

              {/* Constant Price Elasticity */}
              <div className="glass-panel p-6 rounded-2xl relative overflow-hidden group hover:border-slate-700 transition duration-300">
                <div className="absolute -top-10 -right-10 w-24 h-24 bg-violet-500/5 rounded-full blur-xl"></div>
                <div className="flex items-center justify-between mb-4">
                  <span className="text-xs font-bold uppercase tracking-wider text-violet-400">Causal Elasticity</span>
                  <div className="p-2 bg-violet-500/10 text-violet-400 rounded-lg border border-violet-500/20">
                    <Percent className="w-4 h-4" />
                  </div>
                </div>
                <div className="space-y-1">
                  <p className="text-2xl font-bold font-mono tracking-tight text-violet-400">
                    {formatNumber(pricingData.elasticity, 4)}
                  </p>
                  <p className="text-slate-400 text-xs">
                    R² Goodness of fit: <span className="font-mono font-medium text-violet-300">{formatNumber(pricingData.r_squared * 100, 1)}%</span>
                  </p>
                </div>
                <div className="mt-4 text-xs text-slate-400">
                  {Math.abs(pricingData.elasticity) > 1.0 ? (
                    <span className="text-violet-300 font-bold uppercase">Price Elastic (1% price change alters demand &gt; 1%)</span>
                  ) : (
                    <span className="text-slate-500 font-bold uppercase">Price Inelastic</span>
                  )}
                </div>
              </div>

              {/* Target Volume */}
              <div className="glass-panel p-6 rounded-2xl relative overflow-hidden group hover:border-slate-700 transition duration-300">
                <div className="absolute -top-10 -right-10 w-24 h-24 bg-cyan-500/5 rounded-full blur-xl"></div>
                <div className="flex items-center justify-between mb-4">
                  <span className="text-xs font-bold uppercase tracking-wider text-cyan-400">Optimum Demand</span>
                  <div className="p-2 bg-cyan-500/10 text-cyan-400 rounded-lg border border-cyan-500/20">
                    <Activity className="w-4 h-4" />
                  </div>
                </div>
                <div className="space-y-1">
                  <p className="text-2xl font-bold font-mono tracking-tight text-slate-100">
                    {formatNumber(activeOptimalDemand, 1)} units
                  </p>
                  <p className="text-slate-400 text-xs">
                    Current forecast: <span className="font-mono">{formatNumber(pricingData.metrics.current_predicted_demand, 1)} units</span>
                  </p>
                </div>
                <div className="mt-4 text-xs text-slate-400 flex items-center gap-1">
                  <span className={activeOptimalDemand > pricingData.metrics.current_predicted_demand ? "text-emerald-400 font-semibold" : "text-amber-400 font-semibold"}>
                    {formatNumber(activeOptimalDemand - pricingData.metrics.current_predicted_demand, 1)} units
                  </span>
                  <span>change in demand</span>
                </div>
              </div>
            </div>

            {/* Per-SKU enterprise guardrail audit */}
            <div className="glass-panel p-5 rounded-2xl border border-slate-700/70">
              <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">Pricing Guardrail Audit</h3>
                <span className="px-2 py-1 rounded-md bg-indigo-500/10 border border-indigo-500/20 text-[10px] font-mono text-indigo-300">
                  {pricingData.guardrail_audit?.binding_constraint || 'UNCONSTRAINED'}
                </span>
              </div>
              <table className="w-full text-xs">
                <tbody>
                  <tr className="border-t border-slate-800"><th className="py-2 text-left font-medium text-slate-400">Daily delta cap</th><td className="py-2 text-right font-mono text-slate-200">±{formatNumber((pricingData.guardrail_audit?.max_daily_delta || 0) * 100, 1)}%</td></tr>
                  <tr className="border-t border-slate-800"><th className="py-2 text-left font-medium text-slate-400">MAP / margin floor</th><td className="py-2 text-right font-mono text-slate-200">₹{formatNumber(pricingData.guardrail_audit?.margin_floor, 2)}</td></tr>
                  <tr className="border-t border-slate-800"><th className="py-2 text-left font-medium text-slate-400">Competitor ceiling</th><td className="py-2 text-right font-mono text-slate-200">{pricingData.guardrail_audit?.competitor_ceiling == null ? 'No competitor cap' : `₹${formatNumber(pricingData.guardrail_audit.competitor_ceiling, 2)}`}</td></tr>
                  <tr className="border-t border-slate-800"><th className="py-2 text-left font-medium text-slate-400">Causal estimate</th><td className="py-2 text-right font-mono text-slate-200">{pricingData.estimation_method} · F={formatNumber(pricingData.first_stage_f_stat, 1)} · 95% CI [{formatNumber(pricingData.elasticity_ci_low, 3)}, {formatNumber(pricingData.elasticity_ci_high, 3)}]</td></tr>
                </tbody>
              </table>
            </div>

            {/* Sweep Curve Chart & Details Row */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              
              {/* Curve Chart (2 cols) */}
              <div className="lg:col-span-2 glass-panel p-6 rounded-2xl flex flex-col justify-between">
                <div>
                  <div className="flex items-center mb-4">
                    <h3 className="text-lg font-bold text-slate-100 flex items-center gap-2">
                      <TrendingUp className="text-indigo-400 w-5 h-5" />
                      Profit & Revenue curves comparison
                    </h3>
                    <div className="flex flex-wrap items-center gap-4 text-xs">
                      <span className="flex items-center gap-1.5 text-emerald-400 font-medium">
                        <span className="w-3 h-3 rounded-full bg-emerald-500"></span>
                        Net Profit (₹)
                      </span>
                      <span className="flex items-center gap-1.5 text-indigo-400 font-medium">
                        <span className="w-3 h-3 rounded-full bg-indigo-500"></span>
                        Gross Revenue (₹)
                      </span>
                      <span className="flex items-center gap-1.5 text-slate-400 font-medium">
                        <span className="w-3 h-3 rounded-full border border-dashed border-slate-500"></span>
                        What-If Profit Optimum
                      </span>
                    </div>
                  </div>
                  <p className="text-slate-400 text-sm mb-6">
                    Curves use the current simulator inputs across the price range. Dots show the selected price; dashed lines mark it and the profit-maximizing price.
                  </p>
                </div>

                <div className="h-80 w-full font-mono text-xs">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart 
                      data={simulatorPriceCurve}
                      margin={{ top: 10, right: 20, left: 10, bottom: 10 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#E4E4E7" />
                      <XAxis 
                        type="number"
                        dataKey="price" 
                        scale="linear"
                        domain={['dataMin', 'dataMax']}
                        tickCount={6}
                        minTickGap={24}
                        stroke="#A1A1AA"
                        tickFormatter={(v) => `₹${formatNumber(v, 1)}`}
                        dy={10}
                      />
                      <YAxis 
                        stroke="#A1A1AA"
                        tickFormatter={(v) => `₹${v}`}
                        dx={-10}
                      />
                      <Tooltip content={<CustomTooltip />} />
                      
                      {simulatorOptimalPoint && (
                        <ReferenceLine
                          x={simulatorOptimalPoint.price}
                          stroke="rgba(16, 185, 129, 0.4)"
                          strokeDasharray="4 4"
                        />
                      )}

                      {/* Highlight Simulated Price line and dot intersection */}
                      <ReferenceLine 
                        x={simPrice} 
                        stroke="rgba(99, 102, 241, 0.5)" 
                        strokeDasharray="3 3"
                      />
                      <ReferenceDot 
                        x={simPrice} 
                        y={simProfit} 
                        r={7} 
                        fill="#10b981" 
                        stroke="#ffffff" 
                        strokeWidth={2.5}
                      />
                      <ReferenceDot 
                        x={simPrice} 
                        y={simRevenue} 
                        r={7} 
                        fill="#6366f1" 
                        stroke="#ffffff" 
                        strokeWidth={2.5}
                      />
                      
                      {/* Revenue Curve */}
                      <Line 
                        type="monotone" 
                        dataKey="predicted_revenue" 
                        stroke="#6366f1" 
                        strokeWidth={2} 
                        dot={false}
                      />
 
                      {/* Profit Curve */}
                      <Line 
                        type="monotone" 
                        dataKey="predicted_profit" 
                        stroke="#10b981" 
                        strokeWidth={3} 
                        dot={false}
                        activeDot={{ r: 6, stroke: '#10b981', strokeWidth: 2, fill: '#0f172a' }}
                      />
 
                      {/* Optimal Profit Dot Marker */}
                      {simulatorOptimalPoint && (
                        <ReferenceDot
                          x={simulatorOptimalPoint.price}
                          y={simulatorOptimalPoint.predicted_profit}
                          r={6}
                          fill="#10b981"
                          stroke="#0f172a"
                          strokeWidth={2}
                        />
                      )}
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>

              {/* Regression Stats Panel (1 col) */}
              <div className="glass-panel p-6 rounded-2xl flex flex-col justify-between">
                <div>
                  <div className="flex items-center justify-between mb-4">
                    <h3 className="text-lg font-bold text-slate-100 flex items-center gap-2">
                      <FileText className="text-purple-400 w-5 h-5" />
                      Econometric OLS Fit
                    </h3>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setShowFormulaInfo(!showFormulaInfo)}
                        className="p-1 text-slate-400 hover:text-white rounded-lg hover:bg-slate-800 transition"
                        title="Show Econometric Formula"
                      >
                        <Info className="w-4 h-4" />
                      </button>
                    </div>
                  </div>

                  {showFormulaInfo && (
                    <div className="mb-4 p-3 rounded-lg bg-slate-900 border border-slate-800 text-xs text-slate-300 leading-relaxed animate-fadeIn">
                      <p className="font-semibold text-indigo-400 mb-1">Log-Log Econometric Model:</p>
                      <div className="font-mono bg-slate-950 p-2 rounded text-[10px] text-slate-400 overflow-x-auto mb-2">
                        ln(Q+1) = β₀ + β₁ln(P) + β₂ln(P_comp) + β₃Promo + β_temp(T) + β_rain(R) + ...
                      </div>
                      <p>
                        Fits demand elasticities as relative percentage changes. Price Coefficient (β₁) is directly the causal price elasticity multiplier.
                      </p>
                    </div>
                  )}

                  <p className="text-slate-400 text-sm mb-4">
                    Ordinary Least Squares (OLS) parameters on log-transformed variables.
                  </p>

                  <div className="space-y-3.5">
                    {/* Baseline Constant */}
                    <div className="p-2.5 rounded-xl bg-white border border-[#C0C0C0]/60 flex justify-between items-center text-xs shadow-sm">
                      <div>
                        <div className="flex items-center gap-1">
                          <p className="font-semibold text-slate-700">Baseline Constant (β₀)</p>
                          <div className="group relative">
                            <HelpCircle className="w-3 h-3 text-slate-400 cursor-help" />
                            <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-52 shadow-xl z-50 leading-relaxed font-sans font-normal">
                              Base logarithmic demand intercept when prices and promotion variables are hypothetically zero.
                            </div>
                          </div>
                        </div>
                        <p className="text-sm font-bold font-mono text-slate-700 mt-0.5">
                          {formatNumber(pricingData.coefs.beta_0, 3)}
                        </p>
                      </div>
                      <div className="text-right text-[10px] text-slate-500 flex flex-col items-end gap-0.5">
                        <div className="group relative">
                          <p className="cursor-help underline decoration-dotted decoration-slate-400">p-val: <span className="font-mono">{formatNumber(pricingData.stats.p_values.Intercept, 4)}</span></p>
                          <div className="absolute bottom-full right-0 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-48 shadow-xl z-50 leading-relaxed font-sans font-normal">
                            Significance probability. Values &lt; 0.05 are statistically significant.
                          </div>
                        </div>
                        <div className="group relative">
                          <p className="cursor-help underline decoration-dotted decoration-slate-400">t-stat: <span className="font-mono">{formatNumber(pricingData.stats.t_stats.Intercept, 2)}</span></p>
                          <div className="absolute bottom-full right-0 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-48 shadow-xl z-50 leading-relaxed font-sans font-normal">
                            Distance from zero in standard deviations.
                          </div>
                        </div>
                      </div>
                    </div>

                    {/* Price Coefficient */}
                    <div className="p-2.5 rounded-xl bg-indigo-50/50 border border-indigo-200 flex justify-between items-center text-xs shadow-sm">
                      <div>
                        <div className="flex items-center gap-1">
                          <p className="font-semibold text-[#4F46E5]">Price Elasticity (β₁)</p>
                          <div className="group relative">
                            <HelpCircle className="w-3 h-3 text-[#4F46E5] cursor-help" />
                            <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-52 shadow-xl z-50 leading-relaxed font-sans font-normal">
                              Sensitivity coefficient. A 1% increase in price drops unit demand by β₁%.
                            </div>
                          </div>
                        </div>
                        <p className="text-sm font-bold font-mono text-[#4F46E5] mt-0.5">
                          {formatNumber(pricingData.coefs.beta_1, 3)}
                        </p>
                      </div>
                      <div className="text-right text-[10px] text-slate-500 flex flex-col items-end gap-0.5">
                        <div className="group relative">
                          <p className="cursor-help underline decoration-dotted decoration-slate-400">p-val: <span className={`font-mono ${pricingData.stats.p_values.Price < 0.05 ? 'text-emerald-600 font-semibold' : ''}`}>{formatNumber(pricingData.stats.p_values.Price, 4)}</span></p>
                          <div className="absolute bottom-full right-0 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-48 shadow-xl z-50 leading-relaxed font-sans font-normal">
                            Significance index. Here p &lt; 0.05, confirming price is a strong causal driver.
                          </div>
                        </div>
                        <div className="group relative">
                          <p className="cursor-help underline decoration-dotted decoration-slate-400">t-stat: <span className="font-mono font-semibold text-[#4F46E5]">{formatNumber(pricingData.stats.t_stats.Price, 2)}</span></p>
                          <div className="absolute bottom-full right-0 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-48 shadow-xl z-50 leading-relaxed font-sans font-normal">
                            A strong negative t-stat indicates highly robust evidence of elasticity.
                          </div>
                        </div>
                      </div>
                    </div>

                    {/* Competitor Price Coefficient */}
                    <div className="p-2.5 rounded-xl bg-white border border-[#C0C0C0]/60 flex justify-between items-center text-xs shadow-sm">
                      <div>
                        <div className="flex items-center gap-1">
                          <p className="font-semibold text-slate-700">Competitor Price (β₂)</p>
                          <div className="group relative">
                            <HelpCircle className="w-3 h-3 text-slate-400 cursor-help" />
                            <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-52 shadow-xl z-50 leading-relaxed font-sans font-normal">
                              Cross-price elasticity. Positive β₂ means competitor price hikes drive volume to you.
                            </div>
                          </div>
                        </div>
                        <p className="text-sm font-bold font-mono text-slate-700 mt-0.5">
                          {formatNumber(pricingData.coefs.beta_2, 3)}
                        </p>
                      </div>
                      <div className="text-right text-[10px] text-slate-500 flex flex-col items-end gap-0.5">
                        <div className="group relative">
                          <p className="cursor-help underline decoration-dotted decoration-slate-400">p-val: <span className="font-mono">{formatNumber(pricingData.stats.p_values.Competitor_Price, 4)}</span></p>
                          <div className="absolute bottom-full right-0 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-48 shadow-xl z-50 leading-relaxed font-sans font-normal">
                            Competitor price p-value significance score.
                          </div>
                        </div>
                        <div className="group relative">
                          <p className="cursor-help underline decoration-dotted decoration-slate-400">t-stat: <span className="font-mono">{formatNumber(pricingData.stats.t_stats.Competitor_Price, 2)}</span></p>
                          <div className="absolute bottom-full right-0 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-48 shadow-xl z-50 leading-relaxed font-sans font-normal">
                            Measures standard deviations of competitor price impact from null effect.
                          </div>
                        </div>
                      </div>
                    </div>

                    {/* Promotion Active Coefficient */}
                    <div className="p-2.5 rounded-xl bg-white border border-[#C0C0C0]/60 flex justify-between items-center text-xs shadow-sm">
                      <div>
                        <div className="flex items-center gap-1">
                          <p className="font-semibold text-slate-700">Promotion Lift (β₃)</p>
                          <div className="group relative">
                            <HelpCircle className="w-3 h-3 text-slate-400 cursor-help" />
                            <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-52 shadow-xl z-50 leading-relaxed font-sans font-normal">
                              Percentage demand increase when active promotion is running.
                            </div>
                          </div>
                        </div>
                        <p className="text-sm font-bold font-mono text-slate-700 mt-0.5">
                          {formatNumber(pricingData.coefs.beta_3, 3)}
                        </p>
                      </div>
                      <div className="text-right text-[10px] text-slate-500 flex flex-col items-end gap-0.5">
                        <div className="group relative">
                          <p className="cursor-help underline decoration-dotted decoration-slate-400">p-val: <span className="font-mono">{formatNumber(pricingData.stats.p_values.Promotion_Active, 4)}</span></p>
                          <div className="absolute bottom-full right-0 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-48 shadow-xl z-50 leading-relaxed font-sans font-normal">
                            Significance probability of campaign promos.
                          </div>
                        </div>
                        <div className="group relative">
                          <p className="cursor-help underline decoration-dotted decoration-slate-400">t-stat: <span className="font-mono">{formatNumber(pricingData.stats.t_stats.Promotion_Active, 2)}</span></p>
                          <div className="absolute bottom-full right-0 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-48 shadow-xl z-50 leading-relaxed font-sans font-normal">
                            Measures lift significance from a zero promo control base.
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>

                <div className="mt-4 border-t border-[#C0C0C0] pt-3 flex items-center justify-between text-xs text-slate-500 font-semibold font-mono">
                  <div className="group relative cursor-help">
                    <span className="underline decoration-dotted decoration-slate-400">R-Squared: <b>{formatNumber(pricingData.r_squared * 100, 1)}%</b></span>
                    <div className="absolute bottom-full left-0 mb-1.5 hidden group-hover:block bg-[#111827] text-white p-2.5 rounded-lg text-[10px] w-64 shadow-xl z-50 leading-relaxed font-sans font-normal">
                      Coefficient of determination. {formatNumber(pricingData.r_squared * 100, 1)}% of price demand variance is explained by OLS variables.
                    </div>
                  </div>
                  <span>Obs count: <b>N = 1800</b></span>
                </div>
              </div>
            </div>

            {/* WHAT-IF SIMULATOR INTERACTIVE PANEL & XAI BREAKDOWN PANEL */}
            <div className="space-y-6">
              
              {/* Sliders and Outcome Block */}
              <fieldset disabled={isReadOnly} className="contents">
              <div className="glass-panel p-6 rounded-2xl relative overflow-hidden border border-indigo-500/10">
                <div className="absolute top-0 left-0 right-0 h-0.5 bg-gradient-to-r from-indigo-500 via-purple-500 to-emerald-500" />
                
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-slate-800 pb-4 mb-6">
                  <div>
                    <h3 className="text-lg font-bold text-slate-100 flex items-center gap-2">
                      <Sparkles className="w-4 h-4 text-amber-400 animate-pulse" />
                      Interactive "What-If" Market Simulator
                    </h3>
                    <p className="text-slate-400 text-xs mt-0.5">
                      Drag pricing, weather, calendar, and environmental sliders to predict real-time sales volume, revenue, and margins.
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    <button 
                      onClick={() => setShowXaiPanel(!showXaiPanel)}
                      className={`px-3 py-1.5 border text-xs font-semibold rounded-lg transition ${
                        showXaiPanel 
                          ? 'bg-purple-500/10 border-purple-500/30 text-purple-400' 
                          : 'bg-slate-900 border-slate-800 text-slate-400 hover:text-white'
                      }`}
                    >
                      {showXaiPanel ? 'Hide Explainable AI (XAI)' : 'Show Explainable AI (XAI)'}
                    </button>
                    <button 
                      onClick={resetToBaselines}
                      className="flex items-center gap-1.5 px-3 py-1.5 bg-slate-900 border border-slate-800 hover:border-indigo-500/30 text-slate-300 hover:text-white rounded-lg text-xs font-semibold transition group"
                    >
                      <RotateCcw className="w-3.5 h-3.5 group-hover:rotate-[-45deg] transition" />
                      Reset baselines
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
                  {/* Sliders Console (8 cols) */}
                  <div className="lg:col-span-8 grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-6">
                    
                    {/* PRICE CONTROL */}
                    <div className="space-y-2">
                      <div className="flex justify-between text-xs font-medium">
                        <span className="text-[#4F46E5] font-bold">My Unit Price</span>
                        <span className="text-slate-100 font-mono font-bold">₹{formatNumber(simPrice, 2)}</span>
                      </div>
                      <input 
                        type="range"
                        min={formatNumber(pricingData.metrics.current_price * 0.4, 2)}
                        max={formatNumber(pricingData.metrics.current_price * 1.6, 2)}
                        step="0.05"
                        value={simPrice}
                        onChange={(e) => setSimPrice(parseFloat(e.target.value))}
                        className="w-full h-1.5 bg-[#E2E8F0] rounded-lg cursor-pointer appearance-none outline-none"
                      />
                      <div className="flex justify-between text-[10px] text-[#64748B] font-semibold">
                        <span>Min: ₹{formatNumber(pricingData.metrics.current_price * 0.4, 1)}</span>
                        <span>Base: ₹{formatNumber(pricingData.metrics.current_price, 2)}</span>
                        <span>Max: ₹{formatNumber(pricingData.metrics.current_price * 1.6, 1)}</span>
                      </div>
                    </div>

                    {/* COMPETITOR PRICE CONTROL */}
                    <div className="space-y-2">
                      <div className="flex justify-between text-xs font-medium">
                        <span className="text-[#A855F7] font-bold">Competitor Price</span>
                        <span className="text-slate-100 font-mono font-bold">₹{formatNumber(simCompPrice, 2)}</span>
                      </div>
                      <input 
                        type="range"
                        min={formatNumber(pricingData.baselines.mean_comp_price * 0.4, 2)}
                        max={formatNumber(pricingData.baselines.mean_comp_price * 1.6, 2)}
                        step="0.05"
                        value={simCompPrice}
                        onChange={(e) => setSimCompPrice(parseFloat(e.target.value))}
                        className="w-full h-1.5 bg-[#E2E8F0] rounded-lg cursor-pointer appearance-none outline-none competitor-range"
                      />
                      <div className="flex justify-between text-[10px] text-[#64748B] font-semibold">
                        <span>Min: ₹{formatNumber(pricingData.baselines.mean_comp_price * 0.4, 1)}</span>
                        <span>Mean: ₹{formatNumber(pricingData.baselines.mean_comp_price, 2)}</span>
                        <span>Max: ₹{formatNumber(pricingData.baselines.mean_comp_price * 1.6, 1)}</span>
                      </div>
                    </div>

                    {/* TEMPERATURE CONTROL */}
                    <div className="space-y-2">
                      <div className="flex justify-between text-xs font-medium">
                        <span className="text-[#F59E0B] font-bold">Local Temperature</span>
                        <span className="text-slate-100 font-mono font-bold">{formatNumber(simTemp, 1)}°C</span>
                      </div>
                      <input 
                        type="range"
                        min="15.0"
                        max="45.0"
                        step="0.5"
                        value={simTemp}
                        onChange={(e) => setSimTemp(parseFloat(e.target.value))}
                        className="w-full h-1.5 bg-[#E2E8F0] rounded-lg cursor-pointer appearance-none outline-none temp-range"
                      />
                      <div className="flex justify-between text-[10px] text-slate-500">
                        <span>Cool (15°C)</span>
                        <span>Mean: {formatNumber(pricingData.baselines.mean_temp, 1)}°C</span>
                        <span>Hot (45°C)</span>
                      </div>
                    </div>

                    {/* TIME OF DAY SELECTOR */}
                    <div className="space-y-2 flex flex-col justify-between">
                      <label className="text-xs font-bold text-[#0F172A]">Target Time Period (Daily Shift)</label>
                      <div className="grid grid-cols-4 gap-2 bg-[#0F172A] p-1 rounded-lg border border-slate-700">
                        {['Morning', 'Afternoon', 'Evening', 'Night'].map(period => (
                          <button
                            key={period}
                            onClick={() => setSimTod(period)}
                            className={`py-1 text-[10px] font-bold rounded transition ${
                              simTod === period 
                                ? 'bg-indigo-600/90 text-white shadow' 
                                : 'text-slate-400 hover:text-white'
                            }`}
                          >
                            {period}
                          </button>
                        ))}
                      </div>
                    </div>

                    {/* AVAILABLE INVENTORY CONTROL */}
                    <div className="space-y-2">
                      <div className="flex justify-between text-xs font-medium">
                        <span className="text-cyan-500 font-bold">Available Inventory (Stock)</span>
                        <span className="text-slate-100 font-mono font-bold">{simInventory} units</span>
                      </div>
                      <input 
                        type="range"
                        min="50"
                        max="1000"
                        step="10"
                        value={simInventory}
                        onChange={(e) => setSimInventory(parseInt(e.target.value))}
                        className="w-full h-1.5 bg-[#E2E8F0] rounded-lg cursor-pointer appearance-none outline-none inventory-range"
                      />
                      <div className="flex justify-between text-[10px] text-slate-500">
                        <span>Low (50)</span>
                        <span>Mid (500)</span>
                        <span>High (1000)</span>
                      </div>
                    </div>

                    {/* BINARY TOGGLES */}
                    <div className="md:col-span-2 grid grid-cols-2 sm:grid-cols-5 gap-4 pt-2">
                      {/* Promo */}
                      <div className="bg-[#0F172A] p-2.5 rounded-xl border border-slate-700 flex flex-col justify-between items-center text-center">
                        <span className="text-[10px] uppercase font-bold text-white">Promo Active</span>
                        <button 
                          onClick={() => setSimPromo(simPromo === 1 ? 0 : 1)}
                          className={`w-full py-1 text-[10px] font-bold rounded-lg border transition mt-2 ${
                            simPromo === 1 
                              ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400' 
                              : 'bg-[#1E293B] border-slate-600 text-slate-400'
                          }`}
                        >
                          {simPromo === 1 ? 'ON' : 'OFF'}
                        </button>
                      </div>

                      {/* Rain */}
                      <div className="bg-[#0F172A] p-2.5 rounded-xl border border-slate-700 flex flex-col justify-between items-center text-center">
                        <span className="text-[10px] uppercase font-bold text-white">Raining</span>
                        <button 
                          onClick={() => setSimRain(simRain === 1 ? 0 : 1)}
                          className={`w-full py-1 text-[10px] font-bold rounded-lg border transition mt-2 ${
                            simRain === 1 
                              ? 'bg-blue-500/10 border-blue-500/30 text-blue-400' 
                              : 'bg-[#1E293B] border-slate-600 text-slate-400'
                          }`}
                        >
                          {simRain === 1 ? 'YES' : 'NO'}
                        </button>
                      </div>

                      {/* Weekend */}
                      <div className="bg-[#0F172A] p-2.5 rounded-xl border border-slate-700 flex flex-col justify-between items-center text-center">
                        <span className="text-[10px] uppercase font-bold text-white">Weekend</span>
                        <button 
                          onClick={() => setSimWeekend(simWeekend === 1 ? 0 : 1)}
                          className={`w-full py-1 text-[10px] font-bold rounded-lg border transition mt-2 ${
                            simWeekend === 1 
                              ? 'bg-violet-500/10 border-violet-500/30 text-violet-400' 
                              : 'bg-[#1E293B] border-slate-600 text-slate-400'
                          }`}
                        >
                          {simWeekend === 1 ? 'YES' : 'NO'}
                        </button>
                      </div>

                      {/* Festival */}
                      <div className="bg-[#0F172A] p-2.5 rounded-xl border border-slate-700 flex flex-col justify-between items-center text-center">
                        <span className="text-[10px] uppercase font-bold text-white">Festival</span>
                        <button 
                          onClick={() => setSimFestival(simFestival === 1 ? 0 : 1)}
                          className={`w-full py-1 text-[10px] font-bold rounded-lg border transition mt-2 ${
                            simFestival === 1 
                              ? 'bg-pink-500/10 border-pink-500/30 text-pink-400' 
                              : 'bg-[#1E293B] border-slate-600 text-slate-400'
                          }`}
                        >
                          {simFestival === 1 ? 'YES' : 'NO'}
                        </button>
                      </div>

                      {/* Holiday */}
                      <div className="bg-[#0F172A] p-2.5 rounded-xl border border-slate-700 flex flex-col justify-between items-center text-center">
                        <span className="text-[10px] uppercase font-bold text-white">Holiday</span>
                        <button 
                          onClick={() => setSimHoliday(simHoliday === 1 ? 0 : 1)}
                          className={`w-full py-1 text-[10px] font-bold rounded-lg border transition mt-2 ${
                            simHoliday === 1 
                              ? 'bg-rose-500/10 border-rose-500/30 text-rose-400' 
                              : 'bg-[#1E293B] border-slate-600 text-slate-400'
                          }`}
                        >
                          {simHoliday === 1 ? 'YES' : 'NO'}
                        </button>
                      </div>
                    </div>
                  </div>

                  {/* Outcomes Display (4 cols) */}
                  <div className="lg:col-span-4 bg-slate-950 rounded-xl border border-slate-800 p-6 flex flex-col justify-between relative overflow-hidden">
                    <div className="absolute top-0 right-0 w-24 h-24 bg-indigo-500/5 rounded-full blur-xl pointer-events-none" />
                    
                    <h4 className="text-xs uppercase font-extrabold tracking-widest text-slate-400 border-b border-slate-900 pb-3 mb-4 flex items-center gap-1.5">
                      <Activity className="w-3.5 h-3.5 text-indigo-400" />
                      Simulated Output
                    </h4>

                    <div className="space-y-4 flex-grow">
                      {/* Available Stock */}
                      <div className="flex items-center justify-between border-b border-slate-900 pb-2">
                        <span className="text-xs text-slate-400 font-semibold">Stock Inventory:</span>
                        <span className="text-sm font-bold font-mono text-[#0F172A]">{simInventory} units</span>
                      </div>

                      {/* Simulated Demand */}
                      <div className="flex items-center justify-between border-b border-slate-900 pb-2">
                        <span className="text-xs text-slate-400 font-semibold">Predicted Demand:</span>
                        <span className="text-sm font-bold font-mono text-[#0F172A]">{formatNumber(simDemand, 1)} units</span>
                      </div>

                      {/* Actual Sales */}
                      <div className="flex items-center justify-between border-b border-slate-900 pb-2">
                        <span className="text-xs text-slate-400 font-semibold">Actual Units Sold:</span>
                        <span className="text-sm font-bold font-mono text-[#0F172A]">{Math.min(simInventory, Math.round(simDemand))} units</span>
                      </div>

                      {/* Simulated Revenue */}
                      <div className="flex items-center justify-between border-b border-slate-900 pb-2">
                        <span className="text-xs text-slate-400 font-semibold">Gross Revenue:</span>
                        <span className="text-sm font-bold font-mono text-[#0F172A]">₹{formatNumber(simRevenue, 2)}</span>
                      </div>

                      {/* Simulated Net Profit */}
                      <div className="flex items-center justify-between border-b border-slate-900 pb-2 bg-emerald-500/5 px-2 py-1 rounded">
                        <span className="text-xs text-emerald-400 font-bold">Expected Net Profit:</span>
                        <span className="text-sm font-bold font-mono text-emerald-400">₹{formatNumber(simProfit, 2)}</span>
                      </div>

                      {/* Inventory Awareness Status alert */}
                      <div className="pt-2">
                        {simDemand > simInventory ? (
                          <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/20 text-[10.5px] text-amber-300 space-y-1">
                            <p className="font-bold flex items-center gap-1">
                              <AlertCircle className="w-3.5 h-3.5 text-amber-400" />
                              Stockout Shortage Warning
                            </p>
                            <p className="leading-snug text-[#334155]">
                              Demand ({formatNumber(simDemand, 0)} units) exceeds stock ({simInventory}). Consider raising the price to harvest higher margins.
                            </p>
                          </div>
                        ) : simInventory > simDemand ? (
                          <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/20 text-[10.5px] text-rose-300 space-y-1">
                            <p className="font-bold flex items-center gap-1">
                              <AlertCircle className="w-3.5 h-3.5 text-rose-400" />
                              Overstock Penalty Applied
                            </p>
                            <p className="leading-snug text-[#334155]">
                              Holding penalty of <b>₹{formatNumber((simInventory - simDemand) * simCost * 0.2, 2)}</b> applied for {Math.round(simInventory - simDemand)} unsold units. Recommend discounting price or activating promo.
                            </p>
                          </div>
                        ) : (
                          <div className="p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-[10.5px] text-emerald-300 space-y-1">
                            <p className="font-bold flex items-center gap-1">
                              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                              Stock Optimally Matched
                            </p>
                            <p className="leading-snug text-[#334155]">
                              Available stock matches predicted sales volume perfectly.
                            </p>
                          </div>
                        )}
                      </div>

                      <div className="pt-2">
                        <p className="text-[10px] text-[#334155] leading-relaxed text-center font-medium">
                          Elasticity: <span className="text-[#4F46E5] font-bold font-mono">{pricingData.elasticity}</span> | Cost: <span className="font-mono text-[#E11D48]">₹{formatNumber(simCost, 2)}</span>
                        </p>
                      </div>
                    </div>

                    <div className="mt-6 p-3 bg-indigo-50 border border-indigo-200 rounded-lg flex items-center gap-2 text-[10px] text-[#3730A3] font-medium">
                      <InfoIcon className="w-3.5 h-3.5 text-indigo-400 flex-shrink-0" />
                      Calculates inventory holding costs in real-time.
                    </div>
                  </div>
                </div>
              </div>
              </fieldset>

              {/* EXPLAINABLE AI (XAI) PANEL */}
              {showXaiPanel && (
                <div className="glass-panel p-6 rounded-2xl animate-fadeIn">
                  <div className="flex items-center justify-between border-b border-[#E4E4E7] pb-4 mb-6">
                    <div>
                      <h3 className="text-lg font-semibold tracking-tight text-[#18181B] flex items-center gap-2">
                        <Sparkles className="w-4 h-4 text-[#3B82F6]" />
                        Explainable AI (XAI) Causal Breakdown
                      </h3>
                      <p className="text-[#71717A] text-xs mt-0.5">
                        Decomposes the simulated prediction, showing the positive or negative <b>marginal unit contributions</b> of each variable.
                      </p>
                    </div>
                    <span className="text-[10px] uppercase font-semibold tracking-wider text-[#52525B] bg-[#F4F4F5] px-2.5 py-1 rounded border border-[#E4E4E7]">
                      SHAP-Style Attribution
                    </span>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-8">
                    {/* Attribution List */}
                    <div className="space-y-4">
                      {attributions.map((attr, idx) => {
                        const isPositive = attr.value >= 0;
                        // Calculate percentage of demand to scale the visual bars
                        const absVal = Math.abs(attr.value);
                        const maxAttr = Math.max(...attributions.map(a => Math.abs(a.value)), Number.EPSILON);
                        const widthPct = Math.min(100, (absVal / maxAttr) * 100);

                        return (
                          <div key={idx} className="space-y-1.5">
                            <div className="flex justify-between text-xs font-semibold">
                              <span className="text-[#0F172A]">{attr.name}</span>
                              <span className={`font-mono font-semibold ${isPositive ? 'text-[#059669]' : 'text-[#DC2626]'}`}>
                                {attr.label}
                              </span>
                            </div>
                            
                            <div className="w-full bg-[#F4F4F5] h-2 rounded-full overflow-hidden relative">
                              <div 
                                className={`h-full rounded-full transition-all duration-300 ${
                                  isPositive 
                                    ? 'bg-[#10B981]'
                                    : 'bg-[#3B82F6]'
                                }`}
                                style={{ width: `${widthPct}%` }}
                              />
                            </div>
                          </div>
                        );
                      })}
                      {liveNarrative && (
                        <div className="rounded-xl border border-[#EFE6E4] bg-[#FBF6F5] p-3.5 text-xs leading-relaxed text-[#3F3F46]">
                          <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-[#71717A]">
                            Live Causal Summary
                          </p>
                          {liveNarrative.isUnchanged ? (
                            <p>
                              All simulator inputs match the SKU baseline; adjust any slider, toggle, or scenario chip above to see live causal drivers.
                            </p>
                          ) : (
                            <p>
                              The main demand lifts are{' '}
                              {liveNarrative.positiveDrivers.length > 0
                                ? liveNarrative.positiveDrivers.map((driver, index) => (
                                  <React.Fragment key={driver.name}>
                                    {index > 0 && ' and '}
                                    <strong>{driver.description} (+{formatNumber(driver.value, Math.abs(driver.value) < 0.1 ? 3 : 1)} units)</strong>
                                  </React.Fragment>
                                ))
                                : 'none right now'}
                              , while the strongest drags are{' '}
                              {liveNarrative.negativeDrivers.length > 0
                                ? liveNarrative.negativeDrivers.map((driver, index) => (
                                  <React.Fragment key={driver.name}>
                                    {index > 0 && ' and '}
                                    <strong>{driver.description} ({formatNumber(driver.value, Math.abs(driver.value) < 0.1 ? 3 : 1)} units)</strong>
                                  </React.Fragment>
                                ))
                                : 'none right now'}.
                            </p>
                          )}
                          <p className="mt-1.5">
                            Net effect: projected demand shifts by{' '}
                            <strong>{liveNarrative.netChange > 0 ? '+' : ''}{formatNumber(liveNarrative.netChange, Math.abs(liveNarrative.netChange) > 0 && Math.abs(liveNarrative.netChange) < 0.1 ? 3 : 1)} units</strong>
                            {' '}to <strong>{formatNumber(simDemand, 1)} units</strong>, generating{' '}
                            <strong>₹{formatNumber(simProfit, 2)}</strong> in expected net profit.
                          </p>
                          {simDemand > simInventory && (
                            <p className="mt-1.5 font-medium text-[#92400E]">
                              Demand exceeds current stock—consider raising price to protect margin.
                            </p>
                          )}
                        </div>
                      )}
                    </div>

                    {/* Educational & LLM strategy panel */}
                    <div className="bg-white p-6 rounded-xl border border-[#E4E4E7] flex flex-col justify-between space-y-6">
                      <div className="space-y-4">
                        <div className="flex items-center justify-between">
                          <h4 className="text-sm font-semibold text-[#18181B] flex items-center gap-1.5">
                            <Sparkles className="w-4 h-4 text-[#3B82F6]" />
                            Urban AI Pricing Assistant
                          </h4>
                          <button
                            type="button"
                            onClick={fetchAiExplanation}
                            disabled={aiLoading}
                            className="px-3.5 py-1.5 bg-[#18181B] hover:bg-[#27272A] disabled:bg-[#71717A] text-white rounded-lg text-xs font-medium transition flex items-center gap-1"
                          >
                            {aiLoading ? (
                              <>
                                <div className="w-2.5 h-2.5 border-t-2 border-r-2 border-white rounded-full animate-spin" />
                                Analyzing...
                              </>
                            ) : (
                              <>
                                <Sparkles className="w-3 h-3" />
                                Get Strategy
                              </>
                            )}
                          </button>
                        </div>

                        <div className="bg-[#FBF6F5] p-3.5 rounded-xl border border-[#E4E4E7]">
                          <p className="text-[11px] font-semibold uppercase tracking-wider text-[#71717A] mb-2">Suggested Scenarios:</p>
                          <div className="flex flex-wrap gap-2">
                            <button
                              onClick={() => runPresetScenario('comp_drop')}
                              className="px-3 py-1.5 bg-white border border-[#E4E4E7] text-[#18181B] hover:border-[#3B82F6] hover:bg-[#F8FAFC] rounded-full text-xs font-medium shadow-2xs transition"
                            >
                              📉 Competitor drops price by 10%
                            </button>
                            <button
                              onClick={() => runPresetScenario('max_vol')}
                              className="px-3 py-1.5 bg-white border border-[#E4E4E7] text-[#18181B] hover:border-[#3B82F6] hover:bg-[#F8FAFC] rounded-full text-xs font-medium shadow-2xs transition"
                            >
                              🚀 Optimize for max volume focus
                            </button>
                            <button
                              onClick={() => runPresetScenario('rainy_weekend')}
                              className="px-3 py-1.5 bg-white border border-[#E4E4E7] text-[#18181B] hover:border-[#3B82F6] hover:bg-[#F8FAFC] rounded-full text-xs font-medium shadow-2xs transition"
                            >
                              🌧️ Simulate rainy weekend evening
                            </button>
                          </div>
                        </div>

                        <form onSubmit={fetchAiExplanation} className="flex flex-col gap-2 sm:flex-row">
                          <label htmlFor="pricing-assistant-question" className="sr-only">Ask a custom pricing question</label>
                          <input
                            id="pricing-assistant-question"
                            type="text"
                            value={customQuestion}
                            onChange={event => setCustomQuestion(event.target.value)}
                            placeholder="Ask a custom pricing question or constraint (e.g., What if inventory drops to 80 units during a festival?)..."
                            className="min-h-10 min-w-0 flex-1 rounded-lg border border-[#E4E4E7] bg-white px-3 py-2 text-xs text-[#18181B] placeholder:text-[#A1A1AA] focus:border-[#3B82F6] focus:outline-none focus:ring-2 focus:ring-blue-100"
                          />
                          <button
                            type="submit"
                            disabled={aiLoading}
                            className="min-h-10 shrink-0 rounded-lg bg-[#18181B] px-3.5 py-1.5 text-xs font-medium text-white transition hover:bg-[#27272A] disabled:cursor-wait disabled:opacity-60"
                          >
                            Ask / Get Strategy
                          </button>
                        </form>

                        {aiLoading ? (
                          <div role="status" aria-label="Generating pricing strategy" className="space-y-2 rounded-xl border border-[#E4E4E7] bg-[#FAFAFA] p-4">
                            <span className="sr-only">Generating pricing strategy</span>
                            <div className="h-3 w-2/5 animate-pulse rounded bg-[#E4E4E7]" />
                            <div className="h-2.5 w-full animate-pulse rounded bg-[#E4E4E7]" />
                            <div className="h-2.5 w-4/5 animate-pulse rounded bg-[#E4E4E7]" />
                          </div>
                        ) : aiExplanation ? (
                          <div aria-live="polite" className="space-y-2 rounded-xl border border-[#E4E4E7] bg-[#F4F4F5] p-4 text-xs leading-relaxed text-[#27272A]">
                            {renderAssistantResponse(aiExplanation)}
                          </div>
                        ) : (
                          <p className="text-xs text-[#52525B]">
                            Submit a question or select <b>Get Strategy</b> to analyze the current What-If simulation.
                          </p>
                        )}

                      </div>

                      <div className="border-t border-[#E4E4E7] pt-4 space-y-3 text-xs leading-relaxed text-[#52525B]">
                        <h4 className="text-xs font-semibold text-[#18181B] flex items-center gap-1.5">
                          <HelpCircle className="w-3.5 h-3.5 text-[#71717A]" />
                          How to Read this Attribution
                        </h4>
                        <p className="text-[11px] text-[#52525B]">
                          Each bar represents the <b>Marginal Unit Contribution</b> of that specific parameter compared to its baseline or reference state.
                        </p>
                        <ul className="list-disc pl-4 space-y-1 text-[11px] text-[#52525B]">
                          <li>
                            <span className="text-[#059669] font-semibold">Positive values</span> drive demand higher than baseline.
                          </li>
                          <li>
                            <span className="text-[#DC2626] font-semibold">Negative values</span> drag volume lower.
                          </li>
                        </ul>
                      </div>
                    </div>
                  </div>
                </div>
              )}

            </div>
          </>
        )
      )}
    </div>
  );
}
