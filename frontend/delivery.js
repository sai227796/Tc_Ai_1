// Only retry idempotent reads. A failed read must never submit a second AI task.
function pause(ms, signal) {
  signal.throwIfAborted();
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", stop);
      resolve();
    }, ms);
    function stop() {
      clearTimeout(timer);
      reject(signal.reason);
    }
    signal.addEventListener("abort", stop, { once: true });
  });
}

function retryDelay(response, failures) {
  const header = response?.headers.get("Retry-After");
  const delay = header && (/^\d+$/.test(header) ? Number(header) * 1000 : Date.parse(header) - Date.now());
  return Math.max(delay || 0, Math.min(15000, 1000 * 2 ** Math.min(failures, 4)) + Math.random() * 750);
}

export async function receiveJob(id, signal, progress, sleep = pause) {
  let failures = 0;
  let key = null;
  const started = Date.now();
  while (Date.now() - started < 40 * 60 * 1000) {
    signal.throwIfAborted();
    let response, value;
    try {
      response = await fetch(key ? "/api/history" : "/api/jobs/" + encodeURIComponent(id), {
        cache: "no-store",
        signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]),
      });
      if (response.ok) value = await response.json();
    } catch {
      signal.throwIfAborted();
      // Network interruption, stalled request, or a truncated JSON body.
    }
    signal.throwIfAborted();
    if (response && !response.ok && response.status < 500 && ![408, 425, 429].includes(response.status)) {
      if ([401, 403, 404, 410].includes(response.status)) sessionStorage.removeItem("aiJob");
      throw Error("Job unavailable or session expired.");
    }
    if (key) {
      if (Array.isArray(value) && value.some(item => item.id === key && item.messages?.length)) {
        return { key, history: value };
      }
    } else if (value?.state === "error") {
      sessionStorage.removeItem("aiJob");
      throw Error(value.result);
    } else if (value?.state === "done" && value.result) {
      key = value.result;
      failures = 0;
      continue;
    } else if (["waiting", "running"].includes(value?.state)) {
      progress(value.stages, value.partial);
      failures = 0;
      await sleep(3000, signal);
      continue;
    }
    progress([key ? "Reconnecting to load your answer…" : "Reconnecting to your question…"]);
    await sleep(retryDelay(response, failures++), signal);
  }
  throw Error("Unable to reconnect within the job window. Check chat history.");
}
