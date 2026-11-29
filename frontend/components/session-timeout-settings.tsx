'use client';

import { useId, useState, type FormEvent } from 'react';
import { Clock, Save } from 'lucide-react';
import { submitForm } from '@/lib/api';
import { useSettingsLanguage } from '@/lib/settings-language';

export type WebSessionTimeout = { minutes: number; min_minutes: number; max_minutes: number };

export function SessionTimeoutSettings({ config, show, setAuthRequired }: {
  config: WebSessionTimeout;
  show: (message: string, good: boolean) => void;
  setAuthRequired: (required: boolean) => void;
}) {
  const { s, language, failure } = useSettingsLanguage();
  const id = useId();
  const [saved, setSaved] = useState(config.minutes);
  const [draft, setDraft] = useState(String(config.minutes));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const { min_minutes: min, max_minutes: max } = config;
  const minutes = Number(draft);
  const valid = /^\d+$/.test(draft.trim()) && minutes >= min && minutes <= max;
  const canSave = valid && minutes !== saved && !busy;
  const minLabel = min.toLocaleString(language);
  const maxLabel = max.toLocaleString(language);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSave) return;
    setBusy(true);
    setError('');
    try {
      await submitForm('/admin/settings/session-timeout', { timeout_minutes: minutes });
      setSaved(minutes);
      setDraft(String(minutes));
      show(s('Web session timeout saved.', 'زمان انقضای نشست وب ذخیره شد.'), true);
    } catch (err) {
      if (err instanceof Error && err.message === 'AUTH_REQUIRED') setAuthRequired(true);
      setError(failure(err));
    } finally {
      setBusy(false);
    }
  }

  return <form className="card settings-card" onSubmit={save} aria-labelledby={`${id}-title`} aria-busy={busy}>
    <header className="settings-card-head">
      <Clock size={20} aria-hidden="true" />
      <div>
        <h2 id={`${id}-title`}>{s('Web panel session timeout', 'زمان انقضای نشست وب‌پنل')}</h2>
        <p className="muted">{s('Applies the next time you sign in.', 'از ورود بعدی به وب‌پنل اعمال می‌شود.')}</p>
      </div>
    </header>
    <label className="form-field">
      <span>{s('Session duration (minutes)', 'مدت نشست (دقیقه)')}</span>
      <input name="timeout_minutes" type="text" inputMode="numeric" dir="ltr" required
        value={draft} disabled={busy} aria-invalid={!valid} aria-describedby={`${id}-range`}
        onChange={event => {
          const value = event.target.value.replace(/[۰-۹٠-٩]/g, digit => String(digit.charCodeAt(0) % 16));
          setDraft(value);
          setError('');
        }} />
    </label>
    <p className={valid ? 'settings-help' : 'settings-error'} id={`${id}-range`}>
      {s(`Enter a whole number from ${minLabel} to ${maxLabel}.`, `یک عدد صحیح از ${minLabel} تا ${maxLabel} وارد کنید.`)}
    </p>
    {error && <p className="settings-error" role="alert">{error}</p>}
    <div className="settings-actions">
      <button className="btn primary" type="submit" disabled={!canSave}>
        <Save size={16} aria-hidden="true" />{busy ? s('Saving…', 'در حال ذخیره…') : s('Save timeout', 'ذخیره تایم‌اوت')}
      </button>
    </div>
  </form>;
}
