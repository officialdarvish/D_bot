'use client';
import { useMiniAppCopy } from '@/lib/miniapp-copy';

export function MiniAppPurchaseSteps({ current }: { current: number }) {
  const copy = useMiniAppCopy();
  const labels = [
    copy('steps.text.category'),
    copy('steps.text.plan'),
    copy('steps.text.name'),
    copy('steps.text.payment'),
    copy('steps.text.review'),
    copy('steps.text.delivery'),
  ];
  const fa = new Intl.NumberFormat('fa-IR');
  return (
    <div className="ma-checkout-steps">
      <ol aria-label={copy('steps.text.b283bd7456')}>
        {labels.map((label, index) => (
          <li
            key={index}
            aria-current={index === current ? 'step' : undefined}
            className={index === current ? 'active' : index < current ? 'done' : ''}
          >
            <span className="sr-only">{label}</span>
          </li>
        ))}
      </ol>
      <small>
        {copy('steps.text.position', { step: fa.format(current + 1), count: fa.format(labels.length) })}
      </small>
    </div>
  );
}
