'use client';

import { useState } from 'react';
import { useMiniAppCopy } from '@/lib/miniapp-copy';

type Link = { id: string; label: string; format: string; url: string };
type LinkList = { subscriptions: Link[]; configs: Link[]; page: string };

export function RebeccaLinks({serviceId, api, openLink}: {
  serviceId: number;
  api: <T,>(path: string, body?: unknown) => Promise<T>;
  openLink: (url: string) => void;
}) {
  const [links, setLinks] = useState<LinkList>();
  const [qr, setQr] = useState<{ label: string; png: string }>();
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const text = useMiniAppCopy();
  const path = `/services/${serviceId}/rebecca-links`;

  async function load() {
    setBusy(true);
    setStatus('');
    setQr(undefined);
    try {
      setLinks(await api<LinkList>(path));
    } catch (error) {
      setStatus((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function showQr(link: Link) {
    setBusy(true);
    setStatus('');
    setQr(undefined);
    try {
      const { png, url } = await api<{ png: string; url: string }>(`${path}?qr=${encodeURIComponent(link.id)}`);
      setQr({ label: link.label, png });
      setLinks(previous => previous && ({
        ...previous,
        subscriptions: previous.subscriptions.map(row => row.id === link.id ? {...row, url} : row),
        configs: previous.configs.map(row => row.id === link.id ? {...row, url} : row),
        page: link.id === 'primary' ? url : previous.page,
      }));
    } catch (error) {
      setStatus((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function copy(link: Link) {
    try {
      await navigator.clipboard.writeText(link.url);
      setStatus(text('profiles.text.rebecca_copied'));
    } catch {
      setStatus(text('profiles.text.rebecca_manual_copy'));
    }
  }

  function renderLink(link: Link) {
    return <div key={link.id} className="ma-card">
      <strong>{link.label}</strong>
      <input aria-label={link.label} value={link.url} readOnly dir="ltr" onFocus={event => event.currentTarget.select()} />
      <div className="ma-grid">
        <button className="ma-secondary" onClick={() => void copy(link)}>{text('profiles.button.rebecca_copy')}</button>
        <button className="ma-secondary" disabled={busy} onClick={() => void showQr(link)}>QR</button>
        {link.format === 'file' && <button className="ma-secondary" onClick={() => openLink(link.url)}>{text('profiles.button.rebecca_download')}</button>}
        {link.id !== 'primary' && !link.id.startsWith('config-') &&
          <button className="ma-secondary" onClick={() => openLink(link.url)}>{text('profiles.button.rebecca_page')}</button>}
      </div>
    </div>;
  }

  return <div className="ma-card">
    <button className="ma-secondary" disabled={busy} onClick={() => void load()}>{busy ? text('profiles.button.rebecca_loading') : text('profiles.button.rebecca_links')}</button>
    {status && <p role="status">{status}</p>}
    {qr && <figure><img src={`data:image/png;base64,${qr.png}`} width={200} height={200} alt={`${qr.label} QR`} /><figcaption>{qr.label}</figcaption></figure>}
    {links?.page && <button className="ma-secondary" onClick={() => openLink(links.page)}>{text('profiles.button.rebecca_page')}</button>}
    {links?.subscriptions.map(renderLink)}
    {!!links?.configs.length && <h3>{text('profiles.text.rebecca_configs')}</h3>}
    {links?.configs.map(renderLink)}
  </div>;
}
