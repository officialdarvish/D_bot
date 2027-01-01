'use client';

import {BrandImage, usePanelTheme} from './panel-theme';
import { useMemo, useEffect, useRef, useState, type FormEvent, type PointerEvent } from 'react';
import { ArrowLeft, Bot, Eye, EyeOff, LockKeyhole, UserRound } from 'lucide-react';
import { LanguageSwitch } from '@/lib/ui-language';

type LoginNotice = { kind: 'error' | 'info'; text: string } | null;

type AnimatedLoginProps = {
  nextUrl: string;
  notice?: LoginNotice;
  brand?: string;
  statusText?: string;
  title?: string;
  subtitle?: string;
};

const STAR_COUNT = 22;

function ClassicBackdrop() {
  const stars = useMemo(
    () =>
      Array.from({ length: STAR_COUNT }, (_, i) => ({
        id: i,
        left: `${(i * 37 + 11) % 97}%`,
        top: `${(i * 53 + 7) % 92}%`,
        delay: `${((i * 0.37) % 4).toFixed(2)}s`,
        duration: `${(3.5 + ((i * 0.29) % 3)).toFixed(2)}s`,
        size: `${1 + (i % 3)}px`,
      })),
    [],
  );

  return (
    <div className="dbot-bg" aria-hidden="true">
      <div className="dbot-aurora dbot-aurora--a" />
      <div className="dbot-aurora dbot-aurora--b" />
      <div className="dbot-aurora dbot-aurora--c" />
      <div className="dbot-wave dbot-wave--1" />
      <div className="dbot-wave dbot-wave--2" />
      <div className="dbot-wave dbot-wave--3" />
      <div className="dbot-horizon" />
      {stars.map((star) => (
        <span
          className="dbot-star"
          key={star.id}
          style={{
            left: star.left,
            top: star.top,
            width: star.size,
            height: star.size,
            animationDelay: star.delay,
            animationDuration: star.duration,
          }}
        />
      ))}
    </div>
  );
}

