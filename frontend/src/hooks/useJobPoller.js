import { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch, readApiResponse } from '../api/client';

const TERMINAL = new Set(['SUCCESS', 'FAILURE', 'REVOKED']);

function delay(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException('Job polling stopped', 'AbortError'));
      return;
    }

    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException('Job polling stopped', 'AbortError'));
    };
    signal.addEventListener('abort', onAbort, { once: true });
  });
}

export default function useJobPoller({ pollIntervalMs = 2000, timeoutMs = 210000, maxNetworkRetries = 3 } = {}) {
  const [job, setJob] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);
  const controllerRef = useRef(null);

  const reset = useCallback(() => {
    controllerRef.current?.abort();
    setJob(null);
    setResult(null);
    setError(null);
    setLoading(false);
  }, []);

  const runJob = useCallback(async (endpoint, payload) => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    setLoading(true);
    setError(null);
    setResult(null);
    setJob({ status: 'SUBMITTING', progress: 0, stage: 'Submitting job' });
    try {
      const response = await apiFetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: controller.signal,
      });
      const submitted = await readApiResponse(response);
      if (!response.ok) throw new Error(submitted.detail || 'Could not start optimization job');
      const startedAt = Date.now();
      let retries = 0;
      let transientRetries = 0;
      let waitBeforeNextPoll = true;
      while (Date.now() - startedAt < timeoutMs) {
        if (waitBeforeNextPoll) await delay(pollIntervalMs, controller.signal);
        waitBeforeNextPoll = true;
        let statusResponse;
        try {
          statusResponse = await apiFetch(`/api/jobs/${submitted.job_id}`, { signal: controller.signal });
        } catch (fetchError) {
          if (fetchError.name === 'AbortError') throw fetchError;
          retries += 1;
          if (retries > maxNetworkRetries) throw fetchError;
          await delay(500 * (2 ** (retries - 1)), controller.signal);
          continue;
        }
        if (statusResponse.status === 429) {
          await delay(3000, controller.signal);
          waitBeforeNextPoll = false;
          continue;
        }
        if ([502, 503, 504].includes(statusResponse.status)) {
          if (transientRetries >= 5) {
            throw new Error(`Job status request failed (${statusResponse.status}) after 5 retries`);
          }
          transientRetries += 1;
          await delay(3000, controller.signal);
          waitBeforeNextPoll = false;
          continue;
        }
        if (!statusResponse.ok) {
          const statusError = new Error(`Job status request failed (${statusResponse.status})`);
          retries += 1;
          if (retries > maxNetworkRetries) throw statusError;
          await delay(500 * (2 ** (retries - 1)), controller.signal);
          continue;
        }
        retries = 0;
        transientRetries = 0;
        const current = await readApiResponse(statusResponse);
        setJob(current);
        if (TERMINAL.has(current.status)) {
          if (current.status === 'SUCCESS') {
            setResult(current.result);
            return current.result;
          }
          throw new Error(current.error?.message || 'Optimization job failed');
        }
      }
      throw new Error('Optimization job timed out while waiting for a result. You can retry safely.');
    } catch (jobError) {
      if (jobError.name !== 'AbortError') setError(jobError.message || 'Optimization job failed');
      throw jobError;
    } finally {
      if (controllerRef.current === controller) setLoading(false);
    }
  }, [maxNetworkRetries, pollIntervalMs, timeoutMs]);

  useEffect(() => () => controllerRef.current?.abort(), []);

  return { runJob, job, result, error, loading, reset };
}
