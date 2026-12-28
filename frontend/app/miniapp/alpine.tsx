'use client';
import { useState } from 'react';
import { ArrowLeft, ArrowRight, Coins, Layers3 } from 'lucide-react';
import { useMiniAppCopy } from '@/lib/miniapp-copy';

export function AlpineTitle({ context, title, back }: { context: string; title: string; back: () => void }) {
  const copy = useMiniAppCopy();
  return (
    <div className="ma-page-title">
      <button className="ma-back" onClick={back} aria-label={copy('home.text.back')} title={context}>
        <ArrowRight size={17} />
        <span className="sr-only">{context}</span>
      </button>
      <h1>{title}</h1>
    </div>
  );
}

export function CapacityBar({ remaining }: { remaining: number }) {
  const value = Math.min(100, Math.max(0, remaining));
  return (
    <div aria-hidden="true" className="ma-progress">
      <span style={{ width: value + '%' }} />
    </div>
  );
}

type Option = {
  id: number;
  title: string;
  server: string;
  volume_gb: number;
  duration_days: number;
  unlimited: boolean;
  price: string;
  custom_tariff?: unknown;
};

const fa = new Intl.NumberFormat('fa-IR', { maximumFractionDigits: 1 });

// A visual selection stays local. Only Continue opens the existing checkout.
export function PlanChoices({
  items,
  category,
  onBack,
  onChoose,
}: {
  items: Option[];
  category: string;
  onBack: () => void;
  onChoose: (id: number) => void;
}) {
  const copy = useMiniAppCopy();
  const [picked, setPicked] = useState<number | null>(null);
  const selected = items.find((plan) => plan.id === picked) ?? (picked === null ? items[0] : undefined);
  return (
    <>
      <div className="ma-section ma-row">
        <h2>{category}</h2>
        <button className="ma-text" onClick={onBack}>
          {copy('home.button.category')}
          <ArrowLeft size={16} />
        </button>
      </div>
      <fieldset className="ma-plan-list">
        <legend className="sr-only">{copy('home.text.a162f5e489')}</legend>
        {items.map((plan, index) => {
          return (
            <label
              key={plan.id}
              className={'ma-card ma-plan ma-choice' + (selected?.id === plan.id ? ' is-chosen' : '')}
            >
              <span className="ma-peak" aria-hidden="true" data-peak={index % 3} />
              <span className="ma-option">
                <strong>{plan.title}</strong>
                {!plan.custom_tariff && (
                  <small>
                    {plan.unlimited ? copy('home.button.93c139d48b') : fa.format(plan.volume_gb) + ' گیگ'} ·{' '}
                    {fa.format(plan.duration_days)} {copy('home.button.c48a4b443d')}
                  </small>
                )}
                <small>{plan.server}</small>
              </span>
              <b className="ma-price">{plan.price}</b>
              <input
                type="radio"
                name="tariff"
                checked={selected?.id === plan.id}
                onChange={() => setPicked(plan.id)}
              />
            </label>
          );
        })}
      </fieldset>
      {items.length > 0 ? (
        <>
          {selected && !selected.custom_tariff && (
            <div className="ma-total ma-row" aria-live="polite">
              <span><Coins size={18} /> {copy('home.text.amount')}</span>
              <strong>{selected.price}</strong>
            </div>
          )}
          <small className="ma-quote-note">{copy('home.text.plan_hint')}</small>
          <button
            className="ma-primary"
            disabled={!selected}
            onClick={() => selected && onChoose(selected.id)}
          >
            {copy('home.button.continue')}
            <ArrowLeft size={20} />
          </button>
        </>
      ) : (
        <div className="ma-empty">
          <Layers3 />
          {copy('home.text.a4a2d425b3')}
        </div>
      )}
    </>
  );
}
