import { useCallback, useEffect, useMemo, useState } from 'react';
import { createTask, subscribeEvents } from './api';
import './styles.css';

export default function App() {
  const [goal, setGoal] = useState('');
  const [taskId, setTaskId] = useState(null);
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const startTask = useCallback(
    async (e) => {
      e.preventDefault();
      setError('');
      setEvents([]);
      setTaskId(null);
      setLoading(true);
      try {
        const res = await createTask(goal.trim());
        setTaskId(res.task_id);
      } catch (err) {
        setError(err.message || 'Ошибка создания задачи');
      } finally {
        setLoading(false);
      }
    },
    [goal],
  );

  useEffect(() => {
    if (!taskId) return undefined;
    const unsub = subscribeEvents(taskId, (ev) => {
      setEvents((prev) => [...prev, ev]);
    });
    return () => unsub && unsub();
  }, [taskId]);

  const status = useMemo(() => {
    const last = events[events.length - 1];
    if (!last) return 'idle';
    if (last.type === 'done') return 'done';
    return 'running';
  }, [events]);

  const artifacts = events.filter((e) => e.type === 'artifact' && e.data?.path);
  const apiBase = import.meta.env.VITE_API_BASE || 'http://localhost:8000';
  const result = (events.findLast?.((e) => e.type === 'result') || events.filter((e) => e.type === 'result').slice(-1)[0]) || null;

  return (
    <div style={styles.page}>
      <div style={styles.panel}>
        <h1>AI Browser Agent</h1>
        <form onSubmit={startTask} style={styles.form}>
          <label style={styles.label}>Опишите задачу</label>
          <textarea
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            placeholder="Например: найди ближайшие кофейни и выпиши часы работы"
            style={styles.textarea}
            rows={4}
          />
          <button type="submit" disabled={!goal.trim() || loading} style={styles.button}>
            {loading ? 'Создание...' : 'Запустить'}
          </button>
        </form>
        {error && <div style={styles.error}>{error}</div>}
        {taskId && <div style={styles.badge}>Task: {taskId}</div>}
        <div style={styles.status}>Статус: {status}</div>
      </div>

      <div style={styles.log}>
        <h2>События</h2>
        {events.length === 0 && <div style={styles.muted}>Пока нет событий</div>}
        {events.map((ev, idx) => (
          <div key={idx} style={styles.event}>
            <span style={styles.eventType}>{ev.type}</span>
            <span>{ev.message}</span>
          </div>
        ))}

        {artifacts.length > 0 && (
          <div style={{ marginTop: '16px' }}>
            <h3>Артефакты</h3>
            <div style={styles.artifacts}>
              {artifacts.map((a, idx) => (
                <div key={idx} style={styles.artifactCard}>
                  <div style={styles.muted}>{a.data.path}</div>
                  <img
                    alt={a.data.path}
                    src={`${apiBase}/${a.data.path}`}
                    style={{ width: '100%', borderRadius: '8px', border: '1px solid #eee' }}
                  />
                </div>
              ))}
            </div>
          </div>
        )}

        {status === 'done' && (
          <div style={{ marginTop: '16px', padding: '12px', background: '#ecfdf3', borderRadius: '8px' }}>
            <strong>Итог:</strong> {result?.data?.summary || result?.message || 'Завершено'}
            {result?.data?.data && (
              <div style={{ marginTop: '8px', whiteSpace: 'pre-wrap', color: '#064e3b' }}>{result.data.data}</div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

const styles = {
  page: {
    display: 'grid',
    gridTemplateColumns: '1fr 1fr',
    gap: '24px',
    padding: '24px',
    fontFamily: 'Inter, system-ui, sans-serif',
  },
  panel: {
    background: '#f8f8fb',
    border: '1px solid #e5e7eb',
    borderRadius: '12px',
    padding: '20px',
  },
  form: {
    display: 'flex',
    flexDirection: 'column',
    gap: '12px',
  },
  label: {
    fontWeight: 600,
  },
  textarea: {
    width: '100%',
    padding: '12px',
    borderRadius: '8px',
    border: '1px solid #d1d5db',
    resize: 'vertical',
  },
  button: {
    padding: '12px',
    background: '#111827',
    color: '#fff',
    border: 'none',
    borderRadius: '8px',
    cursor: 'pointer',
  },
  error: {
    color: '#b91c1c',
    marginTop: '8px',
  },
  badge: {
    marginTop: '8px',
    display: 'inline-block',
    background: '#eef2ff',
    padding: '6px 10px',
    borderRadius: '8px',
    fontSize: '12px',
  },
  status: {
    marginTop: '8px',
    color: '#374151',
  },
  log: {
    background: '#fff',
    border: '1px solid #e5e7eb',
    borderRadius: '12px',
    padding: '20px',
    maxHeight: '80vh',
    overflow: 'auto',
  },
  muted: {
    color: '#9ca3af',
  },
  event: {
    padding: '8px 0',
    borderBottom: '1px solid #f0f0f0',
    display: 'flex',
    gap: '8px',
    alignItems: 'center',
  },
  eventType: {
    fontWeight: 600,
    color: '#2563eb',
    textTransform: 'uppercase',
    fontSize: '12px',
  },
  artifacts: {
    display: 'grid',
    gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))',
    gap: '12px',
  },
  artifactCard: {
    padding: '8px',
    border: '1px solid #e5e7eb',
    borderRadius: '8px',
    background: '#fff',
  },
};