function Network(){
 const ref=useRef<SVGSVGElement>(null);
 useEffect(()=>{
  const sync=()=>ref.current?.classList.toggle('paused',document.hidden);
  sync();document.addEventListener('visibilitychange',sync);
  return ()=>document.removeEventListener('visibilitychange',sync);
 },[]);
 return <svg ref={ref} className="network" viewBox="-200 -200 400 400" fill="none" stroke="currentColor" aria-hidden="true">
  <circle r="73" opacity=".36" className="pulse"/>
  {[91,134,179].map((r,i)=><g key={r} className="orbit" style={{animationDuration:(32+i*11)+'s',animationDirection:i===1?'reverse':'normal'}}>
   <circle r={r} opacity=".22"/>
   <circle r={r} strokeDasharray="49 900" strokeWidth="2" strokeLinecap="round" transform={'rotate('+i*112+')'}/>
   {[0,117,217,268].map((angle,j)=><g key={angle} transform={'rotate('+(angle+i*112)+') translate('+r+' 0)'}>
    <circle r={j?3:5} fill="currentColor"/><circle r="10" opacity=".3"/>
    {i>0&&<path d="M0 0 L-54 43 L-39 0 Z" opacity=".18"/>}
   </g>)}
  </g>)}
  <defs><clipPath id="brand-disc"><circle r="54"/></clipPath></defs>
  <image clipPath="url(#brand-disc)" x="-56" y="-56" width="112" height="112" href="data:image/webp;base64,UklGRrIJAABXRUJQVlA4IKYJAACwKACdASp4AHgAPnk0lkgkoqIhKhDciJAPCWYAy5y5zYSmr03NeuPMcfR/0Hqj23HmF87D0e/3X1AP8P/YOta9ADy4P2++Fj+0/9X0y7x5/WZEFyHFrPv3AWFHg/pONADxKs/T017Cf699Yv9xvSObcgu1yuBb/VkV/FG57lZeKrapfN450RkZpgdOISL1hQHL6+ez0aHzGbFmoHtunGKDOx39T2u32jsskk6Dr/HivEz1cybxLRapEqXWAc05arncbYb5C1bH6csmRvVQPz9n5mhbJMKtrjWn3JRqxr6nyHNJLpEl8GQwN4pcMmNo4euYYYdB6/6AMqSn7ouTVCKV2SYQTe9QYQHTW8/9/L2d70MmEu2dH8EiaUmRmgwD/dBi1DeOTBX6u0hbjAXoxR99ztIFHBcm51U/z0lH+lEyjKqexS6GeU5LTzmbCAAAAP79tOnvUNrvG908ErifYplHXxd7ukxo4BoM4Myjx2GeODGxRXiX+f18aE9NB9pO6LVYLalMqp6shig9uv0aXMHDs5vlriLiR8fCX/jlvABQPmdwUNhg61YH395ysYmP4b4SX1MeBOnXg5Bb1I/tiMUSYA+QxO4W+E/GgFdHIZw3Hfh1cA0Xazen4f+JnVXizcPBHbknK0bFrYxwKDybneEt7QmSsdKUpTDAQtwHNy8u/2lAa7MpcxeJgHE6aw7j7CZywtybjivLfmh2tnrw2Ri/Oi5gehpk1iwDr1v5Xca1iZavJR5xHlbql8OTdglyv6seHs1icFjswgHWiTepTwqv545q0pPCWvXMhtcxHw1AauJ37ACoC9vDVkVl1TmGWGirth03TGp+zOmf0t9UbvFPPDYv2A2LySTB/FK/W8ZHau+WmuO7aeQyUOf0ILVOOxulYqG6qXFcpnErBdAeeh0sU5XwCsvIr/bWdTaryJubr2aHab65fhPXSl+ggcMBvur9/E0N+wN7zjNpSELbYNq7E4zYYFFzMFD0xu71VlrnvSMWWnQ0uGzCjWUAXLBKg28qi/QhQpVZVpRIB5OmgR97LQLXYpaiHcJwdy1wqoytwq+YzYwpEkwBLYsmANsA9CFLD1ZTjMCO8Hrhx9xqYZIeZK6HPFmUucjpG+b1rcQQETDdO0mGquD5VN9HslSolMhB+upcBfMvAHR7jZgTXFrY9q6ulRzDLrVkWUybnaMPrvc5CmiiQ0cirC9bXn99nSD21E+2b4kmv4qVs9YgzsEwcOl1BlSlZsmwF1hztmVlmIvX35oGtNelIBsE5mj4NWZzg2ASFUGNMfBadyDrV6y/R7zpD8kGQrbBJEk7BA1EdICs2KKqiCCAyPkVTchUTRMU706iHElvkDkCIZo9x29RmmaO8F8YRylwsAAJ1U/36DP6J/E484jVPetwQBoZln74QYbjSrvHRRqQXbR3NSM0lPka9tIH6keqN37ZLPvETt5iYdfpRpgkuaf1sbHLe/CdG5j7pjrSLZT0XnXw0CTnSC4KgDX/s28gHsvALFQIsU3f4lhFc4l5Yi1Bc9vhKY96rxCiGH2hWXTUPtL+lf9CU5KVobEPxSQ2t0IfjeYd9wSJkrW8U3Iuc4DxeQWln4VeBE1+iAunHqa+s597dQiyUDhDuLlVpwSH2+Dc+GHe4LXmhZ7wRDY+5ksqVUnRdNMqBWdj3aHoRZfb5T6WtUDXMIgnkyeEcpi6zvVVqvcdW6TAp0cHIKGCt84/CyFsooGIdYa/kFRAQWT72BGXeJM3CdKAgJ4IEGJLBE21M91hx7oL8E3S8yJDiQLOlpjqpz9rregQsn7AamvjESl2KQY/PQ9VEed2PRkHeDJS9nWUNdwJKRuuBwqhsdNSiUFVH4KgHwpyzWf7+cCN1MR0PXb/BktQn/Weu583VM+8Kn8sSOnP57G/B2p2hMV+fWflb8usC9eG/7GHtktLQDi6a5FbgoWxQh3ho/K378H1vym/9EdveWMe8XlE671kXH6n7n2t6ulXK4yHZvKlA2Xxuj56rxlr+cx6vCvzu5WS7qvkf2PocpJCV+uTVXlJz+lac9a2Xh42lZjyvvmBIJYX78XZCJxSQ36Myp6jamG5S2aeV5xT3X7Nyjhv6w1u99Rm5UOiqtdnK5c0EGlvMePiiLbUDJ/AgBKafxZHiy94tinxUo9mMm9hJNqKKXzi/cxW5ka+sQ/XD0lnx3AqWOs2TMZjyfyPq1+A63NUk+vCfz8GQRuofj7w5gzAwXCP5JmtriMsd3pjALO7MgQ0A0tEu3uY2dlKpVH0Eo+zrIPAS/u2IJs91RGNSoH1A+fjxI69Sm2iQ4Qz/KuQg3jWGpW9Q4YtrOL6DTBhgEtyYxyoAlzCl6rOlYN2x+YH6m8TFMihD1nxr5apTDKrKp37Fry7LX9RkMKcyJngX6NtLgHQtAsT41VmyOvQVsRrOX3hjg0kknXfXPmEMNBEbgl6z1nQdV4H3oMrsjFpwH4k/xPRq21bmyxzLwx7Qqdl/paUZY7JL/1cLqz5K6ItZspq3QFa+zlp2sfwRcvCh0wWeLvfTe/xfQW1r0Q8ZY1qoWLsY9m7rVNKwWJR7tgYymGK7U/nV510ccfuY/6cP3VSUwuPkZSQ550OSUdWwWS1TiXw9Jey/feqNQR8i2UX3/K/nYQXzGOMGN0GJ/nv12qdrwiNJKoHmngI5lDJWU/I7ySwztQ+Ph8ulrkC5fu8YBfNhfwuQPluz51YjVnYo7tz5KpQ8AEZr8znCNgSpliR+D5YQM/rf74GTHgX6nS8ebLY0fcNxr3e8eEqDOxNmG2YHhAo8LgbzIkvaW/xGqpbh54/AKpVmRwVqRkD7rNsr7DIAWu/IATRdygYsnKq8A7d6/d2wSzHNXHtW7CHe+BeUCnbMnJt06B6EQ56/PdBYZ7fDird6FPWe6AwbujnTawkuwKoAdbVkEug0gkCvgimSPF+rjG1kNa8kOtm/AlS1Ku9Ns6hseNwvwGZZVE70eYXlwQB1D/U0Yf9WUv2avsjLtFlez0/wrNrzysjiLbBhnUNtxkOybHRZkZ4J7qnjHz9xj423Rwiixsi8elLzMIYJXyqdk0QdwbG5K3SFXthpBN38tOfC7S5JZZWInxYC47xGBgRCQkfdySHL8njXQZVpNtBIGleW06EknqnDQ3yY0Kc8o9MvPWw+mxmKMa3dnerG0ajE3SdkXnmL5MZcQQ+K7X/11lvKD7WApiSBxOdWCQcw4FV96CJIDvyA3n5RoMqt9Ai1p2AAAEwARXUUi04BhiW1XbPO7AUQTtC8iA1ARXEfqgADOmTxSYAAAAA"/>
 </svg>
}

