'use client';
import { useId } from 'react';
import { Minus, Monitor, Plus } from 'lucide-react';
import { useMiniAppCopy } from '@/lib/miniapp-copy';

type DeviceLimitProps = {
  label: string;
  hint?: string;
  value: string;
  disabled: boolean;
  onChange: (value: string) => void;
};

export function DeviceLimit({ label, hint, value, disabled, onChange }: DeviceLimitProps) {
  const id = useId();
  const copy = useMiniAppCopy();
  const adjust = (delta: number) => {
    onChange(String(Math.min(10, Math.max(0, Math.trunc(Number(value)) + delta))));
  };
  return (
    <div className="ma-device">
      <label htmlFor={id}><Monitor size={18} /> {label}</label>
      <div className="ma-counter" dir="ltr">
        <button type="button" aria-label={copy('actions.button.fewer_devices')}
          disabled={disabled || Number(value) <= 0} onClick={() => adjust(-1)}>
          <Minus size={17} />
        </button>
        <input id={id} type="number" min="0" max="10" inputMode="numeric"
          value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}
          aria-describedby={hint ? id + '-hint' : undefined} />
        <button type="button" aria-label={copy('actions.button.more_devices')}
          disabled={disabled || Number(value) >= 10} onClick={() => adjust(1)}>
          <Plus size={17} />
        </button>
      </div>
      {hint && <small id={id + '-hint'}>{hint}</small>}
    </div>
  );
}
