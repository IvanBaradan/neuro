const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000';

export async function createTask(goal) {
  const res = await fetch(`${API_BASE}/api/tasks`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ goal }),
  });
  if (!res.ok) throw new Error('Failed to create task');
  return res.json();
}

export function subscribeEvents(taskId, onEvent) {
  const url = `${API_BASE}/api/tasks/${taskId}/events`;
  const es = new EventSource(url);
  const handler = (e) => {
    try {
      const parsed = JSON.parse(e.data);
      onEvent(parsed);
    } catch (err) {
      console.error('parse error', err);
    }
  };
  es.onmessage = handler;
  ['action', 'observation', 'artifact', 'warn', 'error', 'done', 'plan', 'info', 'reflect'].forEach((t) =>
    es.addEventListener(t, handler),
  );
  es.addEventListener('close', () => {
    es.close();
  });
  es.onerror = (err) => {
    console.error('SSE error', err);
    es.close();
  };
  return () => es.close();
}