export default function AnimatedLogin({
  nextUrl,
  notice = null,
  brand = 'D Bot Panel',
  statusText = 'Always by your side',
  title = 'Sign in to Admin Panel',
  subtitle = 'Professional bot management in a simple and secure workspace',
}: AnimatedLoginProps) {
  const theme = usePanelTheme();
  const classic=theme.id==='classic';
  const modern=theme.id==='modern';
  const pageRef = useRef<HTMLElement | null>(null);
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);

  const handlePointerMove = (event: PointerEvent<HTMLElement>) => {
    const node = pageRef.current;
    if (!node || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const x = event.clientX / window.innerWidth - 0.5;
    const y = event.clientY / window.innerHeight - 0.5;
    node.style.setProperty('--mx', `${x * 18}px`);
    node.style.setProperty('--my', `${y * 12}px`);
  };

  const handlePointerLeave = () => {
    const node = pageRef.current;
    if (!node) return;
    node.style.setProperty('--mx', '0px');
    node.style.setProperty('--my', '0px');
  };

  const submit = (event: FormEvent<HTMLFormElement>) => {
    if (loading) {
      event.preventDefault();
      return;
    }
    setLoading(true);
  };

  return (
    <main
      ref={pageRef}
      data-theme-pending={theme.pending || undefined}
      className={theme.modern?'dbot-login-page db-login':'dbot-login-page'}
      onPointerMove={classic?handlePointerMove:undefined}
      onPointerLeave={classic?handlePointerLeave:undefined}
    >


      {classic && <ClassicBackdrop/>}
      <header className="dbot-topbar">
        <div className="dbot-brand" aria-label="D Bot Panel">
          {theme.modern ? <BrandImage/> : <span className="dbot-brand-mark">D</span>}
          <span>{brand}</span>
        </div>
        <div className="dbot-topbar-actions">
          <LanguageSwitch compact className="dbot-login-language" />
          <div className="dbot-status">
            <span className="dbot-status-dot" />
            <span>{statusText}</span>
          </div>
        </div>
      </header>

      <aside className="dbot-side-copy" aria-hidden="true">
        {modern ? <BrandImage/> : !classic && <Network/>}
        <strong>Smart management</strong>
        <span>More peace of mind</span>
        <i />
      </aside>

      <section className="dbot-login-card" aria-labelledby="dbot-login-title">
        <div className="dbot-card-shine" aria-hidden="true" />
        <div className="dbot-bot-icon" aria-hidden="true">
          {theme.modern?<BrandImage/>:<Bot size={49} strokeWidth={1.75} />}
        </div>

        <h1 id="dbot-login-title">{title}</h1>
        <p className="dbot-subtitle">{subtitle}</p>

        {notice && (
          <div className={`dbot-message ${notice.kind === 'info' ? 'info' : ''}`} role={notice.kind === 'error' ? 'alert' : 'status'}>
            {notice.text}
          </div>
        )}

        <form method="post" className="dbot-form" onSubmit={submit} autoComplete="on">
          <input type="hidden" name="next_url" value={nextUrl} />

          <label className="dbot-field">
            <UserRound className="dbot-field-icon" size={24} strokeWidth={1.7} aria-hidden="true" />
            <input
              type="text"
              name="username"
              autoComplete="username"
              placeholder="Username"
              aria-label="Username"
              maxLength={64}
              required
              autoFocus
              readOnly={loading}
            />
          </label>

          <label className="dbot-field">
            <LockKeyhole className="dbot-field-icon" size={23} strokeWidth={1.7} aria-hidden="true" />
            <input
              type={showPassword ? 'text' : 'password'}
              name="password"
              autoComplete="current-password"
              placeholder="Password"
              aria-label="Password"
              maxLength={256}
              required
              readOnly={loading}
            />
            <button
              type="button"
              className="dbot-eye"
              onClick={() => setShowPassword((value) => !value)}
              aria-label={showPassword ? 'Hide password' : 'Show password'}
              disabled={loading}
            >
              {showPassword ? <Eye size={22} /> : <EyeOff size={22} />}
            </button>
          </label>

          <button className="dbot-submit" type="submit" disabled={loading}>
            <span>{loading ? 'Signing in...' : 'Sign in'}</span>
            <ArrowLeft size={26} strokeWidth={1.55} />
          </button>
        </form>

      </section>

      <footer className="dbot-footer">
        <span>Powered by Darvish Style</span>
        <span>Built to exceed expectations.</span>
      </footer>
    </main>
  );
}
