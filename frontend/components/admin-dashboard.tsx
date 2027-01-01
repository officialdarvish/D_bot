'use client';
import {TrialRoutes,serializeRoutes,type TrialType} from './trial-routes';
import {DiscountHistory} from '@/components/discount-history';
import {RevenueExport} from '@/components/revenue-export';
import {PaymentMethods} from '@/components/payment-methods';
import {ModuleSettings} from '@/components/module-settings';
import {Palette, ChevronDown as GroupArrow, ShoppingBag} from 'lucide-react';
import {LicenceSection} from '@/components/licence-section';
import { SessionTimeoutSettings, type WebSessionTimeout } from '@/components/session-timeout-settings';
import {SystemUpdate} from '@/components/system-update';
import { ResellerActivityCard } from '@/components/reseller-activity-card';
import { ResellerDeletionReview, type ResellerDeletionReviewItem } from '@/components/reseller-deletion-review';
import { ResourceIcon } from '@/components/resource-icon';
import { TutorialSettings } from '@/components/tutorial-settings';
import { DiskCleanup } from '@/components/disk-cleanup';
import { ResellerOnboardingSettings } from '@/components/reseller-onboarding-settings';
import { ErrorLogSettings } from '@/components/error-log-settings';
import { BackupProtectionSettings } from '@/components/backup-protection-settings';
import { InstallationCount } from '@/components/installation-count';
import { BotHomeSettings } from '@/components/bot-home-settings';

import {Appearance, BrandImage, Crystal, ModernPanel, SectionTabs, ThemePage, usePanelTheme, type Artwork} from './panel-theme';
import {ChevronsLeft, ChevronsRight, LineChart} from 'lucide-react';
import { createContext, useContext, useEffect, useMemo, useRef, useState } from 'react';
import {Status} from './status';
import {confirmAction,AdminDialog,ConfirmationHost,InfoButton } from '@/components/admin-dialog';
import {useUiLanguage} from '@/lib/ui-language';
import { motion } from 'framer-motion';
import {
  Activity,
  Archive,
  ArrowRight,
  Bot,
  CheckCircle2,
  ChevronDown,
  CreditCard,
  Download,
  FileText,
  Gauge,
  Gift,
  Globe2,
  Github,
  Home,
  KeyRound,
  Layers3,
  LayoutDashboard,
  ListChecks,
  Languages,
  LogOut,
  Menu,
  Network,
  Package,
  Plus,
  RefreshCw,
  Router,
  Save,
  Search,
  Send,
  Server,
  Settings,
  ShieldCheck,
  ShoppingCart,
  Tag,
  Trash2,
  Upload,
  UserCog,
  Users,
  Wallet,
  Waypoints,
  Wifi,
  Zap,
  X,
  XCircle
} from 'lucide-react';
import dynamic from 'next/dynamic';
const RevenueChart = dynamic(() => import('@/components/revenue-chart'), {ssr:false, loading:()=><div className="chart-loading" aria-busy="true" />});
import { errorMessage } from '@/lib/error-message';
import { fetchJson, getAction, submitForm } from '@/lib/api';
import { publicWebPath } from '@/lib/web-path';
import { ResellerBillingHistory } from '@/components/reseller-billing';
import { AccessRuleCards } from '@/components/miniapp-settings';
import { WebsiteDomain } from '@/components/website-domain';
import { LanguageSwitch } from '@/lib/ui-language';
import { useSettingsLanguage } from '@/lib/settings-language';

import { gbFromBytes, money, pct, shortDate, toman } from '@/lib/format';

const IncidentCenter = dynamic(() => import('@/components/incident-center').then(module => module.IncidentCenter), { loading: SkeletonGrid });
const CustomSection = dynamic(() => import('@/components/custom-section').then(module => module.CustomSection), { loading: SkeletonGrid });
const MiniAppCustomization = dynamic(() => import('@/components/miniapp-customization').then(module => module.MiniAppCustomization), { loading: SkeletonGrid });
const UserHistory = dynamic(() => import('@/components/user-history').then(module => module.UserHistory));
const ResellerFinanceManager = dynamic(() => import('@/components/reseller-finance-manager').then(module => module.ResellerFinanceManager), { loading: SkeletonGrid });

function adminCsrfHeaders(): HeadersInit {
  const raw = typeof document === 'undefined' ? '' : (document.cookie.split('; ').find((x) => x.startsWith('dbot_csrf_token=')) || '');
  const csrf = raw ? decodeURIComponent(raw.split('=').slice(1).join('=')) : '';
  return { Accept: 'application/json', 'X-Requested-With': 'fetch', ...(csrf ? { 'X-CSRF-Token': csrf } : {}) };
}

type SectionKey =
  | 'dashboard'
  | 'service-types'
  | 'test-account'
  | 'openvpn-profiles'
  | 'pasarguard-panel-sales'
  | 'plans'
  | 'payments'
  | 'discounts'
  | 'users'
  | 'resellers'
  | 'servers'
  | 'categories'
  | 'connection'
  | 'backup'
  | 'incidents'
  | 'custom'
  | 'miniapp'
  | 'theme'
  | 'licence'
  | 'settings';

type DashboardApi = {
  ok: boolean;
  stats: Record<string, number>;
  resources: ResourceMetric[];
  chart_ranges: { range: number; data: { date: string; label: string; sales: number }[] }[];
  latest_orders: OrderItem[];
  revenue_cycle?: { start: string; end: string; next_reset_at: string; days: number };
};

type ResourceMetric = { title: string; value: string; detail: string; percent: number; icon: string; cls: string };
type UserItem = { id: number; telegram_id: number; username?: string; full_name?: string; wallet_total: number; purchases: number; referral_code?: string; joined_at?: string; is_blocked?: boolean; is_reseller?: boolean };
type SanaeiPendingDeletes = {state:'complete'|'partial'|'unavailable';checked_at:string;node_count:number|null;checked_nodes:number;pending_count:number|null;quarantined_count:number|null;nodes:{node_id:number;state:'complete'|'unavailable';pending_count:number|null;quarantined_count:number|null}[]};
type ServerItem = { sanaei_pending_deletes?: SanaeiPendingDeletes | null; rebecca_default_service_id?: number; nx_subscription_formats?: string[]; reseller_billing_modes?: string[]; reseller_payg_rate_irt?: number; id: number; name: string; display_name?: string; server_type: string; server_type_label?: string; panel_url: string; panel_base_url?: string; panel_path?: string; subscription_url?: string; username: string; auth_username?: string; scope?: string; inbound_ids?: unknown[]; inbounds?: { id: number; remark?: string; protocol?: string; enable?: boolean }[]; client_groups?: { name: string; client_count?: number | null }[]; last_inbound_sync_at?: string; is_active: boolean; user_count?: number; router_name?: string; router_host?: string; router_port?: string | number; router_online?: boolean; router_identity?: string; router_version?: string; router_uptime?: string; router_secrets?: number; router_active?: number; router_error?: string; last_router_sync_at?: string; default_protocol?: string; openvpn_profile_id?: number; l2tp_server?: string; l2tp_ipsec_secret?: string; badge_color?: string; badge_emoji?: string; badge_label?: string; pasarguard_role_name?: string; pasarguard_restricted?: boolean; pasarguard_group_source?: string; pasarguard_group_ids?: number[]; pasarguard_require_template?: boolean; pasarguard_capabilities?: Record<string, any>; pasarguard_limits?: Record<string, any>; pasarguard_warnings?: string[] };
type CategoryItem = { service_type_key?: string; service_type_name?: string; id: number; name: string; server_id?: number | null; server_ids?: number[]; server_names?: string[]; is_active?: boolean; bot_visibility?: { status: string; detail: string; providers: string[]; provider_labels: string[]; active_public_server_ids: number[]; inactive_public_server_ids: number[] } };
type PlanItem = { custom_tariff?:Record<string,number|boolean>; id: number; title: string; volume_gb: number; duration_days: number; price_irt: number; pricing_currency?: 'IRT' | 'USD'; price_usd?: string; category_id?: number; server_id?: number; inbound_ids?: unknown[]; inbound_mode?: 'automatic' | 'manual'; group_name?: string; hwid_limit?: number; happ_encrypted_sub?: boolean; is_active: boolean; is_unlimited?: boolean };
type ServerGroupsApi = { ok: boolean; items: { server_id: number; groups: { name: string; client_count?: number | null }[]; error?: string }[] };
type ResellerPackage = { inbound_mode?:'automatic'|'manual';inbound_ids?:number[];id: number; title: string; server_id?: number; volume_gb: number; price_irt: number; pricing_currency?: 'IRT' | 'USD'; price_usd?: string; reseller_validity_days: number; is_active: boolean };
type PaymentItem = { id: number; server_type: string; server_id?: number; card_number: string; owner_name: string; reviewer_telegram_id?: number | null; is_active: boolean };
type DiscountItem = { id: number; code: string; discount_type: string; value: number; max_uses: number; per_user_limit: number; used_count: number; expires_at?: string | null; status: 'active' | 'inactive' | 'expired' | 'archived'; archived_at?: string | null; is_active: boolean; allowed_server_ids?: number[]; allowed_server_names?: string[]; allowed_category_ids?: number[]; allowed_category_names?: string[]; allowed_plan_ids?: number[]; allowed_plan_names?: string[] };
type ResellerItem = { entry_kind?:string; entry_id?:number; request_status?:string; panel_username?:string; billing_mode?: 'volume' | 'payg'; wallet_balance_irt?: number; billing_last_run_at?: string; id: number; user: UserItem; server_id?: number | null; allowed_server_ids?: number[]; inbound_policies?: Record<string, { mode: 'manual' | 'automatic'; inbound_ids: number[]; group_name?:string }>; inbound_mode?: 'automatic' | 'manual'; inbound_ids?: number[]; group_name?: string; total_bytes: number; used_bytes: number; reserved_bytes: number; remaining_bytes?: number; expires_at?: string; is_active: boolean; created_at?: string };
type ResellerServiceItem = { id: number; username: string; panel_username?: string; server_id?: number | null; server_name?: string; server_type?: string; plan_title?: string; total_bytes: number; used_bytes: number; remaining_bytes: number; used_percent: number; expires_at?: string; created_at?: string; is_active: boolean; disabled_reason?: string };
type ResellerActivityItem = { id: number; action: string; action_label?: string; service_id?: number | null; username: string; server_id?: number | null; server_name?: string; volume_bytes: number; previous_volume_bytes?: number; duration_days?: number; expires_at?: string; created_at?: string; released_bytes?: number; old_used_bytes?: number; old_unused_bytes?: number; added_bytes?: number; deducted_bytes?: number; requested_volume_bytes?: number; quota_before_bytes?: number; quota_after_bytes?: number; quota_remaining_after_bytes?: number; quota_delta_bytes?: number; quota_snapshot_version?: number; service_total_before_bytes?: number; service_total_after_bytes?: number; status?: string; error_type?: string; error_message?: string; failure_stage?: string; operation_id?: string; request_id?: number | null; package_title?: string; legacy_quota_snapshot_unavailable?: boolean; source?: string; refund_state?: 'pending'|'review'|'settled'|null };
type ResellerServicesApi = { ok: boolean; reseller: ResellerItem; items: ResellerServiceItem[]; activities?: ResellerActivityItem[]; deletion_review_tasks?:ResellerDeletionReviewItem[]; total: number; activity_total?: number };
type OrderItem = { id: number; user?: UserItem | null; plan?: PlanItem | null; amount_irt: number; status: string; payment_method?: string; rejection_reason?: string | null; rejected_by?: number | null; rejected_at?: string | null; receipt_file_id?: string | null; created_at?: string };
type SettingItem = { key: string; value: string; is_active?: boolean };
type ServiceTypeItem = { badge_color?: string; badge_emoji?: string; key: string; value: string; is_active: boolean; server_type?: 'xui' | 'pasarguard' | 'nx' | 'rebecca' | 'mikrotik' | 'v2ray'; server_type_mode?: 'auto' | 'manual' };
type BackupSettings = { ok: boolean; settings: Record<string, string>; status: { configured: boolean; last_test_status?: string; last_test_message?: string; last_backup_status?: string; last_backup_message?: string; last_backup_at?: string; admin_ok?: boolean; last_sales_report_status?: string; last_sales_report_message?: string; last_sales_report_at?: string; last_sales_report_period_start?: string; last_sales_report_period_end?: string } };
type BackupFormState = { destination: string; sender_mode: string; secondary_bot_token: string; chat_id: string; interval_minutes: string; include_database: string; include_files: string };
type BackupTestState = { status: 'idle' | 'ok' | 'bad'; message: string; adminOk?: boolean };
type ConnectionMode = 'direct' | 'proxy' | 'v2ray' | 'mikrotik';
type ConnectionApi = {
  ok: boolean;
  mode: ConnectionMode;
  revision?: string;
  proxy: { scheme: string; host: string; port: string; username: string; password_configured: boolean };
  v2ray: { uri_configured: boolean; uri_preview: string; protocol: string; xray_available: boolean };
  mikrotik: { host: string; port: string; username: string; password_configured: boolean };
  last_test: { status: string; message: string; at: string; latency_ms: string };
};
type TestAccountTarget = { server_id: number; inbound_ids: number[] };
type TestAccountApi = { ok: boolean; catalogue:TrialType[]; configured:boolean; settings: Record<string, string>; targets?: TestAccountTarget[]; usage_count: number; usage_items?: { id: number; telegram_id: number; created_at?: string; service_id?: number | null; user?: UserItem | null }[]; servers: ServerItem[] };
type OpenVPNProfileItem = { id: number; name: string; server_id?: number | null; file_name: string; content: string; is_active: boolean; created_at?: string };
type OpenVPNProfilesApi = { ok: boolean; items: OpenVPNProfileItem[]; servers: ServerItem[] };


type ApiList<T> = { ok: boolean; items: T[]; total?: number; page?: number; page_size?: number };

function circleEmojiForColor(color?: string): string {
  const raw = String(color || '').trim().toLowerCase();
  const presets: Record<string, string> = {
    '#ef4444': '🔴', '#dc2626': '🔴', '#ff0000': '🔴',
    '#f97316': '🟠', '#ea580c': '🟠', '#ff7a00': '🟠',
    '#eab308': '🟡', '#facc15': '🟡', '#ffff00': '🟡',
    '#22c55e': '🟢', '#16a34a': '🟢', '#00ff00': '🟢',
    '#2563eb': '🔵', '#3b82f6': '🔵', '#0000ff': '🔵',
    '#7c3aed': '🟣', '#9333ea': '🟣', '#8000ff': '🟣',
    '#111827': '⚫', '#000000': '⚫',
    '#ffffff': '⚪', '#f8fafc': '⚪',
    '#92400e': '🟤', '#a16207': '🟤', '#8b4513': '🟤'
  };
  if (presets[raw]) return presets[raw];
  const match = raw.match(/^#([0-9a-f]{6})$/i);
  if (!match) return '🔵';
  const hex = match[1];
  const r = parseInt(hex.slice(0, 2), 16);
  const g = parseInt(hex.slice(2, 4), 16);
  const b = parseInt(hex.slice(4, 6), 16);
  if (Math.max(r, g, b) < 50) return '⚫';
  if (Math.min(r, g, b) > 220) return '⚪';
  if (r > 120 && g > 65 && b < 80) return r < 190 && g < 130 ? '🟤' : '🟠';
  if (r >= 190 && g >= 150 && b < 110) return '🟡';
  if (g >= r && g >= b) return '🟢';
  if (b >= r && b >= g) return r < 130 ? '🔵' : '🟣';
  if (r >= g && r >= b) return '🔴';
  return '🔵';
}

type PlansApi = { ok: boolean; plans: PlanItem[]; reseller_packages: ResellerPackage[] };

type ModalForm = {
  title: string;
  action: string;
  fields: FieldConfig[];
  defaults?: Record<string, any>;
};

type FieldConfig = {
  name: string;
  label: string;
  type?: 'text' | 'number' | 'password' | 'select' | 'multiselect' | 'checkbox-group' | 'reseller-inbounds' | 'textarea' | 'time' | 'date' | 'datetime-local' | 'user-search' | 'file' | 'color';
  required?: boolean;
  full?: boolean;
  options?: { value: string | number; label: string }[];
  optionsBy?: { name: string; map: Record<string, { value: string | number; label: string }[]> };
  groupOptionsBy?: Record<string,{value:string|number;label:string}[]>;
  serverLabels?: Record<string,string>;
  placeholder?: string;
  step?: string | number;
  min?: string | number;
  showWhen?: { name: string; value?: string; values?: string[] };
  showWhenAll?: { name: string; value?: string; values?: string[] }[];
  hidden?: boolean;
};

const sectionArt: Record<SectionKey,Artwork> = {
  dashboard:'graph', 'service-types':'gift', categories:'layers', plans:'package',
  payments:'payment', discounts:'discount', 'test-account':'trial', 'openvpn-profiles':'shield',
  'pasarguard-panel-sales':'display', users:'users', resellers:'crown', servers:'servers',
  connection:'router', incidents:'cpu', backup:'cloud', custom:'bot', miniapp:'phone',
  theme:'settings', licence:'key', settings:'settings',
};
const SectionArtwork = createContext<Artwork>('settings');
function PanelIcon({name,children}:{name:Artwork;children?:React.ReactNode}) {
  return useContext(ModernPanel) ? <Crystal name={name}/> : <>{children}</>;
}

const navGroups: { label: string; items: { key: SectionKey; title: string; href: string; icon: any }[] }[] = [
  { label: 'Main', items: [{ key: 'dashboard', title: 'Dashboard', href: '/admin', icon: LayoutDashboard }] },
  {
    label: 'Sales',
    items: [
      // Match the Telegram purchase journey: service type → category → plan → payment.
      { key: 'service-types', title: 'Service Types', href: '/admin/service-types', icon: Gift },
      { key: 'categories', title: 'Categories', href: '/admin/categories', icon: Layers3 },
      { key: 'plans', title: 'Plans', href: '/admin/plans', icon: Package },
      { key: 'payments', title: 'Payments', href: '/admin/payments', icon: CreditCard },
      { key: 'discounts', title: 'Discount Codes', href: '/admin/discounts', icon: Tag },
      { key: 'test-account', title: 'Test Account', href: '/admin/test-account', icon: ShieldCheck },
      { key: 'openvpn-profiles', title: 'OpenVPN profiles', href: '/admin/openvpn-profiles', icon: FileText },
      { key: 'pasarguard-panel-sales', title: 'Reseller panel sales', href: '/admin/pasarguard-panel-sales', icon: Wallet }
    ]
  },
  { label: 'Users', items: [{ key: 'users', title: 'Users', href: '/admin/users', icon: Users }, { key: 'resellers', title: 'Resellers', href: '/admin/resellers', icon: UserCog }] },
  { label: 'System', items: [{ key: 'servers', title: 'Servers', href: '/admin/servers', icon: Server }, { key: 'connection', title: 'Connection', href: '/admin/connection', icon: Wifi }, { key: 'incidents', title: 'Incident Center', href: '/admin/incidents', icon: Activity }, { key: 'backup', title: 'Backup & Restore', href: '/admin/backup', icon: Archive }, { key: 'licence', title: 'Licence', href: '/admin/licence', icon: KeyRound }] },
  { label:'Settings', items:[{ key: 'settings', title: 'Settings', href: '/admin/settings', icon: Settings }, { key: 'custom', title: 'Custom', href: '/admin/custom', icon: Bot }, {key:'theme',title:'Theme',href:'/admin/theme',icon:Palette}] }
];

function internalAdminPath(pathname: string): string {
  const index = pathname.indexOf('/admin');
  return index >= 0 ? pathname.slice(index) : pathname;
}

const sectionTitles: Record<SectionKey, { title: string; subtitle: string }> = {
  dashboard: { title: 'Dashboard', subtitle: '' },
  'service-types': { title: 'Service Types', subtitle: 'Create and manage the service categories visible inside the bot.' },
  'test-account': { title: 'Test Account', subtitle: 'Configure the trial account users can receive from the Telegram bot.' },
  'openvpn-profiles': { title: 'OpenVPN profiles', subtitle: 'Upload, edit, view and bind .ovpn server profiles for MikroTik / Custom plans.' },
  'pasarguard-panel-sales': { title: 'Reseller panel sales', subtitle: 'Initial sale price, PAYG wallet tariffs, user limits, server, and reseller panel orders.' },
  plans: { title: 'Plans', subtitle: 'Public plans and reseller packages with real server bindings.' },
  payments: { title: 'Payments', subtitle: 'Card-to-card and account destinations for public and reseller payments.' },
  discounts: { title: 'Discount Codes', subtitle: 'Percentage and fixed Toman discount codes with per-user limits.' },
  users: { title: 'Users', subtitle: 'Search all Telegram users, wallets, reseller access, referrals and purchases.' },
  resellers: { title: 'Resellers', subtitle: 'Manage reseller capacity, used traffic, and expiry dates.' },
  servers: { title: 'Servers', subtitle: '' },
  categories: { title: 'Categories', subtitle: 'Group servers and plans for a clean purchase flow.' },
  connection: { title: 'Connection', subtitle: 'Route Telegram traffic through direct, proxy, MikroTik SOCKS, or V2/Xray connections.' },
  incidents: { title: 'Incident Center', subtitle: 'Review errors, download reports and track delivery.' },
  backup: { title: 'Backup & Restore', subtitle: 'Configure website and bot backups, test Telegram delivery, and restore local backup files safely.' },
  custom: { title: 'Custom', subtitle: 'Customize Telegram bot messages and Mini App texts, buttons and settings.' },
  miniapp: { title: 'MINI APP', subtitle: '' },
  theme: {title:'Theme',subtitle:''},
  licence: { title: 'Licence', subtitle: '' },
  settings: { title: 'Settings', subtitle: 'Website access, installation tools and reset controls.' }
};

function planPriceDisplay(plan: PlanItem) {
  if (String(plan.pricing_currency || 'IRT').toUpperCase() === 'USD') {
    const raw = Number(plan.price_usd || 0);
    return `$${Number.isFinite(raw) ? raw.toLocaleString('en-US', { maximumFractionDigits: 4 }) : '0'}`;
  }
  return toman(plan.price_irt);
}

function firstLetter(value?: string | number | null) {
  return String(value || 'A').trim().charAt(0).toUpperCase() || 'A';
}


function orderUserName(order: OrderItem) {
  return order.user?.full_name || order.user?.username || order.user?.telegram_id || 'User';
}

function orderPlanTitle(order: OrderItem) {
  const pm = String(order.payment_method || '').toLowerCase();
  if (order.plan?.title) return order.plan.title;
  if (pm.includes('wallet') || pm.includes('charge') || pm.includes('topup')) return 'Wallet';
  if (pm.includes('reseller')) return 'Reseller Order';
  return 'Custom Order';
}

function paymentLabel(value?: string | null) {
  const pm = String(value || '').toLowerCase();
  if (!pm || pm === '-') return '-';
  if (pm.includes('wallet') || pm.includes('balance')) return 'Wallet';
  if (pm.includes('card') || pm.includes('cart') || pm.includes('receipt') || pm.includes('manual') || pm.includes('bank')) return 'Card to Card';
  if (pm.includes('crypto') || pm.includes('nowpayments') || pm.includes('trx')) return 'Crypto';
  if (pm.includes('reseller')) return 'Reseller Payment';
  return value || '-';
}

function tomanChart(value: number) {
  return Math.round(Number(value || 0) / 1000).toLocaleString('en-US');
}

function useToast() {
  const [toast, setToast] = useState<{ text: string; good: boolean } | null>(null);
  const show = (value: unknown, good = true) => {
    const text = errorMessage(value);
    setToast({ text, good });
    window.setTimeout(() => setToast(null), 2800);
  };
  return { toast, show };
}

export function AdminDashboard({ initialSection }: { initialSection: SectionKey }) {
  useEffect(()=>{
    if (!window.location.pathname.includes('/setup/options/')) return;
    document.documentElement.classList.add('setup-embedded');
    const changed=(event:Event)=>{const target=event.target as HTMLElement|null;if(target?.closest('.topbar,.filterbar')||target?.matches('input[type=search]'))return;window.parent.postMessage({type:'dbot-setup-dirty'},window.location.origin)};
    document.addEventListener('input',changed,true);document.addEventListener('change',changed,true);
    return ()=>{document.removeEventListener('input',changed,true);document.removeEventListener('change',changed,true);document.documentElement.classList.remove('setup-embedded')};
  },[]);
  const fa = useUiLanguage().language === 'fa';
  const theme = usePanelTheme();
  const {modern} = theme;
  const [rail,setRail] = useState(false);
  const [poll,setPoll] = useState('unknown');
  const chrome = (name:string) => modern ? 'db-'+name : name;
  const [section, setSection] = useState<SectionKey>(initialSection);
  const parent = navGroups.find(group=>group.items.some(item=>item.key===section))?.label;
  const [expanded,expand]=useState(parent);
  useEffect(()=>expand(parent),[section,parent]);
  useEffect(()=>{try{setRail(localStorage.getItem('dbot.rail')==='1')}catch{}},[]);
  function toggleRail(){
    try{localStorage.setItem('dbot.rail',rail?'0':'1')}catch{}
    setRail(!rail);
  }
  const [sidebarHovered, setSidebarHovered] = useState(false);
  const [sidebarFocused,setSidebarFocused]=useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const collapsed = !modern && !mobileOpen && !sidebarHovered && !sidebarFocused;
  const [globalQuery, setGlobalQuery] = useState('');
  const searchInput = useRef<HTMLInputElement>(null);
  const searchable = section === 'users' || section === 'resellers' ||
    (modern && ['servers','categories','plans','service-types','payments','discounts','openvpn-profiles'].includes(section));
  useEffect(() => { setGlobalQuery(''); }, [section]);
  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if (searchable && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && !document.querySelector('[aria-modal="true"]')) {
        event.preventDefault();searchInput.current?.focus();searchInput.current?.select();
      }
    };
    window.addEventListener('keydown', shortcut);
    return () => window.removeEventListener('keydown', shortcut);
  }, [searchable]);
  const [modal, setModal] = useState<ModalForm | null>(null);
  const [profileOpen, setProfileOpen] = useState(false);
  const [profileAvatar, setProfileAvatar] = useState<string>('');
  const [reloadKey, setReloadKey] = useState(0);
  const [authRequired, setAuthRequired] = useState(false);
  const capabilities = useApi<{ features: Record<string, boolean> }>('/admin/api/v2/capabilities', reloadKey, setAuthRequired, true);
  const features = capabilities.data?.features;
  const [navPrefix, setNavPrefix] = useState('');
  useEffect(() => { setNavPrefix(publicWebPath('/admin').slice(0, -'/admin'.length)); }, []);
  const { toast, show } = useToast();

  useEffect(() => setSection(initialSection), [initialSection]);
  useEffect(() => {
    try { setProfileAvatar(localStorage.getItem('dbot_admin_avatar') || ''); } catch { /* Storage unavailable */ }
  }, []);

  useEffect(() => {
    if (!mobileOpen) return;

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMobileOpen(false);
    };
    const onResize = () => {
      if (window.innerWidth > 1024) setMobileOpen(false);
    };

    document.body.classList.add('sidebar-open');
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('resize', onResize);
    return () => {
      document.body.classList.remove('sidebar-open');
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('resize', onResize);
    };
  }, [mobileOpen]);

  useEffect(()=>{if((section==='openvpn-profiles'&&features?.openvpn===false)||(['resellers','pasarguard-panel-sales'].includes(section)&&features?.resellers===false))setSection('dashboard')},[section,features]);
  const title = sectionTitles[section];
  const CurrentIcon = navGroups.flatMap(group=>group.items).find(item=>item.key===section)?.icon ?? LayoutDashboard;
  const heading = useRef<HTMLHeadingElement>(null);
  const moveFocus = useRef(false);

  useEffect(() => {
    if (!moveFocus.current) return;
    moveFocus.current = false;
    window.scrollTo({ top: 0, behavior: 'instant' });
    heading.current?.focus({ preventScroll: true });
  }, [section]);

  function openSection(item: { key: SectionKey; href: string }, event: React.MouseEvent<HTMLAnchorElement>) {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    setSidebarFocused(false);
    setMobileOpen(false);
    const target = publicWebPath(item.href);
    if (window.location.pathname !== target) window.history.pushState({}, '', target);
    if (section !== item.key) {
      moveFocus.current = true;
      setSection(item.key);
    } else {
      heading.current?.focus();
    }
  }

  useEffect(() => {
    const onPop = () => {
      const current = internalAdminPath(window.location.pathname);
      const match = navGroups.flatMap((g) => g.items).find((x) => x.href === current);
      if (match) setSection(match.key);
    };
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);

  async function submitModal(values: Record<string, FormDataEntryValue>) {
    if (!modal) return;
    try {
      const result: any = await submitForm(modal.action, values.badge_color ? { ...values, badge_emoji: circleEmojiForColor(String(values.badge_color)) } : values);
      if (result?.logout) {
        show(result?.message || 'Website login changed. Please login again.', true);
        window.setTimeout(() => { window.location.href = result?.redirect || publicWebPath('/login?updated=1'); }, 650);
        return;
      }
      if (result?.path_changed && result?.redirect) {
        show(result?.message || 'Web path changed successfully.', true);
        window.setTimeout(() => { window.location.href = result.redirect; }, 550);
        return;
      }
      show(result?.message || 'Saved successfully', true);
      setModal(null);
      setReloadKey((x) => x + 1);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg === 'AUTH_REQUIRED') setAuthRequired(true);
      show(msg === 'AUTH_REQUIRED' ? 'Please login again' : msg, false);
    }
  }

  async function runAction(path: string, message = 'Action completed',code?:string) {
    const discountDelete = /^\/admin\/discounts\/\d+\/delete$/.test(path);
    const fa = document.documentElement.lang === 'fa';
    const target = new URL(path, window.location.origin);
    const parts = target.pathname.split('/').filter(p => p && !['admin', 'toggle', 'delete'].includes(p));
    const key = parts.includes('reseller') ? 'reseller-plans' : parts[0];
    const entities:Record<string,[string,string]> = {
      'openvpn-profiles':['پروفایل OpenVPN', 'OpenVPN profile'], servers:['سرور','server'],
      categories:['دسته‌بندی','category'], plans:['تعرفه','plan'], 'reseller-plans':['تعرفهٔ نمایندگی','reseller plan'],
      payments:['کارت پرداخت','payment card'], resellers:['نماینده','reseller'], 'service-types':['نوع سرویس','service type'],
    };
    const label = entities[key]?.[fa ? 0 : 1] || (fa ? 'مورد انتخاب‌شده' : 'selected item');
    const id = target.searchParams.get('key') || parts.find(p => /^\d+$/.test(p)) || '';
    const subject = label + (id ? ' #' + id : '');
    const confirmation = discountDelete
      ? (fa ? 'این کد حذف شود؟ در صورت وجود سابقه، تاریخچه سفارش‌ها در آرشیو حفظ می‌شود.'
            : 'Delete this discount? Used codes will be archived to preserve order history.')
      : target.pathname.endsWith('/delete')
        ? (fa ? subject + ' حذف شود؟' : 'Delete ' + subject + '?')
        : (fa ? 'وضعیت ' + subject + ' تغییر کند؟' : 'Change status of ' + subject + '?');
    await confirmAction(confirmation,{code,execute:async()=>{
    try {
      const result = discountDelete ? await submitForm(path, {}) : await getAction(path);
      show(discountDelete ? result?.message || message : message, true);
      setReloadKey((x) => x + 1);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg === 'AUTH_REQUIRED') setAuthRequired(true);
      show(msg === 'AUTH_REQUIRED' ? 'Please login again' : msg, false);
      if(msg!=="AUTH_REQUIRED")throw err;
    }
    }});
  }

  if (authRequired) {
    return (
      <main className="login-state">
        <section className="card login-card">
           {modern ? <BrandImage/> : <div className="logo-mark mx-auto mb-4"><span>D</span></div>}
          <h1>Login required</h1>
          <p className="muted">Your admin session is not active. Login again to open the D BOT admin panel.</p>
          <a className="btn primary mt-4" href={publicWebPath('/login')}>Open Login</a>
        </section>
        {toast && <div role="status" aria-live="polite" className={`toast ${toast.good ? 'good' : 'bad'}`}>{toast.text}</div>}
      </main>
    );
  }

  return (
    <Appearance.Provider value={theme.id}><ModernPanel.Provider value={modern}><ConfirmationHost/>
    <SectionArtwork.Provider value={sectionArt[section]}>
    <div data-theme-pending={theme.pending || undefined} className={`shell section-${section} ${modern?'db-modern':''} ${modern&&rail?'db-rail':''}`}>
      <div className="admin-ambient" aria-hidden="true">
        <span className="admin-ambient-glow" />
        <span className="admin-ambient-wave one" />
        <span className="admin-ambient-wave two" />
      </div>
      <aside
        id="db-sidebar" className={`${chrome('sidebar')} ${collapsed ? 'collapsed' : ''} ${mobileOpen ? 'mobile-open' : ''}`}
        onMouseEnter={() => !modern && setSidebarHovered(true)}
        onMouseLeave={() => setSidebarHovered(false)}
        onFocusCapture={() => !modern && setSidebarFocused(true)}
        onBlurCapture={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setSidebarFocused(false);
        }}
      >
        <div className={chrome('sidebar-head')}>
          <a className={chrome('brand')} aria-label="D BOT" href={navPrefix + '/admin'} onClick={(event) => openSection({ key: 'dashboard', href: '/admin' }, event)}>
            {modern ? <BrandImage/> : <div className="logo-mark"><span>D</span></div>}
            <div className={chrome('brand-copy')}><strong>D BOT</strong></div>
          </a>
          <button className={chrome('sidebar-close')} type="button" aria-label="Close sidebar" onClick={() => setMobileOpen(false)}>
            <X size={21} />
          </button>
        </div>
        <nav id="admin-navigation" className={chrome('sidebar-nav')} aria-label="Admin navigation">
          {navGroups.map(({label,items})=>{
            const visible=items.filter(item=>!(item.key==='openvpn-profiles'&&features?.openvpn===false)&&!(['resellers','pasarguard-panel-sales'].includes(item.key)&&features?.resellers===false));
            if(!visible.length)return null;
            const direct=label==='Main';
            const GroupIcon=label==='Sales'?ShoppingBag:label==='Users'?Users:label==='System'?Server:Settings;
            const open=expanded===label;
            const name=fa?({Sales:'فروش',Users:'کاربران',System:'سیستم',Settings:'تنظیمات'} as Record<string,string>)[label]:label;
            return <div className={chrome('nav-section')} key={label}>
              {!direct&&<button type="button" title={name} aria-label={name} aria-expanded={open} aria-controls={open?'nav-'+label:undefined}
                className={chrome('nav-link')+(parent===label?' active':'')} onClick={()=>expand(open?undefined:label)}>
                <GroupIcon/><span className={chrome('nav-title')}>{name}</span>
                <GroupArrow className="group-arrow"/>
              </button>}
              {(direct||open)&&<div id={direct?undefined:'nav-'+label} className={direct?'':'nav-children'}>{visible.map(item=>{
                const Icon=item.icon;
                const title=item.key==='settings'?(fa?'تنظیمات عمومی':'General Settings'):item.key==='theme'&&fa?'تم':item.title;
                return <a key={item.key} className={chrome('nav-link')+(section===item.key?' active':'')}
                  title={title} aria-label={title} aria-current={section===item.key?'page':undefined}
                  href={navPrefix+item.href} onClick={event=>openSection(item,event)}>
                  <Icon/><span className={chrome('nav-title')}>{title}</span>
                </a>;
              })}</div>}
            </div>;
          })}
        </nav>
        <div className={chrome('sidebar-footer')}>
          <div className={chrome('sidebar-language-row')} title="Language">
            <Languages size={19} aria-hidden="true" />
            <span className={chrome('sidebar-language-label')}>Language</span>
            <LanguageSwitch compact />
          </div>
          <InstallationCount/>
          <a
            className={chrome('sidebar-github')}
            href="https://github.com/officialdarvish/D_bot"
            target="_blank"
            rel="noopener noreferrer"
            title="D Bot on GitHub"
            aria-label="D Bot on GitHub"
          >
            <Github size={20} aria-hidden="true" />
            <span>GitHub Project</span>
          </a>
        </div>
      </aside>
      <button
        type="button"
        className={`${chrome('sidebar-backdrop')} ${mobileOpen ? 'visible' : ''}`}
        aria-label="Close navigation"
        tabIndex={mobileOpen ? 0 : -1}
        onClick={() => setMobileOpen(false)}
      />

      <main className={chrome('main')}>
        <header className={chrome('topbar')}>
          <div className={chrome('top-left')}>
            <button className="menu-btn" type="button" aria-label="Open navigation" aria-controls="admin-navigation" aria-expanded={mobileOpen} onClick={() => setMobileOpen((x) => !x)}><Menu /></button>
            {modern && <>
              <button type="button" className="db-rail-toggle" aria-controls="db-sidebar" aria-expanded={!rail}
                aria-label={fa?'تغییر عرض منو':'Toggle sidebar'} onClick={toggleRail}>
                {fa!==rail?<ChevronsRight size={17}/>:<ChevronsLeft size={17}/>}
              </button>
              <h1 ref={heading} tabIndex={-1}><CurrentIcon aria-hidden="true"/>{title.title}</h1>
            </>}
            {searchable && <label className="searchbox"><Search size={18} /><input ref={searchInput} aria-label="Search admin panel" value={globalQuery} onChange={(e) => setGlobalQuery(e.target.value)} placeholder="Search anything..." /><span className="kbd" aria-hidden="true">Ctrl / ⌘ K</span></label>}
          </div>
          <div className={modern?'db-top-tools':'top-actions only-profile'}>
            {modern && section==='dashboard' && <span className={`db-poll ${poll}`} data-no-i18n="true" role="status">
              {poll==='online' ? (fa?'تلگرام متصل':'Telegram connected') :
               poll==='stale' ? (fa?'تلگرام بدون پاسخ':'Telegram unresponsive') :
               (fa?'وضعیت تلگرام نامشخص':'Telegram status unknown')}
            </span>}
            {modern && section!=='dashboard' && <button className="db-refresh" type="button"
              aria-label={fa?'تازه‌سازی':'Refresh'} onClick={()=>setReloadKey(x=>x+1)}><RefreshCw size={17}/></button>}

            <button className="profile profile-button" onClick={() => setProfileOpen(true)}>
              <div className="avatar">{profileAvatar ? <img src={profileAvatar} alt="Admin" /> : modern ? <BrandImage/> : 'A'}</div>
              <div className="profile-copy"><b>Admin</b><small>Owner</small></div><ChevronDown size={16} />
            </button>
          </div>
        </header>

        <div className={chrome('content')}>
          {!modern && <div className="page-title">
            <div><h1 ref={heading} tabIndex={-1}>{title.title}</h1>{title.subtitle ? <p>{title.subtitle}</p> : null}</div>
            <div className="actions">
              {section !== 'dashboard' && <button className="btn" onClick={() => setReloadKey((x) => x + 1)}><RefreshCw size={16} /> Refresh</button>}
            </div>
          </div>}

          <SectionRenderer onPoll={setPoll} section={section} query={searchable ? globalQuery : ''} reloadKey={reloadKey} setAuthRequired={setAuthRequired} openModal={setModal} runAction={runAction} show={show} features={features} featuresError={capabilities.error} />
        </div>
      </main>
      {modal && <FormModal emblem={modern?<Crystal name={sectionArt[section]}/>:null} onAuthRequired={() => setAuthRequired(true)} modal={modal} onClose={() => setModal(null)} onSubmit={submitModal} show={show} />}
      {profileOpen && <ProfileModal avatar={profileAvatar} setAvatar={setProfileAvatar} onClose={() => setProfileOpen(false)} show={show} />}
      {toast && <div role="status" aria-live="polite" className={`toast ${toast.good ? 'good' : 'bad'}`}>{toast.text}</div>}
    </div>
    </SectionArtwork.Provider>
    </ModernPanel.Provider></Appearance.Provider>
  );
}

function ProfileModal({ avatar, setAvatar, onClose, show }: { avatar: string; setAvatar: (v: string) => void; onClose: () => void; show: (m: string, good?: boolean) => void }) {
  function upload(file?: File | null) {
    if (!file) return;
    if (!file.type.startsWith('image/')) { show('Please choose an image file', false); return; }
    const fa = document.documentElement.lang === 'fa';
    const failed = () => show(fa?'ذخیرهٔ عکس ممکن نشد. تصویر یا فضای مرورگر را بررسی کنید.':'Could not save this image. Check the file and browser storage.',false);
    if(file.size > 4*1024*1024){show(fa?'حداکثر حجم عکس ۴ مگابایت است.':'Choose an image up to 4 MB.',false);return;}
    const url = URL.createObjectURL(file);
    const image=new Image();
    image.onerror=()=>{URL.revokeObjectURL(url);failed()};
    image.onload=()=>{
      try{
        const canvas=document.createElement('canvas'),size=Math.min(image.width,image.height);
        canvas.width=canvas.height=Math.min(320,size);
        canvas.getContext('2d')!.drawImage(image,(image.width-size)/2,(image.height-size)/2,size,size,0,0,canvas.width,canvas.height);
        const data=canvas.toDataURL('image/jpeg',.88);
        localStorage.setItem('dbot_admin_avatar',data);
        setAvatar(data);show('Profile photo updated',true);
      }catch{failed()}finally{URL.revokeObjectURL(url)}
    };
    image.src=url;
  }
  return (
    <AdminDialog label="Admin Profile" onClose={onClose}>
      <motion.div className="modal-card profile-modal" initial={{ scale: .96, opacity: 0 }} animate={{ scale: 1, opacity: 1 }}>
        <div className="modal-head"><PanelIcon name="users"/><h2>Admin Profile</h2><button type="button" className="icon-btn" aria-label="Close dialog" onClick={onClose}><X size={18} /></button></div>
        <div className="profile-preview avatar">{avatar ? <img src={avatar} alt="Admin" /> : 'A'}</div>
        <p className="muted">Role: <b>Owner</b></p>
        <label className="btn primary file-btn"><Upload size={16} /> Upload profile image<input type="file" accept="image/*" onChange={(e) => upload(e.target.files?.[0])} /></label>
        <button className="btn" onClick={() => { localStorage.removeItem('dbot_admin_avatar'); setAvatar(''); show('Profile photo removed', true); }}>Remove photo</button>
        <button className="btn danger" type="button" onClick={async () => {
          try { await getAction('/logout'); }
          catch (err) {
            if (!(err instanceof Error && err.message === 'AUTH_REQUIRED')) {
              show(document.documentElement.lang === 'fa' ? 'خروج انجام نشد. دوباره تلاش کنید.' : 'Logout failed. Please retry.', false);
              return;
            }
          }
          window.location.assign(publicWebPath('/login'));
        }}><LogOut size={16} /> Logout</button>
      </motion.div>
    </AdminDialog>
  );
}

function SectionRenderer(props: { onPoll:(value:string)=>void; features?: Record<string, boolean>; featuresError: string; section: SectionKey; query: string; reloadKey: number; setAuthRequired: (v: boolean) => void; openModal: (form: ModalForm) => void; runAction: (path: string, message?: string) => void; show: (message: string, good?: boolean) => void }) {
  const modern=useContext(ModernPanel);
  switch (props.section) {
    case 'dashboard': return <DashboardSection {...props} />;
    case 'users': return <UsersSection {...props} />;
    case 'servers': return <ServersSection {...props} />;
    case 'categories': return <CategoriesSection {...props} />;
    case 'connection': return <ConnectionSection {...props} />;
    case 'plans': return <PlansSection {...props} />;
    case 'payments': return <PaymentsSection {...props} />;
    case 'discounts': return <DiscountsSection {...props} />;
    case 'resellers': return <ResellersSection {...props} />;
    case 'custom': return <CustomSection emblem={modern?<Crystal name="bot"/>:undefined} reloadKey={props.reloadKey} setAuthRequired={props.setAuthRequired} show={props.show} />;
    case 'miniapp': return <MiniAppCustomization {...props} initialTab="settings" />;
    case 'theme': return <ThemePage onAuth={props.setAuthRequired}/>;
    case 'licence': return <LicenceSection emblem={modern?<Crystal name="key"/>:undefined} reloadKey={props.reloadKey} setAuthRequired={props.setAuthRequired} />;
    case 'settings': return <SettingsSection {...props} />;
    case 'incidents': return <IncidentCenter emblem={modern?<Crystal name="cpu"/>:undefined} {...props} />;
    case 'backup': return <BackupSection {...props} />;
    case 'service-types': return <ServiceTypesSection {...props} />;
    case 'test-account': return <TestAccountSection {...props} />;
    case 'openvpn-profiles': return <OpenVPNProfilesSection {...props} />;
    case 'pasarguard-panel-sales': return <PasarGuardPanelSalesSection {...props} />;
    default: return null;
  }
}

function useApi<T>(path: string, reloadKey: number, setAuthRequired: (v: boolean) => void, backgroundRefresh = false) {
  const [data, setData] = useState<T | null>(null);
  const [lastSuccess,setLastSuccess]=useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    if (!backgroundRefresh) {setLoading(true);setError('');}
    fetchJson<T>(path, controller.signal)
      .then((json) => { if (!cancelled) {setData(json);setError('');setLastSuccess(new Date().toLocaleTimeString());} })
      .catch((err) => {
        if (cancelled || controller.signal.aborted) return;
        const msg = err instanceof Error ? err.message : String(err);
        if (msg === 'AUTH_REQUIRED') setAuthRequired(true);
        setError(msg);
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; controller.abort(); };
  }, [path, reloadKey, setAuthRequired, backgroundRefresh]);
  return { data, loading, error, setData, lastSuccess };
}

function DashboardSection({ reloadKey, setAuthRequired, show, onPoll }: any) {
  const modern=useContext(ModernPanel);
  const [exportOpen,setExportOpen]=useState(false);
  const {language, t} = useUiLanguage();
  const [resetting, setResetting] = useState(false);
  const [refreshCycle, setRefreshCycle] = useState(0);
  const { data, loading, error, lastSuccess } = useApi<DashboardApi>('/admin/api/v2/dashboard', reloadKey + refreshCycle, setAuthRequired, true);
  useEffect(() => {
    const interval = window.setInterval(() => {
      if (document.visibilityState !== 'hidden') setRefreshCycle((v) => v + 1);
    }, 60_000);
    return () => window.clearInterval(interval);
  }, []);
  const rawChartData = data?.chart_ranges?.[0]?.data || [];
  const chartData = rawChartData.map(row=>({...row,label:new Date(row.date+'T00:00:00Z').toLocaleDateString(language==='fa'?'fa-IR':'en-US',{day:'numeric',month:'short',timeZone:'UTC'})}));
  const chartTicks = Array.from(new Set([...chartData.filter((_, index) => index % 3 === 0).map((row) => row.label), ...(chartData.length ? [chartData[chartData.length - 1].label] : [])]));
  const stats = data?.stats || {};
  if (loading) return <SkeletonGrid />;
  if (!data) return <EmptyState message={error || 'Dashboard could not be loaded.'} />;
  const displaySales = Number(stats.monthly_sales || 0);
  const displayTrend = Number(stats.monthly_sales_change || 0);
  const statCards = [
    { label: 'Total Revenue', value: toman(displaySales), trend: displayTrend, icon: Gauge, cls: 'purple' },
    { label: 'New Orders', value: money(stats.today_orders), trend: stats.orders_change, icon: ShoppingCart, cls: 'blue' },
    { label: 'Total Users', value: money(stats.users_total), trend: stats.users_change, comparison: language==='fa'?'ثبت‌نام امروز نسبت به دیروز':'Signups today vs yesterday', icon: Users, cls: 'green' },
    { label: 'Active Services', value: money(stats.active_services), trend: null, icon: Server, cls: 'cyan' }
  ];
  return (
    <>
      {error&&<div className="settings-error" role="alert">{language==='fa'?'اطلاعات قدیمی است. آخرین دریافت موفق ':'Data may be stale. Last success '}{lastSuccess} <button type="button" className="btn" onClick={()=>setRefreshCycle(x=>x+1)}>{language==='fa'?'تلاش دوباره':'Retry'}</button></div>}
      <div className="cards4">
        {statCards.map((card, index) => <StatCard key={card.label} {...card} index={index} />)}
      </div>
      <div className="dashboard-status-row">
        <SystemStatus onPoll={onPoll} resources={data.resources} setAuthRequired={setAuthRequired} />
        <SystemUpdate emblem={modern?<Crystal name="package"/>:undefined} />
      </div>
      <section className="panel revenue-panel dashboard-revenue-section">
          <div className="panel-head">
            <div><h2 className="row-left">{modern&&<LineChart size={20}/>}Revenue Overview</h2></div>
            <div className="actions">
              {modern&&<button type="button" className="btn" aria-expanded={exportOpen} onClick={()=>setExportOpen(v=>!v)}><Download size={16}/>{language==='fa'?'خروجی':'Export'}</button>}
              <button className="btn" type="button" disabled={resetting} onClick={async () => { if (!await confirmAction(t('Start a new permanent 30-day display period? Previous sales remain in Export.'))) return; setResetting(true); try { await submitForm('/admin/api/v2/dashboard/revenue-reset', {}); setRefreshCycle((v) => v + 1); show?.('A new 30-day period has started. Previous sales remain in Export.', true); } catch (error) { show?.(String(error), false); } finally { setResetting(false); } }}><RefreshCw size={15} /> {resetting ? 'Resetting...' : 'Reset Display'}</button>
            </div>
          </div>
          <div className="db-contents" hidden={modern&&!exportOpen}><RevenueExport cycleStart={data.revenue_cycle?.start} language={language} /></div>
          <div className="panel-title-value"><strong>{toman(displaySales)}</strong><span className={displayTrend<0?"stat-trend negative":"stat-trend"}>{pct(displayTrend)} vs previous range</span></div>
          <div className="chart-wrap" dir="ltr">
            <RevenueChart data={chartData} ticks={chartTicks} />
          </div>
      </section>
      <RecentOrders orders={data.latest_orders} />
    </>
  );
}

function StatCard({ label, value, trend, comparison, icon: Icon, cls, index }: any) {
  return (
    <motion.div className={`card stat-card ${cls}`} initial={{ opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: index * .06 }}>
      <div className="stat-head"><div><div className="stat-label">{label}</div><div className="stat-value">{value}</div>{trend!=null&&<div className={trend<0?"stat-trend negative":"stat-trend"}>{pct(trend)} <span className="muted">{comparison||'vs previous range'}</span></div>}</div><PanelIcon name={(['wallet','orders','users','servers'] as const)[index as number]}><div className="stat-icon"><Icon size={22} /></div></PanelIcon></div>
    </motion.div>
  );
}

function SystemStatus({ resources, setAuthRequired, onPoll }: { onPoll:(value:string)=>void; resources: ResourceMetric[]; setAuthRequired: (v: boolean) => void }) {
  const [rows, setRows] = useState<ResourceMetric[]>(resources || []);
  const modern = useContext(ModernPanel);
  const [telegram,setTelegram]=useState('unknown');
  const [lastUpdated, setLastUpdated] = useState('');
  const [stale, setStale] = useState(false);
  useEffect(()=>{
    onPoll(stale?'unknown':telegram);
    return ()=>onPoll('unknown');
  },[telegram,stale,onPoll]);
  useEffect(() => {
    setRows(resources || []);
    setLastUpdated(new Date().toLocaleTimeString());
    setStale(false);
  }, [resources]);
  useEffect(() => {
    let active = true;
    let pending = false;
    let controller: AbortController | null = null;
    const refresh = async () => {
      if (!active || pending || document.visibilityState === 'hidden') return;
      pending = true;
      controller = new AbortController();
      try {
        const result = await fetchJson<{ ok: boolean; resources: ResourceMetric[]; updated_at: string; telegram_poll?:string }>('/admin/api/v2/resources', controller.signal);
        if (active) {
          setTelegram(result.telegram_poll||'unknown');setRows(result.resources);
          setLastUpdated(new Date(result.updated_at).toLocaleTimeString());
          setStale(false);
        }
      } catch (error) {
        if (!active) return;
        if (error instanceof Error && error.message === 'AUTH_REQUIRED') {
          window.clearInterval(interval);
          active = false;
          setAuthRequired(true);
        } else setStale(true);
      } finally { pending = false; }
    };
    if (modern) void refresh();
    const interval = window.setInterval(() => { void refresh(); }, 5_000);
    const onVisible = () => { if (document.visibilityState === 'visible') void refresh(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      active = false;
      window.clearInterval(interval);
      document.removeEventListener('visibilitychange', onVisible);
      controller?.abort();
    };
  }, [setAuthRequired,modern]);
  return <section className="panel system-status-wide"><div className="panel-head"><div><h2>System Status</h2><p className="muted">Telegram · {telegram==='online'?'Connected':telegram==='stale'?'No recent response':'Unknown'}</p><p className="muted system-status-subtitle">Auto update every 5 seconds{lastUpdated ? ` · ${lastUpdated}` : ''}</p></div><span className={`badge ${stale ? 'orange' : 'green'}`} role="status">{stale ? 'Retrying…' : 'Live'}</span></div><div className="progress-list system-status-list">{rows.map((r) => <div className={`progress-row ${r.cls}`} key={r.title}><div className="progress-name"><PanelIcon name={/ram/i.test(r.title)?'ram':/ssd|disk/i.test(r.title)?'disk':'cpu'}><ResourceIcon title={r.title} /></PanelIcon><span>{(/ram/i.test(r.title) ? 'RAM Usage' : /ssd|disk/i.test(r.title) ? 'Disk Usage' : /cpu/i.test(r.title) ? 'CPU Usage' : r.title)}</span></div><div className="progress-value-row"><div className="progress-track"><div className="progress-fill" style={{ width: `${Math.min(100, Math.max(0, Number(r.percent || 0)))}%` }} /></div><strong>{Math.round(Number(r.percent || 0))}%</strong></div><small className="system-resource-detail" dir="ltr">{r.detail || '—'}</small>{/ssd|disk/i.test(r.title)&&<DiskCleanup setAuthRequired={setAuthRequired} onClean={()=>{void fetchJson<{resources:ResourceMetric[]}>('/admin/api/v2/resources').then(d=>setRows(d.resources)).catch(()=>setStale(true))}} />}</div>)}</div></section>;
}

function RecentOrders({ orders }: { orders: OrderItem[] }) {
  const fa=useUiLanguage().language==='fa';
  if(!orders.length)return <section className="card"><h2>{fa?"آخرین سفارش‌ها":"Recent Orders"}</h2><p className="muted">{fa?'سفارشی در این بازه ثبت نشده است.':'No orders in this period.'}</p></section>;
  return <section className="card table-card recent"><div className="panel-head"><h2 className="row-left"><PanelIcon name="orders"/>{fa?"آخرین سفارش‌ها":"Recent Orders"}</h2></div><div className="table-scroll" tabIndex={0} role="region" aria-label={fa?"آخرین سفارش‌ها":"Recent Orders"}><table><thead><tr><th>Order ID</th><th>User</th><th>Plan</th><th>Amount</th><th>Payment</th><th>Status</th><th>Date</th></tr></thead><tbody>{orders.map((o) => <tr key={o.id}><td><bdi dir="ltr">#ORD-{o.id}</bdi></td><td><div className="row-left"><span className="tiny-avatar">{firstLetter(o.user?.full_name || o.user?.username)}</span>{o.user?.full_name || o.user?.username || o.user?.telegram_id || '-'}</div></td><td>{orderPlanTitle(o)}</td><td><bdi>{toman(o.amount_irt)}</bdi></td><td>{paymentLabel(o.payment_method)}</td><td><Status text={o.status}/></td><td>{shortDate(o.created_at)}</td></tr>)}</tbody></table></div></section>;
}

function Metrics({items}:{items:[Artwork,string,number][]}) {
  const fa = useUiLanguage().language==='fa';
  return <dl className="db-metrics" data-no-i18n="true">{items.map(([name,label,value])=>
    <div key={label}><dt>{label}</dt><dd>{value.toLocaleString(fa?'fa-IR':'en-US')}</dd><Crystal name={name}/></div>
  )}</dl>;
}

function UsersSection({ query, reloadKey, setAuthRequired }: any) {
  const modern=useContext(ModernPanel);
  const userFa=useUiLanguage().language==='fa';
  const [{ page, search }, setRequest] = useState({ page: 1, search: '' });
  const [historyUser, setHistoryUser] = useState<UserItem | null>(null);
  const pageSize = 100;
  useEffect(() => {
    const next = String(query || '').trim();
    if (next === search) return;
    const timeout = window.setTimeout(() => setRequest({ page: 1, search: next }), 275);
    return () => window.clearTimeout(timeout);
  }, [query, search]);
  const q = encodeURIComponent(search);
  const { data, loading, error } = useApi<ApiList<UserItem>>(`/admin/api/v2/users?page=${page}&page_size=${pageSize}&q=${q}`, reloadKey, setAuthRequired);
  if (loading) return <SkeletonGrid />;
  if (error || !data) return <EmptyState message={error || 'Users could not be loaded.'} />;
  const total = Number(data.total || data.items.length || 0);
  const totalPages = Math.max(1, Math.ceil(total / Number(data.page_size || pageSize)));
  const table = <DataTable title={`Users (${money(total)})`} columns={['User', 'Telegram ID', 'Reseller', 'Referral', 'Purchases', 'Wallet', 'Status', 'Joined', userFa?'عملیات':'Actions']} rows={data.items.map((u) => [<div className="row-left" key="u"><span className="tiny-avatar">{firstLetter(u.full_name || u.username)}</span><div><b>{u.full_name || u.username || 'Unknown'}</b><div className="muted"><bdi dir="ltr">{u.username?'@'+u.username:(userFa?'بدون نام کاربری':'No username')}</bdi></div></div></div>, u.telegram_id, <span key="r" className={`status-icon ${u.is_reseller ? 'ok' : 'no'}`}>{u.is_reseller ? <CheckCircle2 size={18} /> : <XCircle size={18} />}</span>, u.referral_code || '-', u.purchases, toman(u.wallet_total), <span key="s" className={`badge ${u.is_blocked ? 'red' : 'green'}`}>{u.is_blocked ? 'Blocked' : 'Active'}</span>, shortDate(u.joined_at), <button key="list" className="btn mini" onClick={() => setHistoryUser(u)}>List</button>] )} />;
  return <>
    {modern && <Metrics items={[
      ['users',userFa?'کل نتایج':'All results',total],
      ['crown',userFa?'نمایندگان این صفحه':'Resellers on page',data.items.filter(u=>u.is_reseller).length],
      ['shield',userFa?'مسدود در این صفحه':'Blocked on page',data.items.filter(u=>u.is_blocked).length],
      ['orders',userFa?'خریدهای این صفحه':'Purchases on page',data.items.reduce((n,u)=>n+Number(u.purchases||0),0)],
    ]}/>}
    {historyUser && <UserHistory user={historyUser} onClose={() => setHistoryUser(null)} setAuthRequired={setAuthRequired}/ >}{table}{totalPages > 1 && <div className="pagination-card"><button className="btn" disabled={page <= 1} onClick={() => setRequest(current => ({ ...current, page: Math.max(1, current.page - 1) }))}>Previous</button><span className="badge">Page {page} / {totalPages}</span><button className="btn primary" disabled={page >= totalPages} onClick={() => setRequest(current => ({ ...current, page: Math.min(totalPages, current.page + 1) }))}>Next</button></div>}</>;
}


type PasarGuardSaleApi = {
  ok: boolean;
  settings: Record<'enabled' | 'server_id' | 'price_irt' | 'gb_price_irt' | 'hourly_price_irt' | 'max_users' | 'min_initial_gb', string>;
  servers: { id: number; name: string }[];
  orders: { id: number; username: string; telegram_id: number; status: string; price_irt: number; traffic_bytes: number; charged_irt: number; suspended: boolean; last_error?: string | null }[];
};

function PasarGuardPanelSalesSection({ reloadKey, setAuthRequired, show }: any) {
  const modern=useContext(ModernPanel);
  const fa=useUiLanguage().language==='fa';
  const [view,setView]=useState(0);
  const api = useApi<PasarGuardSaleApi>('/admin/api/v2/pasarguard-panel-sales', reloadKey, setAuthRequired);
  if (api.loading) return <SkeletonGrid />;
  if (api.error || !api.data) return <EmptyState message={api.error || 'Panel sale settings unavailable'} />;
  const data=api.data;
  return <div className="pg-panel-sale-page" data-view={modern?view:undefined}>
    {modern && <SectionTabs label={fa?'فروش پنل نمایندگی':'Panel sales'} selected={view} onSelect={setView}
      items={fa?['پنل‌های خریداری‌شده','تنظیمات فروش','درخواست‌های خرید']:['Purchased panels','Sales settings','Purchase requests']}/>}
    <ResellerOnboardingSettings emblem={modern?<Crystal name="display"/>:undefined} reloadKey={reloadKey} show={show} setAuthRequired={setAuthRequired}/>
    <section className="panel">
      <h2 className="row-left"><PanelIcon name="crown"/>Purchased panels and billing</h2>
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Scrollable table"><table><thead><tr><th>Order</th><th>Username</th><th>Telegram ID</th><th>Purchase</th><th>Traffic (GB)</th><th>Debited</th><th>State</th></tr></thead><tbody>
        {data.orders.map((order) => <tr key={order.id}><td>#{order.id}</td><td>{order.username}</td><td>{order.telegram_id}</td><td>{toman(order.price_irt)}</td><td>{(order.traffic_bytes / 1073741824).toFixed(3)}</td><td>{toman(order.charged_irt)}</td><td>{order.suspended ? 'Suspended' : order.status}{order.last_error ? <div className="muted">{order.last_error}</div> : null}</td></tr>)}
        {!data.orders.length && <tr><td colSpan={7}>No panel orders yet</td></tr>}
      </tbody></table></div>
    </section>
  </div>;
}

function OpenVPNProfilesSection({ reloadKey, setAuthRequired, query, openModal, runAction }: any) {
  const { data, loading, error } = useApi<OpenVPNProfilesApi>('/admin/api/v2/openvpn-profiles', reloadKey, setAuthRequired);
  if (loading) return <SkeletonGrid />;
  if (error || !data) return <EmptyState message={error || 'OpenVPN profiles could not be loaded.'} />;
  const rows = filterItems(data.items, query, ['name', 'file_name', 'content']);
  const serverOpts = serverOptions(data.servers || []);
  return <>
    <div className="filterbar"><button className="btn primary" onClick={() => openModal(openvpnProfileForm(serverOpts))}><Plus size={16} /> Add Profile</button><span className="badge">{rows.length} profiles</span></div>
    <div className="section-grid">{!rows.length && <EmptyState message="No items found. Add an item or clear the search." />}{rows.map((p) => <EntityCard key={p.id} title={p.name} icon={<FileText />} badge={p.is_active ? 'Active' : 'Inactive'} badgeClass={p.is_active ? 'green' : 'red'} kvs={[["File", p.file_name], ['Server ID', p.server_id || '-'], ['Profile ID', p.id], ['Content size', `${p.content?.length || 0} chars`]]} actions={<><button className="btn" onClick={() => openModal(openvpnProfileForm(serverOpts, p))}>Edit / View text</button><button className={p.is_active ? 'btn danger' : 'btn success'} onClick={() => runAction(`/admin/toggle/openvpn-profiles/${p.id}`, p.is_active ? 'Profile deactivated' : 'Profile activated')}>{p.is_active ? 'Deactivate' : 'Activate'}</button><button className="btn danger" onClick={() => runAction(`/admin/openvpn-profiles/${p.id}/delete`, 'Profile deleted')}><Trash2 size={15} /> Delete</button></>} />)}</div>
  </>;
}

function ServersSection({ query, reloadKey, setAuthRequired, openModal, runAction, show }: any) {
  const fa=useUiLanguage().language==='fa';
  const [changing,setChanging]=useState(false);
  async function changeServer(s:ServerItem,kind:'duplicate'|'delete'){
    if(changing)return;
    const name=s.display_name||s.name;
    if(kind==='delete'&&!await confirmAction(fa?'«'+name+'» غیرفعال و از فهرست حذف شود؟ سرویس‌ها، رسیدها و سوابق مالی حفظ می‌شوند.':'Deactivate and remove '+name+' from the list? Services, receipts and financial history will be retained.'))return;
    setChanging(true);
    try{
      await getAction('/admin/servers/'+s.id+'/'+kind);
      try{
        const list=await fetchJson<ApiList<ServerItem>>('/admin/api/v2/servers');
        setItems(list.items);show(kind==='delete'?(fa?'سرور از فهرست حذف شد.':'Server removed from list.'):(fa?'نسخهٔ جدید سرور ساخته شد.':'Server duplicated'),true);
      }catch{show(fa?'درخواست انجام شد. فقط فهرست را تازه کنید.':'Action saved. Refresh the list only.',false)}
    }catch(e){if((e as Error).message==='AUTH_REQUIRED')setAuthRequired(true);else show((e as Error).message,false)}
    finally{setChanging(false)}
  }
  const api = useApi<ApiList<ServerItem> & {connection_migration?:{merged:{canonical_id:number;alias_ids:number[]}[];conflicts:{server_ids:number[];reason:string}[]}}>('/admin/api/v2/servers', reloadKey, setAuthRequired);
  const [items, setItems] = useState<ServerItem[]>([]);
  const [refreshingId, setRefreshingId] = useState<number | null>(null);
  const [pendingNodeRefresh, setPendingNodeRefresh] = useState<number | null>(null);
  async function refreshPendingDeletes(id:number) {
    if(pendingNodeRefresh !== null)return;
    setPendingNodeRefresh(id);
    try {
      const result:any = await getAction(`/admin/servers/${id}/pending-deletes`);
      const diagnostic=result?.diagnostic as SanaeiPendingDeletes | undefined;
      if(!diagnostic)throw new Error(fa?'پاسخ بررسی معتبر نیست.':'Invalid diagnostics response.');
      setItems(prev=>prev.map(item=>item.id===id?{...item,sanaei_pending_deletes:diagnostic}:item));
      const complete=diagnostic.state==='complete';
      show(complete?(fa?'وضعیت صف حذف نودها خوانده شد.':'Node deletion queue read.'):(fa?'بررسی کامل صف ممکن نبود؛ وضعیت نامشخص است.':'Queue diagnostics incomplete; status unknown.'),complete);
    } catch(err) {
      const msg=err instanceof Error?err.message:String(err);
      if(msg==='AUTH_REQUIRED')setAuthRequired(true);
      else show(msg,false);
    } finally {setPendingNodeRefresh(null);}
  }
  useEffect(() => { if (api.data?.items) setItems(api.data.items); }, [api.data]);
  const rows = filterItems(items, query, ['name', 'display_name', 'panel_url', 'username', 'router_name']);
  async function refreshOne(id: number) {
    if (!await confirmAction('Test connection and update server status?')) return;
    setRefreshingId(id);
    try {
      const result: any = await getAction(`/admin/servers/${id}/refresh`);
      const fresh = await fetchJson<ApiList<ServerItem>>('/admin/api/v2/servers');
      setItems((prev) => prev.map((item) => fresh.items.find((x) => x.id === item.id) || item));
      show(result?.message || 'Connection OK. Server updated.', true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg === 'AUTH_REQUIRED') setAuthRequired(true);
      show(msg === 'AUTH_REQUIRED' ? 'Please login again' : msg, false);
    } finally {
      setRefreshingId(null);
    }
  }
  if (api.loading) return <SkeletonGrid />;
  if (api.error || !api.data) return <EmptyState message={api.error || 'Servers could not be loaded.'} />;
  return <>
    <div className="filterbar">
      <button className="btn primary" onClick={() => openModal(serverForm())}><Plus size={16} /> Add Server</button>
      <span className="badge">{rows.length} servers</span>
    </div>
    <div className="section-grid">{!rows.length && <EmptyState message="No items found. Add an item or clear the search." />}{rows.map((s) => {
      const isCustom = s.server_type === 'mikrotik';
      const isPasarGuard = s.server_type === 'pasarguard';
      const serviceBadgeEmoji = s.badge_emoji || (isCustom ? '🟠' : (isPasarGuard ? '🟢' : '🔵'));
      const serviceBadgeLabel = s.badge_label || (isCustom ? 'MikroTik / OpenVPN' : (isPasarGuard ? 'PasarGuard' : 'V2Ray'));
      const serviceBadgeColor = s.badge_color || (isCustom ? '#f97316' : (isPasarGuard ? '#22c55e' : '#2563eb'));
      const kvs: [string, any][] = isCustom ? [
        ['Service badge', `${serviceBadgeEmoji} ${serviceBadgeLabel}`],
        ['Circle color', serviceBadgeColor],
        ['Panel', 'MikroTik / Custom'],
        ['Router', s.router_name || s.username || '-'],
        ['Router host', s.router_host || '-'],
        ['Router port', s.router_port || '-'],
        ['PPP users', s.router_secrets || 0],
        ['Active', s.router_active || 0],
        ['Version', s.router_version || '-'],
        ['Last sync', s.last_router_sync_at || '-'],
        ['Scope', s.scope || 'all'],
        ['Login user', s.auth_username || '-'],
        ['URL', s.panel_url]
      ] : [
        ['Service badge', `${serviceBadgeEmoji} ${serviceBadgeLabel}`],
        ['Circle color', serviceBadgeColor],
        ['Panel', s.server_type_label || s.server_type],
        ['Users', s.user_count || 0],
        [isPasarGuard ? 'Groups' : 'Inbounds', s.inbound_ids?.length || 0],
        ...(isPasarGuard ? [
          ['PasarGuard role', `${s.pasarguard_role_name || 'custom'}${s.pasarguard_restricted ? ' · Restricted' : ''}`],
          ['User scope', String(s.pasarguard_capabilities?.users_read_scope || (s.pasarguard_restricted ? 'own' : 'all')).toUpperCase()],
          ['Group source', s.pasarguard_group_source || 'api'],
          ...(s.pasarguard_require_template ? [['Template routing', 'Auto-detected'] as [string, any]] : []),
        ] as [string, any][] : []),
        ['Last sync', s.last_inbound_sync_at || '-'],
        ...(s.server_type==='xui' ? [
          [fa?'صف حذف سنایی (فقط خواندنی)':'Sanaei deletion queue (read-only)',
            s.sanaei_pending_deletes?.state==='complete' && s.sanaei_pending_deletes.pending_count!==null && s.sanaei_pending_deletes.quarantined_count!==null
              ? (fa?`در صف: ${s.sanaei_pending_deletes.pending_count}، قرنطینه: ${s.sanaei_pending_deletes.quarantined_count}`:`Pending: ${s.sanaei_pending_deletes.pending_count}, quarantined: ${s.sanaei_pending_deletes.quarantined_count}`)
              : (s.sanaei_pending_deletes?.state==='partial'?(fa?'بررسی ناقص؛ شمارش کلی نامشخص':'Partial; total unknown'):(fa?'نامشخص / در دسترس نیست':'Unknown / unavailable'))],
          [fa?'نودهای مستقیم بررسی‌شده':'Direct nodes checked',s.sanaei_pending_deletes?.node_count!=null?`${s.sanaei_pending_deletes.checked_nodes}/${s.sanaei_pending_deletes.node_count}`:'—'],
          ...(s.sanaei_pending_deletes?.nodes || []).map(node=>[
            (fa?'نود ':'Node ') + node.node_id,
            node.state==='complete' && node.pending_count!==null && node.quarantined_count!==null
              ? (fa?`در صف: ${node.pending_count}، قرنطینه: ${node.quarantined_count}`:`Pending: ${node.pending_count}, quarantined: ${node.quarantined_count}`)
              : (fa?'نامشخص':'Unknown')
          ] as [string,any]),
          [fa?'زمان آخرین بررسی صف':'Queue checked at',s.sanaei_pending_deletes?.checked_at||'—'],
          [fa?'توجه':'Note',fa?'این گزارش تأیید حذف واقعی روی نود نیست.':'This report does not verify actual deletion on nodes.'],
        ] as [string,any][] : []),
        ['Scope', s.scope || 'public'],
        ['Username', s.username],
        ['URL', s.panel_url],
        ['Path', s.panel_path || '-']
      ];
      const statusBadge = !s.is_active ? 'Inactive' : (isCustom ? (s.router_online === false ? 'Offline' : 'Online') : 'Active');
      const statusClassName = !s.is_active ? 'red' : (statusBadge === 'Online' || statusBadge === 'Active' ? 'green' : 'red');
      return <EntityCard key={s.id} title={`${serviceBadgeEmoji} ${s.display_name || s.name}`} icon={<Server />} badge={statusBadge} badgeClass={statusClassName} kvs={kvs} actions={<>
        <button className="btn success" disabled={refreshingId === s.id} onClick={() => refreshOne(s.id)}><RefreshCw size={15} className={refreshingId === s.id ? 'spin' : ''} /> {refreshingId === s.id ? 'Testing' : 'Test & Update'}</button>
        {s.server_type==='xui'&&<button className="btn" disabled={pendingNodeRefresh!==null} onClick={()=>void refreshPendingDeletes(s.id)}><RefreshCw size={15} className={pendingNodeRefresh===s.id?'spin':''}/>{fa?'بررسی صف حذف نودها':'Check node deletion queue'}</button>}
        <button className="btn" onClick={() => openModal(serverForm(s))}>Edit</button>
        <button className={(s.is_active ? 'btn danger' : 'btn success')} onClick={() => runAction(`/admin/toggle/servers/${s.id}`, s.is_active ? 'Server deactivated' : 'Server activated')}>{s.is_active ? 'Deactivate' : 'Activate'}</button>
        <button className="btn" disabled={changing} onClick={()=>void changeServer(s,'duplicate')}>Duplicate</button>
        <button className="btn danger" disabled={changing} onClick={()=>void changeServer(s,'delete')}><Trash2 size={15}/> {fa?'حذف از فهرست':'Remove from list'}</button>
      </>} />;
    })}</div>
  </>;
}

function CategoriesSection({ query, reloadKey, setAuthRequired, openModal, runAction, show }: any) {
  const cats = useApi<ApiList<CategoryItem>>('/admin/api/v2/categories', reloadKey, setAuthRequired);
  const types = useApi<ApiList<ServiceTypeItem>>('/admin/api/v2/service-types', reloadKey, setAuthRequired);
  const srvs = useApi<ApiList<ServerItem>>('/admin/api/v2/servers', reloadKey, setAuthRequired);
  const [categoryOrder, setCategoryOrder] = useState<CategoryItem[]>([]);
  const [draggingId, setDraggingId] = useState<number | null>(null);
  const [savingOrder, setSavingOrder] = useState(false);

  useEffect(() => {
    setCategoryOrder(cats.data?.items || []);
  }, [cats.data]);

  if (cats.loading || srvs.loading || types.loading) return <SkeletonGrid />;
  if (cats.error || !cats.data) return <EmptyState message={cats.error || 'Categories could not be loaded.'} />;
  if (srvs.error || !srvs.data) return <EmptyState message={srvs.error || 'Servers could not be loaded. Please retry.'} />;
  if (types.error || !types.data) return <EmptyState message={types.error || 'Service types could not be loaded.'} />;
  const typeOptions = types.data.items.map((t) => ({ value: t.key, label: `${t.value}${t.is_active ? '' : ' (inactive)'}` }));
  const options = srvs.data.items.filter((srv) => (srv.scope || 'public') !== 'reseller').map((srv) => ({
    value: srv.id,
    label: `${srv.display_name || srv.name} · ${srv.server_type_label || srv.server_type}${srv.is_active ? '' : ' (inactive)'}`
  }));
  const rows = filterItems(categoryOrder, query, ['name']);
  const canReorder = !String(query || '').trim();

  function reorderCategories(list: CategoryItem[], fromId: number, toId: number) {
    const next = [...list];
    const from = next.findIndex((x) => x.id === fromId);
    const to = next.findIndex((x) => x.id === toId);
    if (from < 0 || to < 0 || from === to) return next;
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    return next;
  }

  async function saveCategoryOrder(list: CategoryItem[]) {
    setSavingOrder(true);
    try {
      await submitForm('/admin/categories/reorder', { ids: list.map((x) => x.id).join(',') });
      show('Category order saved for the Telegram bot', true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg === 'AUTH_REQUIRED') setAuthRequired(true);
      show(msg === 'AUTH_REQUIRED' ? 'Please login again' : msg, false);
    } finally {
      setSavingOrder(false);
    }
  }

  function onDropCategory(targetId: number) {
    if (!canReorder || draggingId === null) return;
    const next = reorderCategories(categoryOrder, draggingId, targetId);
    setCategoryOrder(next);
    setDraggingId(null);
    saveCategoryOrder(next);
  }

  return <>
    <div className="filterbar"><button className="btn primary" disabled={!options.length} onClick={() => openModal(categoryForm(options, typeOptions))}><Plus size={16} /> Add Category</button><span className="badge">{rows.length} categories</span></div>
    {(savingOrder || !canReorder) && <div className="plan-order-note">{!canReorder && <b>Clear search to reorder.</b>} {savingOrder && <b>Saving...</b>}</div>}
    <div className="section-grid plan-sort-grid">{!rows.length && <EmptyState message="No items found. Add an item or clear the search." />}{rows.map((c) => {
      const linkedNames = c.server_names?.length ? c.server_names.join(', ') : (c.server_id ? `Server #${c.server_id}` : '-');
      const serverCount = c.server_ids?.length || (c.server_id ? 1 : 0);
      const visibility = c.bot_visibility;
      const botStatus = !c.is_active ? 'Hidden: category disabled'
        : visibility?.status === 'reseller_only' ? 'Hidden: reseller-only server'
        : visibility?.status === 'missing_servers' ? 'Hidden: linked servers are missing'
        : visibility?.status === 'unlinked' ? 'Hidden: no linked servers'
        : visibility?.status === 'unsupported_provider' ? 'Hidden: unsupported server provider'
        : visibility?.status === 'paused' ? 'Visible: linked server is inactive (sales paused)'
        : visibility?.status === 'no_plan' ? 'Visible: no active plan yet'
        : visibility?.status === 'ready' ? (c.service_type_name ? `Visible under ${c.service_type_name}` : 'Visible under its provider Service Type') : 'Not verified';
      return <div key={c.id} className={`drag-card ${draggingId === c.id ? 'dragging' : ''}`} draggable={canReorder} onDragStart={() => canReorder && setDraggingId(c.id)} onDragOver={(e) => { if (canReorder) e.preventDefault(); }} onDrop={() => onDropCategory(c.id)} onDragEnd={() => setDraggingId(null)}><EntityCard title={c.name} icon={<Layers3 />} badge={c.is_active === false ? 'Inactive' : `${serverCount} server${serverCount === 1 ? '' : 's'}`} badgeClass={c.is_active === false ? 'red' : 'purple'} kvs={[['Category ID', c.id], ['Linked service', c.service_type_name || 'Auto — by server provider'], ['Linked servers', linkedNames], ['Server IDs', c.server_ids?.join(', ') || c.server_id || '-'], ['Bot menu', botStatus], ['Provider / Service Type', visibility?.provider_labels?.join(', ') || '-'], ['Bot visibility details', visibility?.detail || '-']]} actions={<><span className="drag-handle"><ListChecks size={15} /> Drag</span><button className="btn" onClick={() => openModal(categoryForm(options, typeOptions, c))}>Edit</button><button className={c.is_active === false ? 'btn success' : 'btn danger'} onClick={() => runAction(`/admin/toggle/categories/${c.id}`, c.is_active === false ? 'Category activated' : 'Category deactivated')}>{c.is_active === false ? 'Activate' : 'Deactivate'}</button><button className="btn danger" onClick={() => runAction(`/admin/categories/${c.id}/delete`, 'Category deleted')}>Delete</button></>} /></div>;
    })}</div>
  </>;
}

type ConvertCategory = { id: number; name: string; servers: { id: number; name: string; server_type: string }[] };
type ConvertRulesApi = { ok: boolean; categories: ConvertCategory[]; rules: Record<string, { price_per_gb_irt: number; server_ids: number[] }>; history?: { id: number; source_service_id: number; target_service_id?: number | null; user_id: number; status: string; error: string; created_at: string }[] };

function ConvertSettings({ reloadKey, setAuthRequired, show }: any) {
  const modern=useContext(ModernPanel);
  const api = useApi<ConvertRulesApi>('/admin/api/v2/plans/convert', reloadKey, setAuthRequired);
  const [rates, setRates] = useState<Record<string, string>>({});
  const [allowed, setAllowed] = useState<Record<string, number[]>>({});
  const [saving, setSaving] = useState(false);
  const [expanded, setExpanded] = useState(false);
  useEffect(() => {
    if (!api.data) return;
    const r: Record<string, string> = {};
    const a: Record<string, number[]> = {};
    for (const cat of api.data.categories) {
      r[String(cat.id)] = String(api.data.rules[String(cat.id)]?.price_per_gb_irt || 0);
      a[String(cat.id)] = (api.data.rules[String(cat.id)]?.server_ids || []).map(Number);
    }
    setRates(r); setAllowed(a);
  }, [api.data]);
  const toggle = (catId: number, serverId: number, checked: boolean) => {
    const key = String(catId);
    setAllowed((prev) => {
      const current = prev[key] || [];
      const next = checked
        ? (current.includes(serverId) ? current : [...current, serverId])
        : current.filter((id) => id !== serverId);
      return { ...prev, [key]: next };
    });
  };
  async function save() {
    if (!api.data) return;
    const rules: Record<string, { price_per_gb_irt: number; server_ids: number[] }> = {};
    for (const cat of api.data.categories) {
      const key = String(cat.id);
      const price = Number(rates[key] || 0);
      if (!Number.isSafeInteger(price) || price < 0 || price > 1000000000) {
        show(`Invalid per-GB price for ${cat.name}`, false); return;
      }
      if (price > 0) {
        rules[key] = { price_per_gb_irt: price, server_ids: (allowed[key] || []).filter((id) => cat.servers.some((srv) => srv.id === id)) };
      }
    }
    setSaving(true);
    try {
      await submitForm('/admin/plans/convert/save', { rules_json: JSON.stringify(rules) });
      show('Plan conversion settings saved', true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg === 'AUTH_REQUIRED') setAuthRequired(true);
      show(msg, false);
    } finally { setSaving(false); }
  }
  return <section className="plan-order-panel" style={{ marginBottom: 20 }}>
    <div className="panel-head"><h2>Convert — Category Pricing</h2>{!modern&&<button type="button" className="btn" onClick={() => setExpanded((open) => !open)}>{expanded ? 'Hide Convert' : 'Configure Convert'}</button>}</div>
    {(modern || expanded) && <div style={{ padding: 16 }}>
      <InfoButton title="Conversion settings"><p className="muted">Enter the monetary value of 1 GB in each category (Toman). Select the destination and source servers allowed for conversions. The bot converts remaining traffic by value and preserves the original expiry. Price 0 disables that category.</p></InfoButton>
      {api.loading ? <p className="muted">Loading convert settings...</p> : api.error ? <p>{api.error}</p> : (api.data?.categories || []).map((cat) => <div key={cat.id} className="drag-card convert-rule-card" style={{ marginBottom: 12, display: 'block' }}>
        <div style={{ fontWeight: 650, marginBottom: 10 }}>{cat.name}</div>
        <label style={{ display: 'block', marginBottom: 8 }}>Price per 1 GB (Toman)
          <input className="convert-price-input" type="number" min={0} step={1} value={rates[String(cat.id)] || '0'} onChange={(e) => setRates((prev) => ({ ...prev, [String(cat.id)]: e.target.value }))} style={{ display: 'block', marginTop: 6, width: '100%', maxWidth: 300 }} />
        </label>
        <div className="muted" style={{ marginBottom: 8 }}>Allowed servers (each must have an active public plan in this category)</div>
        {cat.servers.length ? cat.servers.map((server) => <label key={server.id} style={{ display: 'inline-flex', alignItems: 'center', gap: 8, marginRight: 18, marginBottom: 8 }}>
          <input type="checkbox" checked={(allowed[String(cat.id)] || []).includes(server.id)} onChange={(e) => toggle(cat.id, server.id, e.target.checked)} />
          {server.name} ({server.server_type === 'xui' ? 'Sanaei' : 'PasarGuard'})
        </label>) : <p className="muted">No active Sanaei/PasarGuard public plans in this category.</p>}
      </div>)}
      <button className="btn primary" type="button" disabled={saving || !api.data} onClick={save}>{saving ? 'Saving...' : 'Save Convert Settings'}</button>
      <div style={{ marginTop: 20 }}>
        <h3>Recent Conversions</h3>
        <p className="muted">Pending / needs_review entries require an administrator to reconcile both panels before any manual retry.</p>
        {(api.data?.history || []).length ? (api.data?.history || []).map((item) => <div key={item.id} className="convert-history-row">
          <b>#{item.id}</b> · Service #{item.source_service_id} → {item.target_service_id ? `#${item.target_service_id}` : 'pending'} · <strong>{item.status}</strong>
          {item.error && <div className="muted">{item.error}</div>}
        </div>) : <p className="muted">No conversion history yet.</p>}
      </div>
    </div>}
  </section>;
}

function PlansSection({ query, reloadKey, setAuthRequired, openModal, runAction, show }: any) {
  const modern=useContext(ModernPanel);
  const fa=useUiLanguage().language==='fa';
  const [view,setView]=useState(0);
  const plans = useApi<PlansApi>('/admin/api/v2/plans', reloadKey, setAuthRequired);
  const cats = useApi<ApiList<CategoryItem>>('/admin/api/v2/categories', reloadKey, setAuthRequired);
  const srvs = useApi<ApiList<ServerItem>>('/admin/api/v2/servers', reloadKey, setAuthRequired);
  const groupApi = useApi<ServerGroupsApi>('/admin/api/v2/server-groups', reloadKey, setAuthRequired);
  const [publicOrder, setPublicOrder] = useState<PlanItem[]>([]);
  const [resellerOrder, setResellerOrder] = useState<ResellerPackage[]>([]);
  const [dragging, setDragging] = useState<{ kind: 'public' | 'reseller'; id: number } | null>(null);
  const [savingOrder, setSavingOrder] = useState('');

  useEffect(() => {
    if (!plans.data) return;
    setPublicOrder(plans.data.plans || []);
    setResellerOrder(plans.data.reseller_packages || []);
  }, [plans.data]);

  if (plans.loading || cats.loading || srvs.loading || groupApi.loading) return <SkeletonGrid />;
  if (plans.error || !plans.data) return <EmptyState message={plans.error || 'Plans could not be loaded.'} />;
  const catOpts = categoryOptions(cats.data?.items || []);
  const groupsByServer = new Map((groupApi.data?.items || []).map((row) => [Number(row.server_id), row.groups || []]));
  const serverItems = (srvs.data?.items || []).map((server) => ({ ...server, client_groups: groupsByServer.get(Number(server.id)) || [] }));
  const srvOpts = serverOptions(serverItems);
  const canReorder = !query.trim();
  const publicPlans = filterItems(publicOrder, query, ['title']);
  const resellerPlans = filterItems(resellerOrder, query, ['title']);

  function reorderList<T extends { id: number }>(list: T[], fromId: number, toId: number) {
    const next = [...list];
    const from = next.findIndex((x) => x.id === fromId);
    const to = next.findIndex((x) => x.id === toId);
    if (from < 0 || to < 0 || from === to) return next;
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    return next;
  }

  async function saveOrder(kind: 'public' | 'reseller', list: { id: number }[]) {
    setSavingOrder(kind);
    try {
      await submitForm('/admin/plans/reorder', { kind, ids: list.map((x) => x.id).join(',') });
      show(kind === 'public' ? 'Public plan order saved' : 'Reseller plan order saved', true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg === 'AUTH_REQUIRED') setAuthRequired(true);
      show(msg === 'AUTH_REQUIRED' ? 'Please login again' : msg, false);
    } finally {
      setSavingOrder('');
    }
  }

  function onDropPlan(kind: 'public' | 'reseller', targetId: number) {
    if (!canReorder || !dragging || dragging.kind !== kind) return;
    if (kind === 'public') {
      const next = reorderList(publicOrder, dragging.id, targetId);
      setPublicOrder(next);
      saveOrder('public', next);
    } else {
      const next = reorderList(resellerOrder, dragging.id, targetId);
      setResellerOrder(next);
      saveOrder('reseller', next);
    }
    setDragging(null);
  }

  return <>
    <div className="filterbar">
      <div className="actions"><button className="btn primary" onClick={() => openModal(modern&&view===1?resellerPlanForm(catOpts,serverItems):planForm(catOpts,serverItems))}><Plus size={16} />{modern&&view===1?'Add Reseller Plan':'Add Plan'}</button></div>
      <span className="badge">{publicPlans.length + resellerPlans.length} plans</span>
    </div>
    {modern && <SectionTabs label={fa?'نوع پلن':'Plans'} selected={view} onSelect={setView}
      items={fa?['فروش عمومی','فروش نمایندگی','تبدیل تعرفه']:['Public sales','Reseller sales','Conversion']}/>}
    {modern && view!==2 && <Metrics items={[
      ['package',fa?'پلن‌های عمومی':'Public plans',publicPlans.length],
      ['crown',fa?'پلن‌های نمایندگی':'Reseller plans',resellerPlans.length],
      ['layers',fa?'دسته‌بندی‌ها':'Categories',cats.data?.items.length??0],
      ['servers',fa?'سرورها':'Servers',serverItems.length],
    ]}/>}
    <div className="plan-order-note" hidden={modern&&view===2}><ListChecks size={16} />{canReorder?'Drag and drop cards to change the order shown inside the Telegram bot sales list.':'Clear search to reorder.'} {savingOrder && <b>Saving...</b>}</div>
    <div className="db-contents" hidden={modern&&view!==2}>
      <ConvertSettings reloadKey={reloadKey} setAuthRequired={setAuthRequired} show={show} />
    </div>
    <div className="plan-columns" hidden={modern&&view===2}>
      {!publicPlans.length && !resellerPlans.length && <EmptyState message="No items found. Add an item or clear the search." />}
      <section className="plan-order-panel" hidden={modern&&view!==0}>
        <div className="panel-head"><h2>Public Plans Order</h2><span className="badge green">Bot Sales</span></div>
        <div className="section-grid plan-sort-grid">
          {modern && !publicPlans.length && resellerPlans.length>0 && <EmptyInline/>}
          {publicPlans.map((p) => <div key={`p${p.id}`} className={`drag-card ${dragging?.id === p.id && dragging.kind === 'public' ? 'dragging' : ''}`} draggable={canReorder} onDragStart={() => setDragging({ kind: 'public', id: p.id })} onDragOver={(e) => e.preventDefault()} onDrop={() => onDropPlan('public', p.id)} onDragEnd={() => setDragging(null)}><EntityCard headingLevel={3} title={p.title} icon={<Package />} badge={p.is_active ? 'Public / Active' : 'Public / Inactive'} badgeClass={p.is_active ? 'green' : 'red'} kvs={[["Price", planPriceDisplay(p)], ['Volume', `${p.volume_gb} GB`], ['Duration', `${p.duration_days} days`], ['Server', p.server_id || '-'], ['Category', p.category_id || '-'], ['Inbound mode', p.inbound_mode === 'manual' ? 'Manual' : 'Automatic'], ['Inbounds', p.inbound_mode === 'manual' ? (p.inbound_ids?.length || 0) : 'All active'], ['Client group', p.group_name || 'None'], ['Happ link', p.happ_encrypted_sub ? 'Encrypted' : 'Normal'], ['HWID devices', Number(p.hwid_limit || 0) > 0 ? `${p.hwid_limit} max` : 'Unlimited']]} actions={<><span className="drag-handle"><ListChecks size={15} /> Drag</span><button className="btn" onClick={() => openModal(planForm(catOpts, serverItems, p))}>Edit</button><button className={p.is_active ? 'btn danger' : 'btn success'} onClick={() => runAction(`/admin/toggle/plans/${p.id}`, p.is_active ? 'Plan deactivated' : 'Plan activated')}>{p.is_active ? 'Deactivate' : 'Activate'}</button><button className="btn danger" onClick={() => runAction(`/admin/plans/${p.id}/delete`, 'Plan deleted')}>Delete</button></>} /></div>)}
        </div>
      </section>
      <section className="plan-order-panel" hidden={modern&&view!==1}>
        <div className="panel-head"><h2>Reseller Plans Order</h2><span className="badge purple">Reseller Menu</span></div>
        <div className="section-grid plan-sort-grid">
          {modern && !resellerPlans.length && publicPlans.length>0 && <EmptyInline/>}
          {resellerPlans.map((p) => <div key={`r${p.id}`} className={`drag-card ${dragging?.id === p.id && dragging.kind === 'reseller' ? 'dragging' : ''}`} draggable={canReorder} onDragStart={() => setDragging({ kind: 'reseller', id: p.id })} onDragOver={(e) => e.preventDefault()} onDrop={() => onDropPlan('reseller', p.id)} onDragEnd={() => setDragging(null)}><EntityCard headingLevel={3} title={p.title} icon={<ShieldCheck />} badge={p.is_active ? 'Reseller / Active' : 'Reseller / Inactive'} badgeClass={p.is_active ? 'purple' : 'red'} kvs={[["Price", p.pricing_currency === 'USD' ? `$${p.price_usd || '0'}` : toman(p.price_irt)], ['Volume', `${p.volume_gb} GB`], ['Validity', `${p.reseller_validity_days} days`], ['Server', p.server_id || '-']]} actions={<><span className="drag-handle"><ListChecks size={15} /> Drag</span><button className="btn" onClick={() => openModal(resellerPlanForm(catOpts, serverItems, p))}>Edit</button><button className={p.is_active ? 'btn danger' : 'btn success'} onClick={() => runAction(`/admin/toggle/reseller-plans/${p.id}`, p.is_active ? 'Reseller plan deactivated' : 'Reseller plan activated')}>{p.is_active ? 'Deactivate' : 'Activate'}</button><button className="btn danger" onClick={() => runAction(`/admin/plans/reseller/${p.id}/delete`, 'Reseller plan deleted')}>Delete</button></>} /></div>)}
        </div>
      </section>
    </div>
  </>;
}

function PaymentCard({payment,children}:{payment:PaymentItem;children:React.ReactNode}){
 const fa=useUiLanguage().language==='fa';
 return <article tabIndex={0} className="payment-account" data-active={payment.is_active} aria-label={payment.owner_name}>
 {children}<Status tone={payment.is_active?'green':'red'} text={payment.is_active?(fa?'فعال':'Active'):(fa?'غیرفعال':'Inactive')}/>
 </article>
}

function PaymentsSection({ query, reloadKey, setAuthRequired, openModal, runAction }: any) {
  const modern=useContext(ModernPanel);
  const fa=useUiLanguage().language==='fa';
  const [view,setView]=useState(0);
  const payments = useApi<ApiList<PaymentItem>>('/admin/api/v2/payments', reloadKey, setAuthRequired);
  const srvs = useApi<ApiList<ServerItem>>('/admin/api/v2/servers', reloadKey, setAuthRequired);
  if (payments.loading || srvs.loading) return <SkeletonGrid />;
  if (payments.error || !payments.data) return <EmptyState message={payments.error || 'Payments could not be loaded.'} />;
  const paymentServers = (srvs.data?.items || []).filter((server) => server.is_active || payments.data?.items.some(p => p.server_id === server.id));
  const rows = filterItems(payments.data.items,query,['owner_name','card_number','server_type'])
    .filter(p=>!modern || view===0 || (p.server_type==='panel_reseller'?3:p.server_type==='reseller'?2:1)===view);
  return <>
    {modern && <SectionTabs label={fa?'حساب‌ها':'Accounts'} selected={view} onSelect={setView}
      items={fa?['همهٔ حساب‌ها','فروش عمومی','نمایندگان','پنل نمایندگی']:['All accounts','Public','Resellers','Reseller panels']}/>}
    <PaymentMethods addCard={() => openModal(paymentForm(paymentServers))} accountCount={rows.length} query={query} reloadKey={reloadKey} setAuthRequired={setAuthRequired}>{rows.map((p) => <PaymentCard key={p.id} payment={p}><EntityCard title={p.owner_name} icon={<CreditCard />} badge={p.server_type === 'panel_reseller' ? 'Reseller panel' : p.server_type === 'reseller' ? 'Reseller' : 'Public'} badgeClass="purple" kvs={[["Card / Account", p.card_number], ['Server Type', p.server_type], ['Server ID', p.server_id || '-'], ['Receipt reviewer', p.reviewer_telegram_id || 'Main admins']]} actions={<><button className="btn" onClick={() => openModal(paymentForm(paymentServers, p))}>Edit</button><button className="btn danger" onClick={() => runAction(`/admin/payments/${p.id}/delete`, 'Payment account deleted')}>Delete</button></>} /></PaymentCard>)}</PaymentMethods>
  </>;
}

function DiscountsSection({ query, reloadKey, setAuthRequired, openModal, runAction }: any) {
  const [history, setHistory] = useState<DiscountItem>();
  const [showArchived, setShowArchived] = useState(false);
  const fa = useUiLanguage().language === 'fa';
  const discounts = useApi<ApiList<DiscountItem> & { timezone: string; categories: {id:number;name:string}[]; plans: {id:number;title:string;category_id?:number}[] }>('/admin/api/v2/discounts' + (showArchived ? '?include_archived=true' : ''), reloadKey, setAuthRequired);
  const srvs = useApi<ApiList<ServerItem>>('/admin/api/v2/servers', reloadKey, setAuthRequired);
  if (discounts.loading || srvs.loading) return <SkeletonGrid />;
  if (discounts.error || !discounts.data) return <EmptyState message={discounts.error || 'Discounts could not be loaded.'} />;
  const rows = filterItems(discounts.data.items.filter(d => showArchived ? d.status === 'archived' : d.status !== 'archived'), query, ['code', 'discount_type']);
  const srvOpts = serverOptions(srvs.data?.items || []);
  const categoryOpts = (discounts.data.categories || []).map(c => ({value:c.id,label:`${c.name} (#${c.id})`}));
  const categoryNames = new Map((discounts.data.categories || []).map(c => [c.id,c.name]));
  const planOpts = (discounts.data.plans || []).map(p => ({value:p.id,label:`${p.title} (#${p.id})${p.category_id ? ' — ' + (categoryNames.get(p.category_id) || `#${p.category_id}`) : ''}`}));
  const timezone = discounts.data.timezone;
  const form = (discount?: DiscountItem) => discountForm(srvOpts, categoryOpts, planOpts, timezone, fa, discount);
  const labels = {active: 'Active', inactive: 'Inactive', expired: 'Expired', archived: 'Archived'};
  return <>
    {history && <DiscountHistory discount={history} onClose={() => setHistory(undefined)} onAuthRequired={setAuthRequired}/>}
    <div className="filterbar">
      <InfoButton title={fa?'محدوده کد تخفیف':'Discount scope'}>
       <p>{fa?'برای اعمال بدون محدودیت، محدوده را خالی بگذارید.':'Leave a scope empty for no restriction.'}</p>
       <p>{fa?'اگر دسته‌بندی و تعرفه را انتخاب کنید، هر دو باید مطابقت داشته باشند.':'When categories and plans are selected, both must match.'}</p>
      </InfoButton>
      <button className="btn primary" onClick={() => openModal(form())}><Plus size={16} /> Add Discount</button>
      <button className="btn" aria-pressed={showArchived} onClick={() => setShowArchived(v => !v)}>{showArchived ? 'Current discount codes' : 'Archived discount codes'}</button>
      <span className="badge">{rows.length} codes</span>
    </div>
    <div className="section-grid">
      {!rows.length && <EmptyState message="No items found. Add an item or clear the search." />}
      {rows.map(d => <EntityCard key={d.id} title={d.code} icon={<Tag />} badge={labels[d.status]}
        badgeClass={d.status === 'active' ? 'green' : 'red'}
        kvs={[
          ['Type', d.discount_type === 'percent' ? 'Percent' : 'Toman'],
          ['Value', d.discount_type === 'percent' ? d.value + '%' : toman(d.value)],
          ['Usage', d.used_count + ' / ' + (d.max_uses || '∞')],
          ['Per User', d.per_user_limit || 'Unlimited'],
          ['Allowed servers', d.allowed_server_names?.join(', ') || 'All servers'],
          ['Allowed categories', d.allowed_category_names?.join(', ') || 'All categories'],
          ['Allowed plans', d.allowed_plan_names?.join(', ') || 'All plans'],
          ['Expires', d.expires_at ? d.expires_at.slice(0,19).replace('T',' ') + ' · ' + timezone : 'No expiration'],
        ]}
        actions={<>
          <button className="btn" onClick={() => setHistory(d)}>Usage History</button>
          {d.status !== 'archived' && <>
            <button className="btn" onClick={() => openModal(form(d))}>Edit</button>
            <button className="btn danger" onClick={() => runAction('/admin/discounts/' + d.id + '/delete', 'Discount deleted',d.code)}>Delete</button>
          </>}
        </>} />)}
    </div>
  </>;
}

function ResellersSection({ query, reloadKey, setAuthRequired, openModal, runAction, show }: any) {
  const { data, loading, error, setData } = useApi<ApiList<ResellerItem>>('/admin/api/v2/resellers', reloadKey, setAuthRequired);
  const servers = useApi<ApiList<ServerItem>>('/admin/api/v2/servers', reloadKey, setAuthRequired);
  const groupApi = useApi<ServerGroupsApi>('/admin/api/v2/server-groups', reloadKey, setAuthRequired);
  const [selected, setSelected] = useState<ResellerItem | null>(null);
  const [financial, setFinancial] = useState<ResellerItem | null>(null);
  if (loading || servers.loading || groupApi.loading) return <SkeletonGrid />;
  if (error || servers.error || !data) return <EmptyState message={error || servers.error || 'Resellers could not be loaded.'} />;
  const groupsByServer = new Map((groupApi.data?.items || []).map((row) => [Number(row.server_id), row.groups || []]));
  const serverItems = (servers.data?.items || []).map((server) => ({ ...server, client_groups: groupsByServer.get(Number(server.id)) || [] }));
  const rows = filterItems(data.items, query, ['user.full_name', 'user.username', 'user.telegram_id']);
  if(financial)return <ResellerFinanceManager entry={financial} servers={serverItems} onClose={()=>setFinancial(null)} onChanged={()=>{fetchJson<ApiList<ResellerItem>>('/admin/api/v2/resellers').then(setData).catch(e=>show(e.message,false))}}/>;
  if (selected) return <><ResellerBillingHistory rid={selected.id} reloadKey={reloadKey}/><ResellerServicesLetter reseller={selected} reloadKey={reloadKey} setAuthRequired={setAuthRequired} onClose={() => setSelected(null)} /></>;
  return <>

    <div className="filterbar"><button className="btn primary" onClick={() => openModal(resellerForm(undefined, serverItems))}><Plus size={16} /> Add Reseller</button><span className="badge">{rows.length} resellers</span></div>
    <div className="section-grid">{!rows.length && <EmptyState message="No items found. Add an item or clear the search." />}{rows.map((r) => { const remain = Number(r.remaining_bytes ?? Number(r.total_bytes || 0)); return <EntityCard key={r.id} title={r.user.full_name || r.user.username || String(r.user.telegram_id)} icon={<UserCog />} badge={r.is_active ? 'Active' : 'Inactive'} badgeClass={r.is_active ? 'green' : 'red'} kvs={[["Request status",r.request_status||"approved"],["Panel",r.panel_username||"—"],["Financial system", r.billing_mode === "payg" ? "Pay As You Go" : "Volume purchase"], ["Reseller wallet (Toman)", Number(r.wallet_balance_irt || 0).toLocaleString()], ["Telegram ID", r.user.telegram_id], ['Total', gbFromBytes(r.total_bytes)], ['Used', gbFromBytes(r.used_bytes)], ['Reserved', gbFromBytes(r.reserved_bytes)], ['Remaining', gbFromBytes(remain)], ['Inbound mode', r.inbound_mode === 'manual' ? `Manual (${r.inbound_ids?.length || 0})` : 'Automatic (all active)'], ['Client group', (r.allowed_server_ids?.length?r.allowed_server_ids:r.server_id?[r.server_id]:[]).map(sid=>{const server=serverItems.find(item=>item.id===sid);const policy=r.inbound_policies?.[String(sid)];const group=policy&&'group_name' in policy?policy.group_name:sid===r.server_id?r.group_name:'';return group?`${server?.name||'#'+sid}: ${group}`:''}).filter(Boolean).join(', ')||'No client group'], ['Assigned servers', (r.allowed_server_ids?.length ? r.allowed_server_ids : r.server_id ? [r.server_id] : []).map(id => { const server = serverItems.find(item => item.id === id); return server ? `${server.name} (${server.server_type})` : `#${id}`; }).join(', ') || 'Not assigned'], ['Expires', shortDate(r.expires_at)]]} actions={<><button className="btn primary" onClick={()=>setFinancial(r)}>Tariffs & Financial System</button>{(r.entry_kind||'account')==='account'&&<><button className="btn" onClick={() => setSelected(r)}><FileText size={15} /> List</button><button className="btn" onClick={() => openModal(resellerForm(r, serverItems))}>Edit</button><button className="btn danger" onClick={() => runAction(`/admin/resellers/${r.id}/delete`, 'Reseller deleted')}>Delete</button></>}</>} />; })}</div>
  </>;
}

function ResellerServicesLetter({ reseller, reloadKey, setAuthRequired, onClose }: { reseller: ResellerItem; reloadKey: number; setAuthRequired: (v: boolean) => void; onClose: () => void }) {
  const path = `/admin/api/v2/resellers/${reseller.id}/services`;
  const { data, loading, error, setData } = useApi<ResellerServicesApi>(path, reloadKey, setAuthRequired);
  const items = data?.items || [];
  const activities = data?.activities || [];
  const account = data?.reseller || reseller;
  const activeCount = items.filter((x) => x.is_active).length;
  const renewCount = activities.filter((x) => x.action === 'renew').length;
  const createCount = activities.filter((x) => x.action === 'create').length;
  const topupCount = activities.filter((x) => x.action === 'topup' || x.action === 'quota_adjustment').length;
  const failedCount = activities.filter((x) => x.status === 'failed' || x.action.endsWith('_failed')).length;
  const accountRemaining = Number(account.remaining_bytes ?? Number(account.total_bytes || 0));
  return <section className="card reseller-letter reseller-letter-page">
    <div className="letter-flap" />
    <div className="panel-head letter-head">
      <div>
        <h2>List | {reseller.user.full_name || reseller.user.username || reseller.user.telegram_id}</h2>
        <p className="muted">@{reseller.user.username || '-'} · Telegram ID: {reseller.user.telegram_id}</p>
      </div>
      <button className="btn ghost" onClick={onClose}><X size={16} /> Back</button>
    </div>
    <div className="letter-summary">
      <div><b>{gbFromBytes(account.total_bytes)}</b><span>Total</span></div>
      <div><b>{gbFromBytes(account.used_bytes)}</b><span>Used</span></div>
      <div><b>{gbFromBytes(account.reserved_bytes)}</b><span>Reserved</span></div>
      <div><b>{gbFromBytes(accountRemaining)}</b><span>Remaining</span></div>
      <div><b>{items.length}</b><span>Total configs</span></div>
      <div><b>{activeCount}</b><span>Active configs</span></div>
      <div><b>{createCount}</b><span>Created orders</span></div>
      <div><b>{renewCount}</b><span>Renewal orders</span></div>
      <div><b>{topupCount}</b><span>Quota recharges</span></div>
      <div><b>{failedCount}</b><span>Failed operations</span></div>
    </div>
    {loading ? <p className="muted">Loading reseller configs...</p> : error ? <EmptyState message={error} /> : <>
      <ResellerDeletionReview rid={reseller.id} items={data?.deletion_review_tasks||[]} onAuthRequired={()=>setAuthRequired(true)} onChanged={async()=>{setData(await fetchJson<ResellerServicesApi>(path));}}/>
      <div className="reseller-activity-head">
        <div><h3>Activity & renewal history</h3><InfoButton title="Activity & renewal history"><p className="muted">Purchases, configurations and renewals at a glance. Open a card for details.</p></InfoButton></div>
        <span className="badge">{activities.length} operations</span>
      </div>
      <div className="reseller-activity-list">
        {activities.length ? activities.map(activity=><ResellerActivityCard key={activity.id} activity={activity}/>) : <EmptyState message="No reseller activity has been recorded yet." />}
      </div>
      <div className="reseller-config-head"><h3>Current configs</h3><span className="badge">{items.length} users</span></div>
      <div className="table-scroll letter-table"><table><thead><tr><th>Username</th><th>Created</th><th>Used</th><th>Total</th><th>Remaining</th><th>Usage</th><th>Expires</th><th>Server</th><th>Status</th></tr></thead><tbody>{items.length ? items.map((svc) => <tr key={svc.id}><td><b>{svc.username}</b><div className="muted">#{svc.id}</div></td><td>{shortDate(svc.created_at)}</td><td>{gbFromBytes(svc.used_bytes)}</td><td>{gbFromBytes(svc.total_bytes)}</td><td>{gbFromBytes(svc.remaining_bytes)}</td><td><div className="usage-cell"><span>{Number(svc.used_percent || 0).toFixed(1)}%</span><div className="usage-track"><i style={{ width: `${Math.min(100, Math.max(0, Number(svc.used_percent || 0)))}%` }} /></div></div></td><td>{shortDate(svc.expires_at)}</td><td>{svc.server_name || '-'}</td><td><span className={`badge ${svc.is_active ? 'green' : 'red'}`}>{svc.is_active ? 'Active' : (svc.disabled_reason || 'Inactive')}</span></td></tr>) : <tr><td colSpan={9}><EmptyInline /></td></tr>}</tbody></table></div>
    </>}
  </section>;
}

function ConnectionSection({ reloadKey, setAuthRequired, show }: any) {
  const { data, loading, error, setData } = useApi<ConnectionApi>('/admin/api/v2/connection', reloadKey, setAuthRequired);
  const [mode, setMode] = useState<ConnectionMode>('direct');
  const [proxy, setProxy] = useState({ scheme: 'socks5', host: '', port: '1080', username: '', password: '' });
  const [v2Uri, setV2Uri] = useState('');
  const [mikrotik, setMikrotik] = useState({ host: '', port: '1080', username: '', password: '' });
  const [busy, setBusy] = useState<'test' | 'save' | ''>('');

  useEffect(() => {
    if (!data) return;
    setMode(data.mode || 'direct');
    setProxy((current) => ({
      ...current,
      scheme: data.proxy?.scheme || 'socks5',
      host: data.proxy?.host || '',
      port: String(data.proxy?.port || '1080'),
      username: data.proxy?.username || '',
      password: '',
    }));
    setMikrotik((current) => ({
      ...current,
      host: data.mikrotik?.host || '',
      port: String(data.mikrotik?.port || '1080'),
      username: data.mikrotik?.username || '',
      password: '',
    }));
    setV2Uri('');
  }, [data?.revision]);

  if (loading) return <SkeletonGrid />;
  if (error || !data) return <EmptyState message={error || 'Connection settings could not be loaded.'} />;

  const payload = () => ({
    mode,
    proxy_scheme: proxy.scheme,
    proxy_host: proxy.host,
    proxy_port: proxy.port,
    proxy_username: proxy.username,
    proxy_password: proxy.password,
    v2_uri: v2Uri,
    mikrotik_host: mikrotik.host,
    mikrotik_port: mikrotik.port,
    mikrotik_username: mikrotik.username,
    mikrotik_password: mikrotik.password,
  });

  async function refreshStatus() {
    try {
      const next = await fetchJson<ConnectionApi>('/admin/api/v2/connection');
      setData(next);
    } catch (err) {
      if ((err as Error)?.message === 'AUTH_REQUIRED') setAuthRequired(true);
    }
  }

  async function testConnection() {
    setBusy('test');
    try {
      const result: any = await submitForm('/admin/api/v2/connection/test', payload());
      show(result?.message || 'Telegram connection test passed.', true);
      await refreshStatus();
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      if (message === 'AUTH_REQUIRED') setAuthRequired(true);
      else show(message || 'Telegram connection test failed.', false);
      await refreshStatus();
    } finally {
      setBusy('');
    }
  }

  async function saveConnection() {
    setBusy('save');
    try {
      const result: any = await submitForm('/admin/api/v2/connection/save', payload());
      show(result?.message || 'Connection settings saved. The Telegram bot is reloading automatically.', true);
      setProxy((current) => ({ ...current, password: '' }));
      setMikrotik((current) => ({ ...current, password: '' }));
      setV2Uri('');
      if (result?.ok) setData(result as ConnectionApi);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      if (message === 'AUTH_REQUIRED') setAuthRequired(true);
      else show(message || 'Connection settings could not be saved.', false);
    } finally {
      setBusy('');
    }
  }

  const lastStatus = String(data.last_test?.status || '').toLowerCase();
  const statusText = lastStatus === 'ok' ? 'Connected' : lastStatus === 'failed' ? 'Failed' : 'Not tested';
  const modeCards: { key: ConnectionMode; title: string; description: string; note: string; icon: any }[] = [
    { key: 'direct', title: 'Direct', description: 'Use the server network directly for Telegram.', note: 'No tunnel', icon: Globe2 },
    { key: 'proxy', title: 'Proxy', description: 'Connect through HTTP, SOCKS4 or SOCKS5.', note: 'HTTP / SOCKS', icon: Waypoints },
    { key: 'v2ray', title: 'V2 / Xray', description: 'Use a VLESS, VMess, Trojan or Shadowsocks share link.', note: 'Encrypted tunnel', icon: Network },
    { key: 'mikrotik', title: 'MikroTik SOCKS', description: 'Route Telegram through a MikroTik SOCKS5 gateway.', note: 'Router gateway', icon: Router },
  ];
  const methodArt: Record<ConnectionMode,Artwork> = {direct:'globe',proxy:'servers',v2ray:'shield',mikrotik:'router'};
  const selectedMode = modeCards.find((item) => item.key === mode) || modeCards[0];
  const activeMode = modeCards.find((item) => item.key === data.mode) || modeCards[0];
  const SelectedModeIcon = selectedMode.icon;
  const selectedEndpoint = mode === 'direct'
    ? 'Server network'
    : mode === 'proxy'
      ? (proxy.host ? `${proxy.host}:${proxy.port || '—'}` : 'Not configured')
      : mode === 'mikrotik'
        ? (mikrotik.host ? `${mikrotik.host}:${mikrotik.port || '—'}` : 'Not configured')
        : (data.v2ray?.uri_preview || (data.v2ray?.uri_configured ? 'Configured share link' : 'Not configured'));
  const selectedCredentials = mode === 'direct'
    ? 'Not required'
    : mode === 'v2ray'
      ? (data.v2ray?.uri_configured || v2Uri ? 'Encrypted share link' : 'Not configured')
      : mode === 'proxy'
        ? (proxy.username || data.proxy?.password_configured ? 'Configured' : 'Optional')
        : (mikrotik.username || data.mikrotik?.password_configured ? 'Configured' : 'Optional');

  return <div className="connection-page">
    <div className="connection-hero panel-card">
      <div className="connection-hero-copy">
        <span className="eyebrow"><Wifi size={15} /> Telegram Gateway</span>
        <h2>Telegram Connection</h2>
        <p>Choose how D Bot reaches Telegram when the bot server has restricted or filtered outbound access.</p>
        <div className="connection-stepper" aria-label="Connection setup steps">
          <span className="done"><b>1</b><i>Choose route</i></span>
          <span><b>2</b><i>Configure</i></span>
          <span><b>3</b><i>Test & Apply</i></span>
        </div>
      </div>
      <div className={`connection-health ${lastStatus === 'ok' ? 'good' : lastStatus === 'failed' ? 'bad' : ''}`}>
        <div className="connection-health-ring"><Activity size={19} /><span className="connection-health-dot" /></div>
        <div><small>Last test</small><strong>{statusText}</strong><em>{activeMode.title}</em></div>
        {data.last_test?.latency_ms ? <b>{data.last_test.latency_ms} ms</b> : <b>—</b>}
      </div>
    </div>

    <div className="connection-route-map panel-card" aria-label="Telegram route preview">
      <div className="connection-route-node">
        <span className="connection-route-icon"><PanelIcon name="bot"><Server size={21} /></PanelIcon></span>
        <div><small>Traffic Source</small><strong>D Bot Server</strong><em>Application traffic</em></div>
      </div>
      <div className="connection-route-line"><span /><ArrowRight size={18} /></div>
      <div className="connection-route-node gateway active">
        <span className="connection-route-icon"><PanelIcon name={methodArt[mode]}><SelectedModeIcon size={21} /></PanelIcon></span>
        <div><small>Selected gateway</small><strong>{selectedMode.title}</strong><em>{selectedMode.note}</em></div>
      </div>
      <div className="connection-route-line"><span /><ArrowRight size={18} /></div>
      <div className="connection-route-node telegram">
        <span className="connection-route-icon"><PanelIcon name="telegram"><Send size={21} /></PanelIcon></span>
        <div><small>Destination</small><strong>Telegram API</strong><em>Bot polling & messages</em></div>
      </div>
    </div>

    <div className="connection-section-head">
      <div><span className="connection-section-kicker">Step 1</span><h3>Choose connection method</h3><p>Select the route that should carry Telegram traffic.</p></div>
      <span className="connection-current-chip"><Zap size={14} /> Active: {activeMode.title}</span>
    </div>

    <div className="connection-mode-grid" role="radiogroup" aria-label="Connection Mode">
      {modeCards.map((item) => {
        const Icon = item.icon;
        const selected = mode === item.key;
        const active = data.mode === item.key;
        return <button
          key={item.key}
          type="button"
          role="radio"
          aria-checked={selected}
          className={`connection-mode-card ${selected ? 'active' : ''}`}
          onClick={() => setMode(item.key)}
        >
          <span className="connection-mode-top">
            <span className="connection-mode-icon"><PanelIcon name={methodArt[item.key]}><Icon size={23} /></PanelIcon></span>
            <span className="connection-mode-badges">{active ? <em>Active</em> : null}<span className="connection-mode-radio" /></span>
          </span>
          <strong>{item.title}</strong>
          <small>{item.description}</small>
          <span className="connection-mode-note">{item.note}</span>
        </button>;
      })}
    </div>

    <div className="connection-layout">
      <section className="panel-card connection-config-card">
        <div className="panel-headline connection-panel-headline">
          <div className="connection-panel-title"><span className="connection-panel-icon"><SelectedModeIcon size={20} /></span><div><span className="connection-section-kicker">Step 2</span><h3>Connection Settings</h3><p>Only the Telegram bot traffic is routed through this connection.</p></div></div>
          <span className="badge purple">{selectedMode.title}</span>
        </div>

        <div className="connection-scope-banner">
          <span className="connection-scope-icon"><ShieldCheck size={22} /></span>
          <div className="connection-scope-copy"><strong>Telegram-only route</strong><p>Bot polling, messages and Telegram API requests use this gateway. Other server traffic stays untouched.</p></div>
          <div className="connection-scope-pills"><span>Bot API</span><span>Polling</span><span>Messages</span></div>
        </div>

        <div className="connection-profile-card">
          <div className="connection-profile-main">
            <span className="connection-profile-icon"><SelectedModeIcon size={24} /></span>
            <div><small>Gateway profile</small><strong>{selectedMode.title}</strong><p>{selectedMode.description}</p></div>
          </div>
          <div className="connection-profile-facts">
            <div><span><Waypoints size={15} /></span><small>Route type</small><strong>{selectedMode.note}</strong></div>
            <div><span><Globe2 size={15} /></span><small>Endpoint</small><strong>{selectedEndpoint}</strong></div>
            <div><span><KeyRound size={15} /></span><small>Credentials</small><strong>{selectedCredentials}</strong></div>
          </div>
        </div>

        {mode === 'direct' && <div className="connection-empty-mode">
          <span className="connection-empty-visual"><Globe2 size={31} /></span>
          <div><strong>No gateway required</strong><p>D Bot will use the server&apos;s default internet connection.</p></div>
          <span className="badge green"><CheckCircle2 size={13} /> Ready</span>
        </div>}

        {mode === 'proxy' && <div className="connection-graphical-form">
          <div className="connection-form-group endpoint-group">
            <div className="connection-form-group-head"><span><Waypoints size={18} /></span><div><strong>Gateway Endpoint</strong><p>Set where D Bot should connect and which protocol it should use.</p></div></div>
            <div className="connection-protocol-card">
              <div className="connection-protocol-card-head"><span className="connection-field-icon"><Network size={18} /></span><div><strong>Proxy Protocol</strong><small>Choose the proxy protocol exposed by your gateway.</small></div></div>
              <div className="connection-protocol-picker" role="group" aria-label="Proxy Protocol">
                {(['socks5', 'socks4', 'http'] as const).map((protocol) => <button key={protocol} type="button" className={proxy.scheme === protocol ? 'active' : ''} onClick={() => setProxy({ ...proxy, scheme: protocol })}><span className="connection-protocol-dot" />{protocol === 'socks5' ? 'SOCKS5' : protocol === 'socks4' ? 'SOCKS4' : 'HTTP'}</button>)}
              </div>
            </div>
            <div className="connection-visual-form-grid endpoint-fields">
              <label className="connection-field-tile"><span className="connection-field-icon"><Server size={17} /></span><span className="connection-field-body"><span className="connection-field-label-row"><span className="connection-field-label">Proxy Port</span><small>Port</small></span><input inputMode="numeric" value={proxy.port} onChange={(e) => setProxy({ ...proxy, port: e.target.value })} placeholder="1080" /></span></label>
              <label className="connection-field-tile full host-field"><span className="connection-field-icon"><Globe2 size={17} /></span><span className="connection-field-body"><span className="connection-field-label-row"><span className="connection-field-label">Proxy Host</span><small>Endpoint</small></span><input value={proxy.host} onChange={(e) => setProxy({ ...proxy, host: e.target.value })} placeholder="proxy.example.com or 1.2.3.4" /><small>Domain or public IP reachable from this server.</small></span></label>
            </div>
            <div className="connection-endpoint-preview"><span><Wifi size={15} /></span><small>Endpoint Preview</small><strong>{proxy.host ? `${proxy.scheme}://${proxy.host}:${proxy.port || '—'}` : 'Waiting for gateway address'}</strong></div>
          </div>
          <div className="connection-form-group auth-group">
            <div className="connection-form-group-head"><span><KeyRound size={18} /></span><div><strong>Authentication</strong><p>Optional credentials are encrypted when saved.</p></div></div>
            <div className="connection-visual-form-grid auth-fields">
              <label className="connection-field-tile credential-field"><span className="connection-field-icon"><UserCog size={17} /></span><span className="connection-field-body"><span className="connection-field-label-row"><span className="connection-field-label">Proxy Username</span><small>Optional</small></span><input value={proxy.username} onChange={(e) => setProxy({ ...proxy, username: e.target.value })} placeholder="Optional" /></span></label>
              <label className="connection-field-tile credential-field"><span className="connection-field-icon"><KeyRound size={17} /></span><span className="connection-field-body"><span className="connection-field-label-row"><span className="connection-field-label">Proxy Password</span><small>{data.proxy?.password_configured ? 'Configured' : 'Optional'}</small></span><input type="password" value={proxy.password} onChange={(e) => setProxy({ ...proxy, password: e.target.value })} placeholder={data.proxy?.password_configured ? 'Configured — leave empty to keep current' : 'Optional'} /></span></label>
            </div>
            <div className="connection-credential-security"><ShieldCheck size={16} /><span><strong>Encrypted credentials</strong><small>Secrets are stored encrypted and are never returned to the browser after saving.</small></span></div>
          </div>
        </div>}

        {mode === 'v2ray' && <div className="connection-v2-block connection-v2-graphical">
          <div className="connection-v2-header"><span className="connection-panel-icon"><Network size={20} /></span><div><strong>Paste one share link</strong><p>D Bot will build the local Xray route automatically.</p></div></div>
          <label className="connection-share-link-card"><span className="connection-share-link-icon"><Network size={22} /></span><span className="connection-field-body"><span className="connection-field-label">V2 Share Link</span><textarea rows={6} value={v2Uri} onChange={(e) => setV2Uri(e.target.value)} placeholder={data.v2ray?.uri_configured ? 'Configured — paste a new link only to replace it' : 'vless://…  vmess://…  trojan://…  ss://…'} /></span></label>
          <div className="connection-protocol-strip"><span>VLESS</span><span>VMess</span><span>Trojan</span><span>Shadowsocks</span></div>
          <div className="connection-note-grid">
            <div><small>Supported protocols</small><strong>VLESS · VMess · Trojan · Shadowsocks</strong></div>
            <div><small>Saved protocol</small><strong>{data.v2ray?.protocol || 'Not configured'}</strong></div>
            <div><small>Xray runtime</small><strong>{data.v2ray?.xray_available ? 'Available' : 'Not installed in image'}</strong></div>
          </div>
          {data.v2ray?.uri_configured ? <p className="connection-secret-note"><ShieldCheck size={16} /> Saved V2 link is configured and encrypted. {data.v2ray.uri_preview ? `Preview: ${data.v2ray.uri_preview}` : ''}</p> : null}
          <InfoButton title="Connection"><p className="muted">Common TCP/RAW, WebSocket, gRPC, XHTTP/HTTPUpgrade transports plus TLS and REALITY share-link parameters are handled by the local Xray gateway.</p></InfoButton>
        </div>}

        {mode === 'mikrotik' && <div className="connection-graphical-form">
          <div className="connection-form-group endpoint-group mikrotik-endpoint-group">
            <div className="connection-form-group-head"><span><Router size={18} /></span><div><strong>Gateway Endpoint</strong><p>Enter the MikroTik SOCKS gateway reachable from the D Bot server.</p></div></div>
            <div className="connection-visual-form-grid endpoint-fields">
              <label className="connection-field-tile full host-field"><span className="connection-field-icon"><Globe2 size={17} /></span><span className="connection-field-body"><span className="connection-field-label-row"><span className="connection-field-label">MikroTik Host / IP</span><small>Endpoint</small></span><input value={mikrotik.host} onChange={(e) => setMikrotik({ ...mikrotik, host: e.target.value })} placeholder="192.0.2.10 or router.example.com" /><small>Router address reachable from the D Bot server.</small></span></label>
              <label className="connection-field-tile"><span className="connection-field-icon"><Server size={17} /></span><span className="connection-field-body"><span className="connection-field-label-row"><span className="connection-field-label">SOCKS Port</span><small>Port</small></span><input inputMode="numeric" value={mikrotik.port} onChange={(e) => setMikrotik({ ...mikrotik, port: e.target.value })} placeholder="1080" /></span></label>
            </div>
            <div className="connection-endpoint-preview"><span><Router size={15} /></span><small>Endpoint Preview</small><strong>{mikrotik.host ? `socks5://${mikrotik.host}:${mikrotik.port || '—'}` : 'Waiting for gateway address'}</strong></div>
          </div>
          <div className="connection-form-group auth-group">
            <div className="connection-form-group-head"><span><KeyRound size={18} /></span><div><strong>Authentication</strong><p>Optional credentials are encrypted when saved.</p></div></div>
            <div className="connection-visual-form-grid auth-fields">
              <label className="connection-field-tile credential-field"><span className="connection-field-icon"><UserCog size={17} /></span><span className="connection-field-body"><span className="connection-field-label-row"><span className="connection-field-label">SOCKS Username</span><small>Optional</small></span><input value={mikrotik.username} onChange={(e) => setMikrotik({ ...mikrotik, username: e.target.value })} placeholder="Optional" /></span></label>
              <label className="connection-field-tile credential-field"><span className="connection-field-icon"><KeyRound size={17} /></span><span className="connection-field-body"><span className="connection-field-label-row"><span className="connection-field-label">SOCKS Password</span><small>{data.mikrotik?.password_configured ? 'Configured' : 'Optional'}</small></span><input type="password" value={mikrotik.password} onChange={(e) => setMikrotik({ ...mikrotik, password: e.target.value })} placeholder={data.mikrotik?.password_configured ? 'Configured — leave empty to keep current' : 'Optional'} /></span></label>
            </div>
            <div className="connection-credential-security"><ShieldCheck size={16} /><span><strong>Encrypted credentials</strong><small>Secrets are stored encrypted and are never returned to the browser after saving.</small></span></div>
            <p className="connection-secret-note"><ShieldCheck size={16} /> RouterOS SOCKS/SOCKS5 must be enabled and reachable from the D Bot server. Restrict access to the bot server IP whenever possible.</p>
          </div>
        </div>}

        <div className="connection-action-panel">
          <div><span className="connection-section-kicker">Step 3</span><strong>Test before applying</strong><p>Verify Telegram reachability, then save the selected route.</p></div>
          <div className="connection-actions">
            <button className="btn" type="button" disabled={Boolean(busy)} onClick={testConnection}>{busy === 'test' ? <RefreshCw size={16} className="spin" /> : <Activity size={16} />} {busy === 'test' ? 'Testing…' : 'Test Telegram Connection'}</button>
            <button className="btn primary" type="button" disabled={Boolean(busy)} onClick={saveConnection}>{busy === 'save' ? <RefreshCw size={16} className="spin" /> : <Save size={16} />} {busy === 'save' ? 'Saving…' : 'Save & Apply'}</button>
          </div>
        </div>
      </section>

      <aside className="panel-card connection-status-card">
        <div className="connection-status-visual">
          <div className={`connection-status-orb ${lastStatus === 'ok' ? 'good' : lastStatus === 'failed' ? 'bad' : ''}`}><Wifi size={26} /></div>
          <div><span>Connection Status</span><strong>{statusText}</strong><small>{activeMode.title}</small></div>
        </div>
        <div className="connection-mini-stats">
          <div><Activity size={16} /><span><small>Latency</small><strong>{data.last_test?.latency_ms ? `${data.last_test.latency_ms} ms` : '—'}</strong></span></div>
          <div><Zap size={16} /><span><small>Applied mode</small><strong>{activeMode.title}</strong></span></div>
        </div>
        <dl>
          <div><dt>Last test</dt><dd><span className={`badge ${lastStatus === 'ok' ? 'green' : lastStatus === 'failed' ? 'red' : 'yellow'}`}>{statusText}</span></dd></div>
          <div><dt>Last test time</dt><dd>{data.last_test?.at ? shortDate(data.last_test.at) : '-'}</dd></div>
          <div><dt>Revision</dt><dd>{data.revision || '-'}</dd></div>
        </dl>
        {data.last_test?.message ? <div className={`connection-test-message ${lastStatus === 'failed' ? 'bad' : ''}`}>{data.last_test.message}</div> : null}
        <div className="connection-security"><ShieldCheck size={20} /><div><strong>Secrets stay protected</strong><p>Saved passwords and V2 links are encrypted in the database and are never returned to the browser.</p></div></div>
      </aside>
    </div>
  </div>;
}


function SettingsSection({ reloadKey, setAuthRequired, openModal, show, features, featuresError }: any) {
  const {s, language, failure} = useSettingsLanguage();
  const modern=useContext(ModernPanel);
  const [view,setView]=useState(-1);
  const [appliedLogin, setAppliedLogin] = useState('');
  const { data, loading, error } = useApi<ApiList<SettingItem> & { web_session_timeout: WebSessionTimeout }>('/admin/api/v2/settings', reloadKey, setAuthRequired);
  if (loading) return <SkeletonGrid />;
  if (error || !data) return <EmptyState message={s('Settings could not be loaded.', 'تنظیمات بارگذاری نشد.')} />;
  const map = Object.fromEntries(data.items.map((s) => [s.key, s.value]));
  const activeUrl = appliedLogin || map.web_login_url;
  const domain = appliedLogin ? new URL(appliedLogin).hostname : String(map.web_domain || '');
  const baseUrl = domain ? (activeUrl?.match(/^https?:\/\/[^/]+/)?.[0] || `https://${domain}`) : s('Not configured','تنظیم نشده');
  const loginUrl = activeUrl || (domain ? `${baseUrl}/${map.web_path || 'dbot'}/login` : '-');

  const entries: [Artwork,string,string][] = [
    ['layers',s('Modules','ماژول‌ها'),s('Manage available features','امکانات فعال پنل')],
    ['bot',s('Reseller panel sales','فروش پنل نمایندگی'),s('Button visibility','نمایش دکمهٔ فروش در ربات')],
    ['globe',s('Website & SSL','وب‌سایت و SSL'),s('Domain, sign-in and password','دامنه، ورود و رمز عبور')],
    ['shield',s('Session','نشست مدیر'),s('Session timeout','مدت اعتبار نشست')],
    ['key',s('Access','قوانین دسترسی'),s('Configure access rules','مدیریت دسترسی‌ها')],
    ['package',s('Tutorials','آموزش‌ها'),s('Manage tutorials','مدیریت راهنماها')],
  ];
  return <div className="section-grid settings-grid" data-no-i18n="true" dir={language === 'fa' ? 'rtl' : 'ltr'}>
    {modern && (view===-1 ?
      <div className="db-settings-menu">
        {entries.map(([art,name,detail],i)=>i===3&&!data.web_session_timeout?null:
          <button type="button" className="card" key={art} onClick={()=>setView(i)}>
            <Crystal name={art}/><span><b>{name}</b><small>{detail}</small></span><ChevronDown size={18}/>
          </button>)}
      </div> :
      <div className="db-settings-bar"><button type="button" className="btn" onClick={()=>setView(-1)}>
        {language==='fa'?<ChevronsRight size={16}/>:<ChevronsLeft size={16}/>}{s('All settings','همهٔ تنظیمات')}</button>
        <h2>{entries[view][1]}</h2></div>)}
    <div className="db-contents" hidden={modern&&view!==0}>
    <ModuleSettings features={features} loadError={featuresError} />
    </div>
    <div className="db-contents" hidden={modern&&view!==1}>
    <BotHomeSettings map={map} show={show} setAuthRequired={setAuthRequired} section="panel" />

    </div>
    <div className="db-contents" hidden={modern&&view!==2}>
    <EntityCard
      title={s('Website & SSL','وب‌سایت و SSL')}
      icon={<Home />}
      badge={domain ? s('Configured','تنظیم شده') : s('Not configured','تنظیم نشده')}
      badgeClass={domain ? 'green' : 'yellow'}
      kvs={[
        [s('Website','وب‌سایت'), baseUrl],
        [s('Web path','مسیر وب'), `/${map.web_path || 'dbot'}`],
        [s('Login URL','لینک ورود'), loginUrl],
        [s('Admin panel','پنل مدیریت'), domain ? `${baseUrl}/${map.web_path || 'dbot'}/admin` : '-'],
        [s('Username','نام کاربری'), map.web_admin_username || '-'],
        [s('Password','رمز عبور'), map.web_password_configured === '1' ? s('Configured','تنظیم شده') : s('Not configured','تنظیم نشده')],
      ]}
      actions={<button className="btn primary" onClick={() => openModal(settingsWebsiteForm(map,language))}><KeyRound size={16} />{s('Edit website settings','ویرایش تنظیمات وب‌سایت')}</button>}
    />
    <WebsiteDomain domain={domain} setAuthRequired={setAuthRequired} onApplied={setAppliedLogin} />
    </div>
    <div className="db-contents" hidden={modern&&view!==3}>
    {data.web_session_timeout && <SessionTimeoutSettings config={data.web_session_timeout} show={show} setAuthRequired={setAuthRequired} />}
    </div>
    <div className="db-contents" hidden={modern&&view!==4}>
    <AccessRuleCards map={map} show={show} setAuthRequired={setAuthRequired} />
    </div>
    <div className="db-contents" hidden={modern&&view!==5}>
    <TutorialSettings show={show} setAuthRequired={setAuthRequired} />

    </div>
    <div className="db-contents" hidden={modern&&view!==-1}>
    <section className="card factory-reset-card">
      <div className="panel-head factory-reset-head">
        <div className="factory-reset-title">
          <span className="factory-reset-icon" aria-hidden="true"><Trash2 size={17} /></span>
          <div>
            <h2>{s('Factory reset','بازنشانی کارخانه')}</h2>
            <p className="muted">{s('Erase local D Bot data and return to first-run setup.','داده‌های محلی ربات را پاک کنید و به راه‌اندازی اولیه برگردید.')}</p>
          </div>
        </div>
        <span className="badge red">{s('Danger zone','بخش حساس')}</span>
      </div>
      <div className="factory-reset-row">
        <div className="factory-reset-copy">
          <h3>{s('Reset this installation','بازنشانی این نصب')}</h3>
          <p className="muted">{s('Removes plans, users, services, servers, settings, reports, backup configuration and customizations. External panel users are not modified.','پلن‌ها، کاربران، سرویس‌ها، سرورها، تنظیمات، گزارش‌ها، تنظیمات پشتیبان‌گیری و شخصی‌سازی‌ها حذف می‌شوند. کاربران پنل‌های خارجی تغییر نمی‌کنند.')}</p>
        </div>
        <button className="btn danger factory-reset-btn" type="button" onClick={async () => {
        if (!await confirmAction(s('Factory reset permanently erases all local bot data and settings. Continue?','بازنشانی کارخانه همه داده‌ها و تنظیمات محلی ربات را برای همیشه پاک می‌کند. ادامه می‌دهید؟'))) return;
        let typed:string=''; await confirmAction(s('Type FACTORY RESET to confirm:','برای تأیید، عبارت FACTORY RESET را وارد کنید:'),{phrase:'FACTORY RESET',capture:v=>{typed=v}});
        if (typed !== 'FACTORY RESET') { show?.(s('Reset cancelled. The confirmation text did not match.','بازنشانی لغو شد؛ عبارت تأیید مطابقت نداشت.'), false); return; }
        try {
          const result: any = await submitForm('/admin/settings/factory-reset', { confirm: 'FACTORY RESET' });
          show?.(s('Factory reset completed.','بازنشانی کارخانه انجام شد.'), true);
          window.setTimeout(() => { window.location.href = result?.redirect || publicWebPath('/setup'); }, 700);
        } catch (err) {
          const msg = err instanceof Error ? err.message : String(err);
          if (msg === 'AUTH_REQUIRED') setAuthRequired(true);
          show?.(failure(err), false);
        }
      }}><Trash2 size={16} />{s('Factory reset','بازنشانی کارخانه')}</button></div>
    </section>
    </div>
  </div>;
}


function BackupSection({ reloadKey, setAuthRequired, show }: any) {
  const modern=useContext(ModernPanel);
  const fa=useUiLanguage().language==='fa';
  const [view,setView]=useState(0);
  const { data, loading, error, setData } = useApi<BackupSettings>('/admin/api/v2/backup/settings', reloadKey, setAuthRequired);
  const [form, setForm] = useState<BackupFormState>({ destination: 'channel', sender_mode: 'current', secondary_bot_token: '', chat_id: '', interval_minutes: '1440', include_database: '1', include_files: '1' });
  const [test, setTest] = useState<BackupTestState>({ status: 'idle', message: '' });
  const [restoreFile, setRestoreFile] = useState<File | null>(null);
  const [recoveryKey, setRecoveryKey] = useState('');
  const [keyRequired, setKeyRequired] = useState(false);
  const [keyBundle, setKeyBundle] = useState<File|null>(null);
  const [restorePassword, setRestorePassword] = useState('');
  const [passwordRequired, setPasswordRequired] = useState(false);
  const [legacySecret, setLegacySecret] = useState('');
  const [legacySecretKind, setLegacySecretKind] = useState<'auto' | 'fernet' | 'bot_token'>('auto');
  const [legacySecretRequired, setLegacySecretRequired] = useState(false);
  const [busy, setBusy] = useState('');

  useEffect(() => {
    if (!data?.settings) return;
    setForm({
      destination: data.settings.backup_destination || 'channel',
      sender_mode: data.settings.backup_sender_mode || 'current',
      secondary_bot_token: '',
      chat_id: data.settings.backup_chat_id || '',
      interval_minutes: data.settings.backup_interval_minutes || '1440',
      include_database: data.settings.backup_include_database || '1',
      include_files: data.settings.backup_include_files || '1'
    });
    if (data.status?.last_test_status) setTest({ status: data.status.last_test_status === 'ok' ? 'ok' : 'bad', message: data.status.last_test_message || '', adminOk: data.status.admin_ok });
  }, [data]);

  function setField(name: keyof BackupFormState, value: string) { setForm((prev) => ({ ...prev, [name]: value })); }

  async function saveSettings() {
    setBusy('save');
    try {
      await submitForm('/admin/backup/save', form);
      show('Backup settings saved', true);
      const fresh = await fetchJson<BackupSettings>('/admin/api/v2/backup/settings');
      setData(fresh);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg === 'AUTH_REQUIRED') setAuthRequired(true);
      show(msg === 'AUTH_REQUIRED' ? 'Please login again' : msg, false);
    } finally { setBusy(''); }
  }

  async function testDestination() {
    setBusy('test');
    try {
      const res: any = await submitForm('/admin/backup/test', form);
      setTest({ status: res.ok === false ? 'bad' : 'ok', message: res.message || 'Fresh test message sent', adminOk: res.ok !== false });
      show(res.message || 'Fresh test message sent', res.ok !== false);
      const fresh = await fetchJson<BackupSettings>('/admin/api/v2/backup/settings');
      setData(fresh);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setTest({ status: 'bad', message: msg });
      show(msg, false);
    } finally { setBusy(''); }
  }

  async function runBackup() {
    setBusy('backup');
    try {
      await getAction('/admin/backup/run');
      show('Manual backup created and sent', true);
      const fresh = await fetchJson<BackupSettings>('/admin/api/v2/backup/settings');
      setData(fresh);
    } catch (err) { show(err instanceof Error ? err.message : String(err), false); } finally { setBusy(''); }
  }

  async function sendSalesReportNow() {
    setBusy('sales-report');
    try {
      const result: any = await submitForm('/admin/reports/monthly-sales/run', {});
      show(result?.message || '30-day sales PDF report sent', true);
      const fresh = await fetchJson<BackupSettings>('/admin/api/v2/backup/settings');
      setData(fresh);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg === 'AUTH_REQUIRED') setAuthRequired(true);
      show(msg === 'AUTH_REQUIRED' ? 'Please login again' : msg, false);
    } finally { setBusy(''); }
  }

  async function restoreBackup() {
    if (!restoreFile) { show('Choose a D BOT backup file first', false); return; }
    if (passwordRequired && !restorePassword) { show('Enter the original AES password first', false); return; }
    if (keyRequired && !recoveryKey.trim() && !keyBundle) { show('Enter the original recovery key first', false); return; }
    if (legacySecretRequired && !legacySecret.trim()) { show('Enter the old source FERNET_KEY or old bot token first', false); return; }
    if (!await confirmAction('Restore and fully synchronize this backup? Current database data on this installation will be replaced.')) return;
    setBusy('restore');
    try {
      const fd = new FormData();
      fd.append('file', restoreFile);
      if (keyBundle) fd.append('recovery_key', await keyBundle.text());
      else if (recoveryKey.trim()) fd.append('recovery_key', recoveryKey.trim());
      if (restorePassword) fd.append('aes_password', restorePassword);
      if (legacySecret.trim()) {
        fd.append('legacy_secret', legacySecret.trim());
        fd.append('legacy_secret_kind', legacySecretKind);
      }
      const res = await fetch(publicWebPath('/admin/backup/restore'), { method: 'POST', body: fd, credentials: 'include', headers: adminCsrfHeaders() });
      const json = await res.json().catch(() => null);
      if (!res.ok || !json?.ok) {
        if (json?.code === 'backup_password_required') setPasswordRequired(true);
        if (json?.code === 'backup_key_required') setKeyRequired(true);
        if (json?.code === 'legacy_secret_required' || json?.code === 'legacy_secret_invalid') setLegacySecretRequired(true);
        throw new Error(errorMessage(json, 'Restore failed'));
      }
      show(json.message || 'Backup restored', true);
      setRestoreFile(null);
      setRecoveryKey('');
      setKeyRequired(false);
      setPasswordRequired(false);setRestorePassword('');setKeyBundle(null);
      setLegacySecret('');
      setLegacySecretRequired(false);
    } catch (err) { show(err instanceof Error ? err.message : String(err), false); } finally { setBusy(''); }
  }

  if (loading) return <SkeletonGrid />;
  if (error || !data) return <EmptyState message={error || 'Backup settings could not be loaded.'} />;
  const status = data.status || { configured: false };
  const secondaryConfigured = data.settings.backup_secondary_bot_configured === '1';
  const secondaryUsername = data.settings.backup_secondary_bot_username || '';
  const destinationLabel = form.destination === 'channel' ? 'Telegram Channel' : form.destination === 'group' ? 'Telegram Group' : 'Owner / Backup Bot DM';
  const senderLabel = form.sender_mode === 'secondary' ? (secondaryUsername ? `Secondary bot @${secondaryUsername}` : 'Secondary backup bot') : 'Current D BOT';
  const intervalLabel = ({ '60': 'Every 1 hour', '180': 'Every 3 hours', '360': 'Every 6 hours', '720': 'Every 12 hours', '1440': 'Every 24 hours', '10080': 'Every 7 days' } as Record<string, string>)[form.interval_minutes] || `${form.interval_minutes} min`;

  return <div className="section-grid backup-grid" data-view={modern?view:undefined}>
    {modern && <SectionTabs label={fa?'بکاپ و بازیابی':'Backup & Restore'} selected={view} onSelect={setView}
      items={fa?['ارسال بکاپ','گزارش‌ها','حفاظت بکاپ','بازیابی','گزارش خطا']:['Delivery','Reports','Protection','Restore','Error reporting']}/>}
    <section className="card backup-settings-card">
      <div className="panel-head"><h2 className="row-left"><PanelIcon name="cloud"/>Backup Delivery</h2><span className={`badge ${status.configured ? 'green' : 'yellow'}`}>{status.configured ? 'Configured' : 'Not configured'}</span></div>
      <div className="form-grid compact-form">
        <label className="form-field"><span>Sender bot</span><select value={form.sender_mode} onChange={(e) => setField('sender_mode', e.target.value)}><option value="current">Current D BOT</option><option value="secondary">Secondary backup bot</option></select></label>
        <label className="form-field"><span>Backup cycle</span><select value={form.interval_minutes} onChange={(e) => setField('interval_minutes', e.target.value)}><option value="60">Every 1 hour</option><option value="180">Every 3 hours</option><option value="360">Every 6 hours</option><option value="720">Every 12 hours</option><option value="1440">Every 24 hours</option><option value="10080">Every 7 days</option></select></label>
        {form.sender_mode === 'secondary' && <label className="form-field full"><span>Secondary bot token</span><input type="password" autoComplete="off" value={form.secondary_bot_token} onChange={(e) => setField('secondary_bot_token', e.target.value)} placeholder={secondaryConfigured ? 'Configured — leave empty to keep current token' : 'Enter token from @BotFather'} /><small>{secondaryConfigured ? `Secondary bot is configured${secondaryUsername ? ` as @${secondaryUsername}` : ''}. Enter a token only when you want to replace it.` : 'After saving the token, the second bot starts automatically and exposes backup controls to owner IDs only.'}</small></label>}
        <label className="form-field"><span>Send backup to</span><select value={form.destination} onChange={(e) => setField('destination', e.target.value)}><option value="channel">Channel</option><option value="group">Group</option><option value="bot">Owner / bot chat</option></select></label>
        {form.destination === 'bot' && <label className="form-field"><span>Owner chat ID</span><input value={form.chat_id} onChange={(e) => setField('chat_id', e.target.value)} placeholder="Leave empty to use first OWNER_ID" /></label>}
        {form.destination === 'channel' && <label className="form-field full"><span>Channel address</span><input value={form.chat_id} onChange={(e) => setField('chat_id', e.target.value)} placeholder="@channel, -100..., or https://t.me/c/.../post" /><small>The selected sender bot must already be added to this channel as Administrator with Send/Post Messages enabled. Every Test click sends a new message.</small></label>}
        {form.destination === 'group' && <label className="form-field full"><span>Group address</span><input value={form.chat_id} onChange={(e) => setField('chat_id', e.target.value)} placeholder="@group, -100..., or https://t.me/c/.../message" /><small>The selected sender bot must be an Administrator in the group and able to send messages. Every Test click sends a new message.</small></label>}
        <label className="form-field"><span>Database backup</span><select value={form.include_database} onChange={(e) => setField('include_database', e.target.value)}><option value="1">Enabled</option><option value="0">Disabled</option></select></label>
        <label className="form-field"><span>Files backup</span><select value={form.include_files} onChange={(e) => setField('include_files', e.target.value)}><option value="1">Enabled</option><option value="0">Disabled</option></select></label>
      </div>
      <div className="card-actions"><button className="btn primary" disabled={busy === 'save'} onClick={saveSettings}><Save size={16} /> Save</button><button className="btn success" disabled={busy === 'test'} onClick={testDestination}><CheckCircle2 size={16} /> Send Fresh Test Message</button><button className="btn" disabled={busy === 'backup'} onClick={runBackup}><Archive size={16} /> Send Backup Now</button><button className="btn" disabled={busy === 'sales-report'} onClick={sendSalesReportNow}><FileText size={16} /> Send Sales Report Now</button></div>
      <div className={`backup-test-result ${test.status}`}><span>{test.status === 'ok' ? <CheckCircle2 size={18} /> : test.status === 'bad' ? <XCircle size={18} /> : <Bot size={18} />}</span><b>{test.status === 'idle' ? 'No destination test yet' : 'Backup delivery test'}</b><p>{test.message || 'Test validates the bot token, confirms admin status for channels/groups, checks send permission, and creates a brand-new Telegram message on every click.'}</p></div>
    </section>

    <EntityCard title="Backup & Sales Reports" icon={<Archive />} badge={status.last_sales_report_status === 'ok' ? 'Sales PDF OK' : status.last_backup_status === 'ok' ? 'Last backup OK' : status.last_backup_status === 'error' ? 'Last backup error' : 'Encrypted v1'} badgeClass={status.last_sales_report_status === 'ok' ? 'green' : status.last_backup_status === 'ok' ? 'green' : status.last_backup_status === 'error' ? 'red' : 'purple'} kvs={[["Sender", senderLabel], ["Destination", destinationLabel], ['Target', form.chat_id || (form.destination === 'bot' ? 'First OWNER_ID' : '-')], ['Backup cycle', intervalLabel], ['Sales PDF cycle', 'Every 30 days'], ['Last backup', status.last_backup_at ? shortDate(status.last_backup_at) : '-'], ['Last sales PDF', status.last_sales_report_at ? shortDate(status.last_sales_report_at) : '-'], ['Sales PDF status', status.last_sales_report_message || 'Uses the same Telegram destination as backups']]} actions={<a className="btn" href={publicWebPath('/admin/backup/download')}><Download size={15} /> Download Backup</a>} />

    <ErrorLogSettings reloadKey={reloadKey} show={show} setAuthRequired={setAuthRequired} />
    <BackupProtectionSettings emblem={modern?<Crystal name="shield"/>:undefined} reloadKey={reloadKey} show={show} setAuthRequired={setAuthRequired} onSaved={setData} />
    <section className="card restore-card">
      <div className="panel-head"><h2 className="row-left"><PanelIcon name="cloud"/>Restore D BOT Backup</h2><span className="badge yellow">Cross-install Sync</span></div>
      <p className="muted">Upload a database backup (.dbot or .json). Private-key backups accept a recovery key or key-list file. AES backups require the password used when they were created.</p>
      <label className="restore-drop"><Upload size={28} /><b>{restoreFile ? restoreFile.name : 'Choose portable backup file'}</b><small>Database backup · .dbot or .json</small><input type="file" accept=".dbot,.json,application/octet-stream,application/json" onChange={(e) => { setRestoreFile(e.target.files?.[0] || null); setRecoveryKey(''); setKeyRequired(false); setKeyBundle(null); setRestorePassword(''); setPasswordRequired(false); setLegacySecretRequired(false); setLegacySecret(''); }} /></label>
      <div className="form-grid compact-form">
        <label className="form-field full"><span>Original recovery key</span><input type="password" dir="ltr" autoComplete="off" spellCheck={false} value={recoveryKey} onChange={(e) => setRecoveryKey(e.target.value)} placeholder="Leave empty for backups from this installation" /><small>{keyRequired ? 'The key did not match or the file was modified. Enter the original recovery key.' : 'Used once for this restore. Never saved in the database or browser storage.'}</small></label>
      </div>
      <div className="form-grid compact-form">
        <label className="form-field"><span>Recovery key list</span><input type="file" accept=".json,.txt,application/json,text/plain" onChange={e=>{const f=e.target.files?.[0]||null;if(f&&f.size>131072){show('Recovery key list is too large.',false);e.target.value='';return}setKeyBundle(f)}}/><small>{keyBundle?.name || 'Optional — select dbot-recovery-keys.json'}</small></label>
        <label className="form-field"><span>Original AES password</span><input type="password" dir="ltr" autoComplete="off" maxLength={256} value={restorePassword} onChange={e=>setRestorePassword(e.target.value)}/><small>{passwordRequired?'The password did not match or the file was modified.':'Only for AES password backups. Used once, never saved.'}</small></label>
      </div>
      <details className="backup-test-result" open={legacySecretRequired}>
        <summary><b>Restore an old format 1–3 backup</b></summary>
        <p className="muted">Old backups stored server passwords with the source VPS key. Paste the old FERNET_KEY shown by <code>dbot credentials</code>. When that VPS had no FERNET_KEY, paste its old Telegram bot token instead. The value is used once and is never saved.</p>
        <div className="form-grid compact-form">
          <label className="form-field"><span>Source secret type</span><select value={legacySecretKind} onChange={(e) => setLegacySecretKind(e.target.value as 'auto' | 'fernet' | 'bot_token')}><option value="auto">Auto detect</option><option value="fernet">Old FERNET_KEY</option><option value="bot_token">Old Telegram bot token</option></select></label>
          <label className="form-field full"><span>Old source secret</span><input type="password" autoComplete="off" value={legacySecret} onChange={(e) => setLegacySecret(e.target.value)} placeholder="Paste the source FERNET_KEY or old bot token" /></label>
        </div>
      </details>
      <div className="card-actions"><button className="btn danger" disabled={!restoreFile || busy === 'restore'} onClick={restoreBackup}><Upload size={16} /> {legacySecretRequired ? 'Unlock, Restore & Sync' : 'Restore & Sync'}</button></div>
    </section>
  </div>;
}


function TestAccountSection({ reloadKey, setAuthRequired, show }: any) {
  const { data, loading, error, setData } = useApi<TestAccountApi>('/admin/api/v2/test-account', reloadKey, setAuthRequired);
  const fa=useUiLanguage().language==='fa';
  const t=(en:string,persian:string)=>fa?persian:en;
  const [form,setForm]=useState({enabled:'1',button_visible:'1',volume_gb:'1',duration_days:'1'});
  const [types,setTypes]=useState<TrialType[]>([]);
  const [saving,setSaving]=useState(false);
  const [deleteTelegramId,setDeleteTelegramId]=useState('');
  useEffect(()=>{
    if(!data?.settings)return;
    const {enabled,button_visible,volume_gb,duration_days}=data.settings;
    setForm({enabled,button_visible,volume_gb,duration_days});
    setTypes(data.catalogue);
  },[data?.settings,data?.catalogue]);
  if(loading)return <SkeletonGrid/>;
  if(error||!data)return <EmptyState message={error||t('Could not load trial settings.','تنظیمات تست دریافت نشد.')}/>;
  const count=types.filter(x=>x.enabled).flatMap(x=>x.categories.filter(c=>c.enabled&&c.targets.length)).length;

  async function save() {
    if (!data) { show('Test account settings are not loaded yet', false); return; }
    const trialGb=Number(form.volume_gb.replace(',','.'));
    if(!Number.isFinite(trialGb)||trialGb*1024**3<1||!Number.isInteger(Number(form.duration_days))||Number(form.duration_days)<1){
      show(t('Enter a positive volume and a whole number of days.','حجم مثبت و تعداد روز کامل وارد کنید.'),false);return;
    }
    for(const type of types)for(const cat of type.categories){
      const missing=cat.targets.some(x=>cat.servers.find(s=>s.id===x.server_id)?.provider!=='mikrotik'&&!x.inbound_ids.length);
      if((cat.enabled&&!cat.targets.length)||missing){
        show(type.name+' / '+cat.name+' — '+t('Choose a server and its allowed inbounds.','سرور و ورودی‌های مجازش را انتخاب کنید.'),false);return;
      }
    }
    setSaving(true);
    try {
      await submitForm('/admin/test-account/save',{...form,catalogue_json:serializeRoutes(types)});
      const fresh = await fetchJson<TestAccountApi>('/admin/api/v2/test-account');
      setData(fresh);
      show(t('Trial settings saved.','تنظیمات اکانت تست ذخیره شد.'),true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg === 'AUTH_REQUIRED') setAuthRequired(true);
      show(msg === 'AUTH_REQUIRED' ? 'Please login again' : fa?'ذخیره انجام نشد. دسته‌ها، سرورها و ورودی‌ها را بررسی کنید.':msg,false);
    } finally { setSaving(false); }
  }

  async function resetUsage() {
    if (!await confirmAction(t('Reset completed trial allowances? Pending requests and unresolved attempts will be kept.','سهمیه‌های پایان‌یافته بازنشانی شوند؟ درخواست‌های در حال ساخت یا بررسی حفظ می‌شوند.'))) return;
    try {
      await getAction('/admin/test-account/reset-usages');
      const fresh = await fetchJson<TestAccountApi>('/admin/api/v2/test-account');
      setData(prev=>prev?{...prev,usage_items:fresh.usage_items,usage_count:fresh.usage_count}:fresh);
      show(t('Completed trial allowances reset.','سهمیه‌های پایان‌یافته بازنشانی شدند.'), true);
    } catch (err) { show(err instanceof Error ? err.message : String(err), false); }
  }

  async function deleteSingleUsage() {
    const tg = deleteTelegramId.trim();
    if (!tg) { show(t('Enter User Telegram ID first','شناسهٔ تلگرام کاربر را وارد کنید.'), false); return; }
    if (!/^\d+$/.test(tg)) { show(t('User Telegram ID must be numeric','شناسهٔ کاربر باید عددی باشد.'), false); return; }
    if (!await confirmAction(t(`Reset the trial allowance for Telegram ID ${tg}?`,`سهمیهٔ تست شناسهٔ ${tg} بازنشانی شود؟`))) return;
    try {
      await getAction(`/admin/test-account/delete-usage?telegram_id=${encodeURIComponent(tg)}`);
      const fresh = await fetchJson<TestAccountApi>('/admin/api/v2/test-account');
      setData(prev=>prev?{...prev,usage_items:fresh.usage_items,usage_count:fresh.usage_count}:fresh);
      setDeleteTelegramId('');
      show(t(`Test-account usage removed for ${tg}`,`سهمیهٔ تست کاربر ${tg} بازنشانی شد.`), true);
    } catch (err) { show(t(err instanceof Error ? err.message : String(err),'بازنشانی انجام نشد. شناسه و وضعیت درخواست را بررسی کنید.'),false); }
  }

  return <div className="section-grid test-account-grid">
    <section className="card test-account-hero">
      <PanelIcon name="trial"><div className="test-orb"><ShieldCheck size={34} /></div></PanelIcon>
      <div data-no-i18n="true">
        <h2>{t('One account per user','یک حساب برای هر کاربر')}</h2>
        <InfoButton title={t("Trial settings","تنظیمات تست")}><p className="muted">{t('One shared allowance in the bot and Mini App. Categories use the volume and validity set here.',
          'سهمیهٔ ربات و مینی‌اپ مشترک است. حجم و اعتبار برای همهٔ دسته‌ها یکسان است.')}</p></InfoButton>
        <div className="kvs">
          <div className="kv"><span>{t('Selected categories','دسته‌های انتخابی')}</span><b>{count}</b></div>
          <div className="kv"><span>{t('Usage records','سوابق دریافت')}</span><b>{data.usage_count}</b></div>
        </div>
      </div>
    </section>
    <section className="card test-account-settings" data-no-i18n="true">
      <div className="panel-head"><h2>{t('Trial settings','تنظیمات اکانت تست')}</h2><span className={`badge ${form.enabled === '1' ? 'green' : 'red'}`}>{form.enabled === '1' ? t('Active','فعال') : t('Inactive','غیرفعال')}</span></div>
      <div className="form-grid">
        <label className="form-field"><span>{t('Trial status','وضعیت اکانت تست')}</span><select value={form.enabled} onChange={(e) => setForm({ ...form, enabled: e.target.value })}><option value="1">{t('Enabled','فعال')}</option><option value="0">{t('Disabled','غیرفعال')}</option></select></label>
        <label className="form-field"><span>{t('Bot button','دکمهٔ اکانت تست')}</span><select value={form.button_visible} onChange={(e) => setForm({ ...form, button_visible: e.target.value })}><option value="1">{t('Show','نمایش')}</option><option value="0">{t('Hide','پنهان')}</option></select></label>
        <label className="form-field"><span>{t('Volume (GB) · e.g. 0.2','حجم به گیگابایت، مثلاً ۰٫۲')}</span><input type="number" min="0.000001" step="any" value={form.volume_gb} onChange={(e) => setForm({ ...form, volume_gb: e.target.value })} /></label>
        <label className="form-field"><span>{t('Validity (days)','مدت اعتبار به روز')}</span><input type="number" min="1" value={form.duration_days} onChange={(e) => setForm({ ...form, duration_days: e.target.value })} /></label>
      </div>

      <p className="muted">{t('Changing trial visibility does not affect regular sales.','تغییر وضعیت تست روی فروش عادی تأثیری ندارد.')}</p>
    </section>
    <TrialRoutes types={types} onChange={setTypes} configured={data.configured}/>
    <div className="tr-save" data-no-i18n="true">
      <span className="muted">{t('Changes apply after saving. No restart required.','بعد از ذخیره، تغییرات بدون راه‌اندازی مجدد اعمال می‌شوند.')}</span>
      <button type="button" className="btn primary" disabled={saving} onClick={save}><Save size={16}/>
        {saving?t('Saving…','در حال ذخیره…'):t('Save trial settings','ذخیرهٔ تنظیمات تست')}</button>
    </div>

    <section className="card table-card test-usage-card">
      <div className="panel-head"><h2>Users who used test account</h2><span className="badge">{data.usage_count} total</span></div>
      <p className="muted" data-no-i18n="true">{t('Resetting allowances preserves requests in progress or awaiting verification.','بازنشانی سهمیه‌ها درخواست‌های در حال ساخت یا در انتظار بررسی را حفظ می‌کند.')}</p>
      <div className="filterbar compact-filter"><label className="form-field"><span>User Telegram ID</span><input value={deleteTelegramId} onChange={(e) => setDeleteTelegramId(e.target.value)} placeholder="Search and remove one user" /></label><button className="btn danger" onClick={deleteSingleUsage}><Search size={16} /> Remove this user</button></div>
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Scrollable table"><table><thead><tr><th>User</th><th>Telegram ID</th><th>First trial service</th><th>Date</th><th>Action</th></tr></thead><tbody>{(data.usage_items || []).length ? (data.usage_items || []).map((u) => <tr key={u.id}><td>{u.user?.full_name || u.user?.username || '-'}</td><td>{u.telegram_id}</td><td>{u.service_id ? `#${u.service_id}` : '-'}</td><td>{shortDate(u.created_at)}</td><td><button className="btn mini danger" onClick={() => { setDeleteTelegramId(String(u.telegram_id)); }}><Trash2 size={14} /> Select</button></td></tr>) : <tr><td colSpan={5}><EmptyInline /></td></tr>}</tbody></table></div>
      <div className="card-actions"><button className="btn danger" onClick={resetUsage}><Trash2 size={16} /> Reset all test-account users</button></div>
    </section>
  </div>;
}

function ServiceTypesSection({ query, reloadKey, setAuthRequired, openModal, runAction, show }: any) {
  const modern = useContext(ModernPanel);
  const fa = useUiLanguage().language==='fa';
  const { data, loading, error, setData } = useApi<ApiList<ServiceTypeItem>>('/api/admin/service-types?v=1.2.0-provider-routing', reloadKey, setAuthRequired);
  const [dragKey, setDragKey] = useState<string>('');
  const [savingOrder, setSavingOrder] = useState(false);
  if (loading) return <SkeletonGrid />;
  if (error || !data) return <EmptyState message={error || 'Service types could not be loaded.'} />;
  const serviceTypes = data.items || [];
  const visible = filterItems(serviceTypes,query,['key','value','server_type']);
  async function saveOrder(items: ServiceTypeItem[]) {
    setSavingOrder(true);
    try {
      await submitForm('/admin/service-types/reorder', { keys: items.map((x) => x.key).join('|') });
      setData((prev) => ({ ...(prev ?? { ok: true, items: [] }), ok: prev?.ok ?? true, items }));
      show('Service type order saved', true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg === 'AUTH_REQUIRED') setAuthRequired(true);
      show(msg === 'AUTH_REQUIRED' ? 'Please login again' : msg, false);
    } finally { setSavingOrder(false); }
  }
  function dropOn(targetKey: string) {
    if (query.trim() || !dragKey || dragKey === targetKey) return;
    const next = [...serviceTypes];
    const from = next.findIndex((x) => x.key === dragKey);
    const to = next.findIndex((x) => x.key === targetKey);
    if (from < 0 || to < 0) return;
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    setDragKey('');
    saveOrder(next);
  }
  return <><div className="filterbar"><button className="btn primary" onClick={() => openModal(serviceTypeForm())}><Plus size={16} /> Add Service Type</button><span className="badge">{serviceTypes.length} custom types</span>{savingOrder && <span className="badge yellow">Saving order...</span>}</div><div className="plan-order-note"><ListChecks size={16} /> Select V2Ray (Sanaei + PasarGuard) to show categories from both panels in one Telegram menu. Single-provider modes remain available; every plan is created on its own server.</div>
    {modern&&query.trim()&&<p className="muted">Clear search to reorder.</p>}
    <div className={modern?'db-service-layout':'db-contents'}><div className="section-grid">{visible.length ? visible.map((s) => { const providerLabel = s.server_type === 'nx' ? 'NX Panel' : s.server_type === 'pasarguard' ? 'PasarGuard' : s.server_type === 'v2ray' ? 'V2Ray (Sanaei + PasarGuard)' : s.server_type === 'mikrotik' ? 'MikroTik / OpenVPN' : 'X-UI / 3x-ui'; return <div key={s.key} className={`drag-card ${dragKey === s.key ? 'dragging' : ''}`} draggable={!query.trim()} onDragStart={() => setDragKey(s.key)} onDragOver={(e) => e.preventDefault()} onDrop={() => dropOn(s.key)} onDragEnd={() => setDragKey('')}><EntityCard title={s.value} icon={<ListChecks style={{ color: s.badge_color }} />} badge={s.is_active ? 'Active' : 'Inactive'} badgeClass={s.is_active ? 'green' : 'red'} badgeColor={s.is_active ? s.badge_color : undefined} kvs={[["Value", s.value], ['Backend provider', s.server_type_mode === 'manual' ? providerLabel : `Auto → ${providerLabel}`], ['Display order', serviceTypes.findIndex((x) => x.key === s.key) + 1]]} actions={<><span className="drag-handle"><ListChecks size={15} /> Drag</span><button className="btn" onClick={() => openModal(serviceTypeForm(s))}>Edit</button><button className={s.is_active ? 'btn danger' : 'btn success'} onClick={() => runAction(`/admin/service-types/toggle?key=${encodeURIComponent(s.key)}`, s.is_active ? 'Service type deactivated' : 'Service type activated')}>{s.is_active ? 'Deactivate' : 'Activate'}</button><button className="btn danger" onClick={() => runAction(`/admin/service-types/delete?key=${encodeURIComponent(s.key)}`, 'Service type deleted')}>Delete</button></>} /></div>; }) : <EmptyState message={query.trim()?'No items found.':'No custom service type found. Add V2Ray, OpenVPN, or any other service from here.'} />}</div>
    {modern&&<aside className="panel db-service-preview" data-no-i18n="true">
      <h2>{fa?'نمایش در ربات':'Bot preview'}</h2><Crystal name="gift"/>
      <b>{fa?'انتخاب سرویس':'Choose a service'}</b>
      <div>{serviceTypes.filter(x=>x.is_active).map(x=>
        <span key={x.key} dir="auto"><i style={{background:x.badge_color||'var(--cyan)'}}/>{x.value}</span>)}</div>
      {!serviceTypes.some(x=>x.is_active)&&<p className="muted">{fa?'سرویس فعالی وجود ندارد.':'No active services.'}</p>}
    </aside>}</div></>;
}

function EntityCard({ title, icon, badge, badgeClass = 'purple', badgeColor, kvs, actions, headingLevel = 2 }: { title: string; icon: React.ReactNode; badge?: string; badgeClass?: string; badgeColor?: string; kvs: [string, any][]; actions?: React.ReactNode; headingLevel?: 2 | 3 }) {
  const art = useContext(SectionArtwork);
  const Heading = headingLevel === 3 ? 'h3' : 'h2';
  return <motion.section className="card entity-card" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }}><div className="panel-head"><Heading className="row-left"><PanelIcon name={art}><span className="tiny-avatar">{icon}</span></PanelIcon><span data-no-i18n="true" dir="auto">{title}</span></Heading>{badge && <Status text={badge} tone={badgeClass} custom={badgeColor}/>}</div><div className="kvs">{kvs.map(([k, v]) => <div className="kv" key={k}><span>{k}</span><b>{String(v ?? '-')}</b></div>)}</div>{actions && <div className="card-actions">{actions}</div>}</motion.section>;
}

function DataTable({ title, columns, rows }: { title: string; columns: string[]; rows: React.ReactNode[][] }) {
  return <section className="card table-card"><div className="panel-head"><h2>{title}</h2><span className="badge">{rows.length} rows</span></div><div className="table-scroll" tabIndex={0} role="region" aria-label="Scrollable table"><table><thead><tr>{columns.map((c) => <th scope="col" key={c}>{c}</th>)}</tr></thead><tbody>{rows.length ? rows.map((r, i) => <tr key={i}>{r.map((cell, j) => <td key={j}>{cell}</td>)}</tr>) : <tr><td colSpan={columns.length}><EmptyInline /></td></tr>}</tbody></table></div></section>;
}

function FormModal({ modal, onClose, onSubmit, show, onAuthRequired, emblem }: { emblem?:React.ReactNode; onAuthRequired: () => void; modal: ModalForm; onClose: () => void; onSubmit: (values: Record<string, any>) => Promise<void>; show: (m: string, good?: boolean) => void }) {
  const [values, setValues] = useState<Record<string, any>>(() => Object.fromEntries(modal.fields.map((f) => { const raw = modal.defaults?.[f.name]; return [f.name, Array.isArray(raw) ? raw.map(String).join(',') : String(raw ?? '')]; })));
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const savePending = useRef(false);
  function change(name: string, value: any) {
    setValues((prev) => {
      const next = { ...prev, [name]: value };
      if (name === 'badge_color') next.badge_emoji = circleEmojiForColor(String(value || ''));
      if (name === 'custom_enabled' && value === 'yes') next.pricing_currency = 'IRT';
      if (name === 'show_for') next.server_id = '0';
      if (name === 'server_id') { next.inbound_ids = ''; next.group_name = ''; }
      if (name === 'inbound_mode' && String(value) === 'automatic') next.inbound_ids = '';
      return next;
    });
  }
  function resellerPolicies(): Record<string, { mode: 'automatic' | 'manual'; inbound_ids: number[]; group_name?:string }> {
    try { return JSON.parse(String(values.inbound_policies_json || '{}')); }
    catch { return {}; }
  }
  function setResellerPolicy(serverId: string, mode: 'automatic' | 'manual', ids: number[]) {
    const next = { ...resellerPolicies(), [serverId]: { ...resellerPolicies()[serverId], mode, inbound_ids: mode === 'manual' ? ids : [] } };
    change('inbound_policies_json', JSON.stringify(next));
  }
  function csvValues(name: string) { return String(values[name] || '').split(',').map((x) => x.trim()).filter(Boolean); }
  function toggleCsvValue(name: string, value: string, checked: boolean) {
    const current = new Set(csvValues(name));
    if (checked) current.add(value); else current.delete(value);
    const nextIds = Array.from(current);
    if (name === 'allowed_server_ids') {
      setValues(prev => {
        let policies: Record<string, any> = {};
        try { policies = JSON.parse(String(prev.inbound_policies_json || '{}')); } catch { /* leave empty */ }
        const filtered = Object.fromEntries(Object.entries(policies).filter(([key]) => nextIds.includes(key)));
        return { ...prev, [name]: nextIds.join(','), inbound_policies_json: JSON.stringify(filtered) };
      });
    } else { change(name, nextIds.join(',')); }
  }
  function setAllMultiValues(field: FieldConfig) {
    const selected = fieldOptions(field).map((option) => String(option.value)).filter((value) => value !== '0');
    change(field.name, selected.join(','));
  }
  async function submitCurrentForm(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (savePending.current || testing) return;
    const missingMulti = modal.fields.find((field) => (field.type === 'multiselect' || field.type === 'checkbox-group') && field.required && visible(field) && csvValues(field.name).length === 0);
    if (missingMulti) {
      show(`Select at least one option for ${missingMulti.label}.`, false);
      return;
    }
    const omitted = new Set(modal.fields.filter(f => !f.hidden && !visible(f)).map(f => f.name));
    for (const field of modal.fields.filter(f => f.hidden || visible(f))) omitted.delete(field.name);
    savePending.current = true;setSaving(true);
    try { const payload=Object.fromEntries(Object.entries(values).filter(([key]) => !omitted.has(key)));if(payload.custom_enabled==='yes')payload.pricing_currency='IRT';await onSubmit(payload); }
    finally { savePending.current = false;setSaving(false); }
  }
  function mergeUser(user: UserItem) { setValues((prev) => ({ ...prev, telegram_id: String(user.telegram_id), full_name: user.full_name || '', username: user.username || '' })); }
  function conditionMatches(condition: { name: string; value?: string; values?: string[] }) {
    let current = String(values[condition.name] || '');
    if (condition.name === '__payg_enabled') current = csvValues('reseller_billing_modes').includes('payg') ? 'yes' : 'no';
    if (condition.name === '__selected_server_type') {
      const serverField = modal.fields.find((f) => f.name === 'server_id');
      const selectedServerId = String(values.server_id || '');
      const opt = serverField?.options?.find((o) => String(o.value) === selectedServerId);
      const label = String(opt?.label || '').toLowerCase();
      if (!selectedServerId || selectedServerId === '0') return false;
      current = label.includes('mikrotik') || label.includes('microtik') || label.includes('mikrotik / custom')
        ? 'mikrotik'
        : label.includes('rebecca') ? 'rebecca' : label.includes('nx') ? 'nx' : label.includes('pasarguard') ? 'pasarguard'
        : label.includes('openvpn') ? 'openvpn' : 'xui';
    }
    if (condition.values) return condition.values.includes(current);
    return current === condition.value;
  }
  function visible(field: FieldConfig) {
    if (field.showWhen && !conditionMatches(field.showWhen)) return false;
    if (field.showWhenAll && !field.showWhenAll.every(conditionMatches)) return false;
    return true;
  }
  function fieldOptions(field: FieldConfig) {
    if (!field.optionsBy) return field.options || [];
    return field.optionsBy.map[String(values[field.optionsBy.name] || '')] || [];
  }
  async function testServerConnection() {
    setTesting(true);
    try {
      const testPath = '/admin/servers/test';
      const result: any = await submitForm(testPath, values);
      if (result?.auto_fill && typeof result.auto_fill === 'object') {
        setValues((prev) => ({ ...prev, ...Object.fromEntries(Object.entries(result.auto_fill).map(([k, v]) => [k, String(v ?? '')])) }));
      }
      show(result?.message || 'Connection OK', true);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      if (message === 'AUTH_REQUIRED') onAuthRequired();
      show(message === 'AUTH_REQUIRED' ? 'نشست ورود وب‌پنل معتبر نیست؛ دوباره وارد شوید و تست را تکرار کنید.' : message, false);
    } finally { setTesting(false); }
  }
  const isNewServer = modal.action === '/admin/servers/add' || modal.action.startsWith('/admin/servers/');
  return <AdminDialog label={modal.title} onClose={onClose} busy={saving}><motion.div className="modal-card" initial={{ scale: .96, opacity: 0 }} animate={{ scale: 1, opacity: 1 }}><div className="modal-head">{emblem}<h2>{modal.title}</h2><button type="button" className="icon-btn" aria-label="Close dialog" disabled={saving} onClick={onClose}><X size={18} /></button></div><form className={`form-grid ${modal.action.startsWith('/admin/plans')?'plan-form':''}`} aria-busy={saving} onSubmit={submitCurrentForm}>{modal.fields.filter((f) => !f.hidden).filter(visible).map((field) => { const grouped = ['user-search','reseller-inbounds','checkbox-group','multiselect'].includes(field.type || ''); const FieldTag = grouped ? 'div' : 'label'; return <FieldTag role={grouped ? 'group' : undefined} aria-label={grouped ? field.label : undefined} key={field.name} className={`form-field field-${field.name} ${field.full ? 'full' : ''}`}><span>{field.label}</span>{field.type === 'user-search' ? <UserSearchField onPick={mergeUser} /> : field.type === 'textarea' ? <textarea required={field.required} placeholder={field.placeholder} value={values[field.name] || ''} onChange={(e) => change(field.name, e.target.value)} /> : field.type === 'reseller-inbounds' ? <div className="multi-picker">{csvValues('allowed_server_ids').map((sid) => {
    const configs = field.optionsBy?.map[sid] || [];
    const groupOptions=field.groupOptionsBy?.[sid]||[];
    if (!configs.length&&!groupOptions.length) return <div key={sid} className="muted" style={{padding:8}}>Server #{sid}: no inbound/group selection available (OpenVPN or not synchronized)</div>;
    const policy = resellerPolicies()[sid] || { mode: 'automatic', inbound_ids: [] };
    const selected = (policy.inbound_ids || []).map(Number);
    return <div key={sid} style={{marginBottom:14}}><b>{field.serverLabels?.[sid]||`Server #${sid}`} — Inbounds / PasarGuard Groups</b>
    <div style={{margin: '8px 0'}}><label className="checkline"><input type="checkbox" checked={policy.mode !== 'manual'} onChange={() => setResellerPolicy(sid, 'automatic', [])} /><span>All available (automatic)</span></label></div>
    <div className="checkbox-grid">{configs.map((opt) => { const id = Number(opt.value); const checked = policy.mode === 'manual' && selected.includes(id); return <label key={id} className={`checkline ${checked ? 'checked' : ''}`}><input type="checkbox" checked={checked} onChange={(e) => {
      const ids = e.target.checked ? [...selected.filter(x => x !== id), id] : selected.filter(x => x !== id);
      setResellerPolicy(sid, 'manual', ids);
    }} /><span className="checkmark" aria-hidden="true">{checked ? '✓' : ''}</span><span className="checktext">{opt.label}</span></label>; })}</div>
    {groupOptions.length>0&&<label className="form-field" style={{marginTop:12}}><span>Sanaei client group</span><select value={policy.group_name||''} onChange={e=>change('inbound_policies_json',JSON.stringify({...resellerPolicies(),[sid]:{...policy,group_name:e.target.value}}))}>{groupOptions.map(option=><option key={String(option.value)} value={option.value}>{option.label}</option>)}</select></label>}
    {policy.mode === 'manual' && !selected.length && <p className="muted">Select at least one inbound/group or choose automatic.</p>}</div>;
  })}<input type="hidden" value={values[field.name] || '{}'} readOnly /></div> : field.type === 'checkbox-group' ? <div className="checkbox-grid">{fieldOptions(field).filter((o) => String(o.value) !== '0').map((o) => { const value = String(o.value); const checked = csvValues(field.name).includes(value); return <label key={value} className={`checkline ${checked ? 'checked' : ''}`}><input type="checkbox" checked={checked} onChange={(e) => toggleCsvValue(field.name, value, e.currentTarget.checked)} /><span className="checkmark" aria-hidden="true">{checked ? '✓' : ''}</span><span className="checktext">{o.label}</span></label>; })}</div> : field.type === 'multiselect' ? <div className="multi-picker"><div className="multi-picker-toolbar"><span className="multi-picker-count">{csvValues(field.name).length} selected</span><div className="multi-picker-actions"><button type="button" className="btn mini" onClick={() => setAllMultiValues(field)}>Select all</button><button type="button" className="btn mini" onClick={() => change(field.name, '')}>Clear all</button></div></div><div className="checkbox-grid multi-checkbox-grid">{fieldOptions(field).filter((o) => String(o.value) !== '0').map((o) => { const value = String(o.value); const checked = csvValues(field.name).includes(value); return <button type="button" key={value} role="checkbox" aria-checked={checked} className={`checkline multi-checkline ${checked ? 'checked' : ''}`} onClick={() => toggleCsvValue(field.name, value, !checked)}><span className="checkmark" aria-hidden="true">{checked ? '✓' : ''}</span><span className="checktext">{o.label}</span></button>; })}</div>{fieldOptions(field).length === 0 && <p className="muted multi-picker-empty">No inbound is available for the selected server. Run Servers → Test &amp; Auto Fill first.</p>}<input type="hidden" value={values[field.name] || ''} readOnly /></div> : field.type === 'select' ? <select required={field.required} value={values[field.name] || ''} onChange={(e) => change(field.name, e.target.value)}>{fieldOptions(field).map((o) => <option key={String(o.value)} value={String(o.value)}>{o.label}</option>)}</select> : field.type === 'file' ? <input type="file" required={field.required} accept={field.placeholder || '.ovpn'} onChange={(e) => change(field.name, e.target.files?.[0] || null)} /> : <input type={field.type || 'text'} required={field.required} placeholder={field.placeholder} step={field.step} min={field.min} value={values[field.name] || ''} onChange={(e) => change(field.name, e.target.value)} />}</FieldTag>; })}<div className="form-actions">{isNewServer && <button type="button" className="btn success" disabled={testing || saving} onClick={testServerConnection}><CheckCircle2 size={16} /> {testing ? 'Testing...' : 'Test & Auto Fill'}</button>}<button type="button" className="btn" disabled={saving} onClick={onClose}>Cancel</button><button className="btn primary" type="submit" disabled={saving || testing}>{saving ? 'Saving...' : 'Save'}</button></div></form></motion.div></AdminDialog>;
}

function UserSearchField({ onPick }: { onPick: (user: UserItem) => void }) {
  const [q, setQ] = useState('');
  const [items, setItems] = useState<UserItem[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (q.trim().length < 2) { setItems([]); setBusy(false); return; }
    let cancelled = false;
    const controller = new AbortController();
    setBusy(true);
    fetchJson<ApiList<UserItem>>(`/admin/api/v2/users?page=1&page_size=8&q=${encodeURIComponent(q)}`, controller.signal).then((res) => {
      if (!cancelled) setItems(res.items || []);
    }).catch(() => { if (!cancelled) setItems([]); }).finally(() => { if (!cancelled) setBusy(false); });
    return () => { cancelled = true; controller.abort(); };
  }, [q]);
  return <div className="user-search"><div className="inline-input"><Search size={16} /><input aria-label="Search name, numeric ID, or username" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name, numeric ID, or username" /></div>{busy && <div className="muted search-hint">Searching...</div>}{items.length > 0 && <div className="user-results">{items.map((u) => <button type="button" key={u.id} onClick={() => { onPick(u); setQ(u.full_name || u.username || String(u.telegram_id)); setItems([]); }}><span className="tiny-avatar">{firstLetter(u.full_name || u.username)}</span><span><b>{u.full_name || u.username || 'Unknown'}</b><small>@{u.username || '-'} · {u.telegram_id}</small></span></button>)}</div>}</div>;
}

function filterItems<T>(items: T[], query: string, keys: string[]) {
  const q = (query || '').toLowerCase().trim();
  if (!q) return items;
  return items.filter((item: any) => keys.some((key) => String(key.split('.').reduce((obj, part) => obj?.[part], item) ?? '').toLowerCase().includes(q)));
}
function serverOptions(items: ServerItem[]) { return [{ value: 0, label: 'Select server' }, ...items.map((s) => ({ value: s.id, label: `${s.display_name || s.name} (${s.server_type === 'mikrotik' ? 'MikroTik / Custom' : (s.server_type === 'pasarguard' ? 'PasarGuard' : s.server_type)})` }))]; }
function categoryOptions(items: CategoryItem[]) { return [{ value: 0, label: 'Select category' }, ...items.map((c) => ({ value: c.id, label: `${c.name}${c.server_names?.length ? ` (${c.server_names.join(', ')})` : (c.server_id ? ` (Server #${c.server_id})` : '')}` }))]; }
function commonScopeOptions() { return [{ value: 'public', label: 'Public sales' }, { value: 'reseller', label: 'Reseller sales' }, {value:'all',label:'Public + Reseller'}]; }


function serverForm(s?: ServerItem): ModalForm {
  const isCustom = s?.server_type === 'mikrotik';
  const isPasarGuard = ['pasarguard','nx','rebecca'].includes(s?.server_type||'');
  const defaults = s ? {
    ...s,
    reseller_billing_modes: s.reseller_billing_modes || ['volume'],
    reseller_payg_rate_irt: s.reseller_payg_rate_irt || 0,
    server_type: isCustom ? 'mikrotik' : (isPasarGuard ? s!.server_type : 'xui'),
    scope: ['public','reseller','all'].includes(s.scope||'') ? s.scope : 'public',
    panel_url: isCustom ? (s.panel_base_url || s.panel_url || '') : (s.panel_base_url || s.panel_url || ''),
    panel_path: (isCustom || s.server_type === 'pasarguard') ? '/' : (s.panel_path || '/'),
    subscription_url: isCustom ? '' : (s.subscription_url || ''),
    nx_subscription_formats: s.nx_subscription_formats || ['v2ray'],
    rebecca_default_service_id: s.rebecca_default_service_id || 0,
    username: isCustom ? (s.auth_username || '') : (s.username || ''),
    name: isCustom ? (s.name || 'custom-panel') : (s.name || ''),
    display_name: s.display_name || s.name || '',
    detected_routers: isCustom ? (s.router_name || '') : '',
    api_key: '',
    l2tp_server: s.l2tp_server || 'vpn.example.com',
    l2tp_ipsec_secret: s.l2tp_ipsec_secret || 'CHANGE_ME_IPSEC_SECRET',
    badge_color: s.badge_color || (isCustom ? '#f97316' : (isPasarGuard ? '#22c55e' : '#2563eb')),
    badge_emoji: circleEmojiForColor(s.badge_color || (isCustom ? '#f97316' : (isPasarGuard ? '#22c55e' : '#2563eb'))),
    badge_label: s.badge_label || (isCustom ? 'MikroTik / OpenVPN' : (isPasarGuard ? 'PasarGuard' : 'V2Ray')),
  } : {
    reseller_billing_modes: ['volume'],
    reseller_payg_rate_irt: 0,
    server_type: 'xui',
    scope: 'public',
    panel_url: '',
    panel_path: '/',
    subscription_url: '',
    nx_subscription_formats: ['v2ray'],
    rebecca_default_service_id: 0,
    username: '',
    password: '',
    name: '',
    display_name: '',
    detected_routers: '',
    api_key: '',
    l2tp_server: 'vpn.example.com',
    l2tp_ipsec_secret: 'CHANGE_ME_IPSEC_SECRET',
    badge_color: '#2563eb',
    badge_emoji: circleEmojiForColor('#2563eb'),
    badge_label: 'V2Ray'
  };
  return {
    title: s ? 'Edit Server' : 'Add Server',
    action: s ? `/admin/servers/${s.id}/edit` : '/admin/servers/add',
    defaults,
    fields: [
      { name: 'server_type', label: 'Profile', type: 'select', options: [{ value: 'xui', label: 'Sanaei / 3x-ui' }, { value: 'pasarguard', label: 'PasarGuard' }, {value:'nx',label:'NX Panel'}, {value:'rebecca',label:'Rebecca'}, { value: 'mikrotik', label: 'MikroTik / Custom' }] },
      { name: 'scope', label: 'Show this server for', type: 'select', options: commonScopeOptions() },
      { name:'reseller_billing_modes',label:'Allowed reseller financial systems',type:'checkbox-group',required:true,options:[{value:'volume',label:'Volume purchase'},{value:'payg',label:'Pay As You Go'}],full:true,showWhen:{name:'scope',values:['reseller','all']}},
      { name:'reseller_payg_rate_irt',label:'PAYG price per GB (Toman)',type:'number',min:0,full:true,showWhenAll:[{name:'scope',values:['reseller','all']},{name:'__payg_enabled',value:'yes'}]},
      { name: 'name', label: 'Server name shown to users', required: true, placeholder: 'Germany / DE / OpenVPN Germany' },
      { name: 'display_name', label: 'Display name', placeholder: 'Optional bot/admin display name' },
      { name: 'badge_label', label: 'Service badge text shown to users', placeholder: 'V2Ray or MikroTik / OpenVPN' },
      { name: 'badge_color', label: 'Circle color in website', type: 'color' },
      { name: 'badge_emoji', label: 'Circle emoji in bot (auto from color)', placeholder: 'Auto based on Circle color' },
      { name: 'panel_url', label: 'Panel URL / Origin', required: true, full: true, placeholder: 'https://panel.example.com' },
      { name: 'panel_path', label: 'Panel Web Path', placeholder: '/secretpath/', showWhen: { name: 'server_type', values: ['xui','nx','rebecca'] } },
      { name: 'subscription_url', label: 'Subscription URL (public subscription base)', full: true, placeholder: 'https://sub.example.com/sub/', showWhen: { name: 'server_type', value: 'xui' } },
      { name: 'subscription_url', label: 'Subscription URL (PasarGuard public subscription base)', required: true, full: true, placeholder: 'https://sub.example.com/sub/', showWhen: { name: 'server_type', value: 'pasarguard' } },
      {name:'subscription_url',label:'NX subscription base (optional; API subUrl takes priority)',full:true,showWhen:{name:'server_type',value:'nx'}},
      {name:'nx_subscription_formats',label:'NX subscription formats (each selected format gets its own link and QR)',type:'checkbox-group',full:true,options:[{value:'v2ray',label:'V2Ray / Base64 (v2rayN, v2rayNG, Happ)'},{value:'clash',label:'Clash / mihomo YAML'},{value:'singbox',label:'sing-box JSON (Hiddify, Karing)'},{value:'xray',label:'Xray JSON'},{value:'plain',label:'Plain share links'}],showWhen:{name:'server_type',value:'nx'}},
      { name: 'subscription_url', label: 'Rebecca public subscription origin (optional)', full: true, placeholder: 'https://sub.example.com', showWhen: { name: 'server_type', value: 'rebecca' } },
      { name: 'rebecca_default_service_id', label: 'Default Rebecca Service ID (0 = auto if only one)', full: true, type: 'number', min: 0, showWhen: { name: 'server_type', value: 'rebecca' } },
      { name: 'api_key', label: 'Rebecca personal API key', type: 'password', full: true, required: !s, placeholder: s ? 'Leave blank to keep the existing key' : 'My Account → API Keys (rk_…)', showWhen: { name: 'server_type', value: 'rebecca' } },
      { name: 'username', label: 'Username', required: false, showWhen: { name: 'server_type', values: ['xui','nx','pasarguard','mikrotik'] } },
      { name: 'password', label: s ? 'New password / login password' : 'Password / login password', type: 'password', required: false, showWhen: { name: 'server_type', values: ['xui','nx','pasarguard','mikrotik'] } },
      { name: 'api_key', label: 'API Token Panel', type: 'password', full: true, placeholder: 'Optional panel API token/key. Supported by 3x-ui and MikroTik.', showWhen:{name:'server_type',values:['xui','mikrotik']} },
      { name: 'api_key', label: 'API Token Panel', type: 'password', full: true, placeholder: 'Strongly recommended for faster requests and better performance.', showWhen:{name:'server_type',values:['pasarguard','nx']} },
      { name: 'l2tp_server', label: 'L2TP server shown in guides', placeholder: 'vpn.example.com', showWhen: { name: 'server_type', value: 'mikrotik' } },
      { name: 'l2tp_ipsec_secret', label: 'L2TP Secret shown in guides', placeholder: 'CHANGE_ME_IPSEC_SECRET', showWhen: { name: 'server_type', value: 'mikrotik' } },
      { name: 'detected_routers', label: 'Detected routers', full: true, placeholder: 'Auto-filled after Test & Auto Fill', showWhen: { name: 'server_type', value: 'mikrotik' } }
    ]
  };
}

function categoryForm(options: any[], typeOptions: { value: string; label: string }[], c?: CategoryItem): ModalForm {
  const selectedServers = c?.server_ids?.length ? c.server_ids : (c?.server_id ? [c.server_id] : []);
  return {
    title: c ? 'Edit Category' : 'Add Category',
    action: c ? `/admin/categories/${c.id}/edit` : '/admin/categories/add',
    defaults: c ? { ...c, service_type_key: c.service_type_key || '', server_ids: selectedServers } : { server_ids: [], service_type_key: '' },
    fields: [
      { name: 'name', label: 'Category name', required: true },
      { name: 'service_type_key', label: 'Linked service type', type: 'select', full: true, options: [{ value: '', label: 'Auto — match server provider (legacy)' }, ...(c?.service_type_key && !typeOptions.some(t => t.value === c.service_type_key) ? [{ value: c.service_type_key, label: c.service_type_name || 'Deleted service type — select another' }] : []), ...typeOptions] },
      { name: 'server_ids', label: 'Public servers for this category (select at least one)', type: 'checkbox-group', options, full: true, required: true }
    ]
  };
}
function planForm(catOptions: any[], servers: ServerItem[], p?: PlanItem): ModalForm {
  const serverOptionsList = serverOptions(servers);
  const inboundOptionsByServer: Record<string, { value: string | number; label: string }[]> = {};
  for (const server of servers) {
    const rows = server.inbounds?.length ? server.inbounds : (server.inbound_ids || []).map((raw: any) => ({ id: Number(typeof raw === 'object' ? raw.id : raw), remark: '', protocol: '' }));
    inboundOptionsByServer[String(server.id)] = rows
      .filter((row: any) => Number(row.id) > 0 && row.enable !== false)
      .map((row: any) => ({ value: Number(row.id), label: `#${Number(row.id)} · ${row.remark || `Inbound ${Number(row.id)}`}${row.protocol ? ` (${row.protocol})` : ''}` }));
  }
  const groupOptionsByServer: Record<string, { value: string | number; label: string }[]> = {};
  for (const server of servers) {
    groupOptionsByServer[String(server.id)] = [
      { value: '', label: 'No client group' },
      ...(server.client_groups || []).map((group) => ({
        value: group.name,
        label: group.client_count == null ? group.name : `${group.name} (${group.client_count} clients)`,
      })),
    ];
  }
  // Preserve an already-saved group if the panel is temporarily unreachable
  // while editing. This prevents a harmless group-list timeout from clearing
  // the plan's current policy when the form is saved.
  if (p?.server_id && p.group_name) {
    const key = String(p.server_id);
    const options = groupOptionsByServer[key] || [{ value: '', label: 'No client group' }];
    if (!options.some((option) => String(option.value) === String(p.group_name))) {
      options.push({ value: p.group_name, label: `${p.group_name} (current)` });
    }
    groupOptionsByServer[key] = options;
  }
  const inboundMode = p?.inbound_mode || 'automatic';
  return {
    title: p ? 'Edit Public Plan' : 'Add Plan',
    action: p ? `/admin/plans/${p.id}/edit` : '/admin/plans/add',
    defaults: p ? { custom_enabled: 'no', ...p,...Object.fromEntries(Object.entries(p.custom_tariff||{}).map(([k,v])=>['custom_'+k,k==='enabled'?(v?'yes':'no'):v])), plan_kind: 'public', pricing_currency: p.pricing_currency || 'IRT', price_usd: p.price_usd || '', inbound_mode: inboundMode, group_name: p.group_name || '', hwid_limit: Number(p.hwid_limit || 0), happ_encrypted_sub: p.happ_encrypted_sub ? 'yes' : 'no' } : { custom_enabled: 'no', plan_kind: 'public', pricing_currency: 'IRT', price_irt: 0, price_usd: '', category_id: 0, server_id: 0, reseller_validity_days: 365, inbound_mode: 'automatic', inbound_ids: [], group_name: '', hwid_limit: 0, happ_encrypted_sub: 'no' },
    fields: [
      { name: 'plan_kind', label: 'Plan is for', type: 'select', options: [{ value: 'public', label: 'Public' }, { value: 'reseller', label: 'Resellers' }], hidden: !!p },
      {name:'custom_enabled',label:'Custom volume and days',type:'select',options:[{value:'no',label:'No'},{value:'yes',label:'Yes'}]},
      { name: 'pricing_currency', label: 'Pricing currency', full: true, type: 'select', optionsBy: {name:'custom_enabled',map:{yes:[{value:'IRT',label:'Toman'}],no:[{ value: 'IRT', label: 'Toman — fixed price' }, { value: 'USD', label: 'USD — live Wallex rate at checkout' }]}}, required: true },
      { name: 'title', label: 'Plan title', required: true, full: true },
      { name: 'price_irt', label: 'Price (Toman)', type: 'number', required: true, min: 0, showWhenAll: [{ name: 'pricing_currency', value: 'IRT' }, { name: 'custom_enabled', value: 'no' }] },
      { name: 'price_usd', label: 'Price (USD)', type: 'number', required: true, min: 0.01, step: 0.01, placeholder: 'Example: 4.99', showWhenAll: [{ name: 'pricing_currency', value: 'USD' }, { name: 'custom_enabled', value: 'no' }] },
      {name:'custom_min_gb',label:'Minimum GB',type:'number',min:1,required:true,showWhen:{name:'custom_enabled',value:'yes'}},
      {name:'custom_max_gb',label:'Maximum GB',type:'number',min:1,required:true,showWhen:{name:'custom_enabled',value:'yes'}},
      {name:'custom_min_days',label:'Minimum days',type:'number',min:1,required:true,showWhen:{name:'custom_enabled',value:'yes'}},
      {name:'custom_max_days',label:'Maximum days',type:'number',min:1,required:true,showWhen:{name:'custom_enabled',value:'yes'}},
      {name:'custom_price_gb',label:'Price per GB (Toman)',type:'number',min:0,required:true,showWhen:{name:'custom_enabled',value:'yes'}},
      {name:'custom_price_day',label:'Price per day (Toman)',type:'number',min:0,required:true,showWhen:{name:'custom_enabled',value:'yes'}},
      { name: 'volume_gb', label: 'Volume GB', type: 'number', required: true, showWhen: {name:'custom_enabled',value:'no'} },
      { name: 'duration_days', label: 'Duration days', type: 'number', required: true, showWhenAll: [{ name: 'plan_kind', value: 'public' },{name:'custom_enabled',value:'no'}] },
      { name: 'reseller_validity_days', label: 'Reseller validity days', type: 'number', required: true, showWhenAll: [{ name: 'plan_kind', value: 'reseller' },{name:'custom_enabled',value:'no'}] },
      { name: 'category_id', label: 'Select category', type: 'select', options: catOptions, required: true, showWhen: { name: 'plan_kind', value: 'public' } },
      { name: 'server_id', label: 'Select server', type: 'select', options: serverOptionsList, required: true },
      { name: 'hwid_limit', label: 'HWID device limit (0 = unlimited)', type: 'number', required: true, min: 0, step: 1, placeholder: 'Example: 1 device', showWhenAll: [{ name: 'plan_kind', value: 'public' }, { name: '__selected_server_type', values: ['xui','pasarguard','nx'] }] },
      { name: 'inbound_mode', label: 'Inbound / group / Service selection mode', type: 'select', options: [{ value: 'automatic', label: 'Automatic — use the server default' }, { value: 'manual', label: 'Manual — choose specific inbounds / groups' }], required: true, full: true, showWhenAll: [{ name: '__selected_server_type', values: ['xui','pasarguard','nx','rebecca'] }] },
      { name: 'happ_encrypted_sub', label: 'Send Happ Encrypted Link (normal sales only)', type: 'select', options: [{value: 'no', label: 'No — normal subscription'}, {value: 'yes', label: 'Yes — Happ encrypted link'}], required: true, full: true, showWhenAll: [{name: 'plan_kind', value: 'public'}, {name: '__selected_server_type', value: 'xui'}] },
      { name: 'group_name', label: 'Sanaei client group', type: 'select', optionsBy: { name: 'server_id', map: groupOptionsByServer }, full: true, showWhenAll: [{ name: 'plan_kind', value: 'public' }, { name: '__selected_server_type', value: 'xui' }] },
      { name: 'inbound_ids', label: 'Rebecca Service', type: 'select', optionsBy: { name: 'server_id', map: inboundOptionsByServer }, required: true, full: true, showWhenAll: [{ name: '__selected_server_type', value: 'rebecca' }, { name: 'inbound_mode', value: 'manual' }] },
      { name: 'inbound_ids', label: 'Inbounds / PasarGuard groups included in this plan', type: 'multiselect', optionsBy: { name: 'server_id', map: inboundOptionsByServer }, required: true, full: true, showWhenAll: [{ name: '__selected_server_type', values: ['xui','pasarguard','nx'] }, { name: 'inbound_mode', value: 'manual' }] }
    ]
  };
}
function resellerPlanForm(categories: any[], servers: ServerItem[], p?: ResellerPackage): ModalForm {
 const form=planForm(categories,servers);
 return {...form,title:p?'Edit Reseller Plan':'Add Reseller Plan',action:p?`/admin/plans/reseller/${p.id}/edit`:'/admin/plans/add',
 defaults:{...form.defaults,...p,...Object.fromEntries(Object.entries((p as any)?.custom_tariff||{}).map(([k,v])=>['custom_'+k,k==='enabled'?(v?'yes':'no'):v])),plan_kind:'reseller',inbound_mode:p?.inbound_mode||'automatic',inbound_ids:p?.inbound_ids||[]},
 fields:form.fields.map(field=>field.name==='plan_kind'?{...field,hidden:true}:field)};
}

function paymentForm(servers: ServerItem[], p?: PaymentItem): ModalForm {
  const publicOptions = serverOptions(servers.filter(s => (s.scope || 'public') !== 'reseller'));
  const resellerOptions = [{ value: 0, label: 'All reseller servers — fallback' }, ...serverOptions(servers.filter(s => ['reseller','all'].includes(s.scope||''))).slice(1)];
  return { title: p ? 'Edit Payment' : 'Add Payment', action: p ? `/admin/payments/${p.id}/edit` : '/admin/payments/add', defaults: p ? { ...p, reviewer_telegram_id: p.reviewer_telegram_id || 0, show_for: ['reseller','panel_reseller'].includes(p.server_type) ? p.server_type : 'public' } : { show_for: 'public', server_id: 0, reviewer_telegram_id: 0 }, fields: [
    { name: 'card_number', label: 'Card / account number', required: true },
    { name: 'owner_name', label: 'Owner name', required: true },
    { name: 'reviewer_telegram_id', label: 'Server owner / receipt reviewer Telegram ID (0 = main admins)', type: 'number', required: true, min: 0, full: true },
    { name: 'show_for', label: 'Where to show', type: 'select', options: [{ value: 'public', label: 'Public' }, { value: 'reseller', label: 'Reseller' }, { value: 'panel_reseller', label: 'PasarGuard reseller panel' }] },
    { name: 'server_id', label: 'Payment server', type: 'select', optionsBy: { name: 'show_for', map: { public: publicOptions, reseller: resellerOptions, panel_reseller: resellerOptions } }, full: true }
  ] };
}
function discountForm(serverOptionsList: any[], categoryOptionsList: any[], planOptionsList: any[], timezone: string, fa: boolean, d?: DiscountItem): ModalForm {
  const selectedServers = d?.allowed_server_ids?.length ? d.allowed_server_ids : [];
  return {
    title: d ? 'Edit Discount Code' : 'Add Discount Code',
    action: d ? `/admin/discounts/${d.id}/edit` : '/admin/discounts/add',
    defaults: {
      discount_type: 'percent', max_uses: 1, per_user_limit: 1, ...d,
      allowed_server_ids: selectedServers, allowed_category_ids: d?.allowed_category_ids || [],
      allowed_plan_ids: d?.allowed_plan_ids || [], is_active: String(d?.is_active ?? true),
      expiry_mode: d?.expires_at ? 'at' : 'never', expires_at: d?.expires_at?.slice(0,19) || '',
    },
    fields: [
      { name: 'code', label: 'Code', required: true },
      { name: 'discount_type', label: 'Discount type', type: 'select', options: [{ value: 'percent', label: 'Percent (%)' }, { value: 'fixed', label: 'Toman amount' }] },
      { name: 'value', label: 'Discount value', type: 'number', required: true, placeholder: '20 for percent or 50000 for Toman' },
      { name: 'max_uses', label: 'Max uses', type: 'number', required: true },
      { name: 'per_user_limit', label: 'Per user limit', type: 'number', required: true },
      { name: 'is_active', label: 'Status', type: 'select', options: [
        {value: 'true', label: 'Active'}, {value: 'false', label: 'Inactive'},
      ] },
      { name: 'expiry_mode', label: 'Expiration', type: 'select', options: [
        {value: 'never', label: 'No expiration'}, {value: 'at', label: 'Set date and time'},
      ] },
      { name: 'expires_at', label: (fa ? 'زمان انقضا' : 'Expiration time') + ' (' + timezone + ')',
        type: 'datetime-local', step: 1, full: true, required: true, showWhen: {name: 'expiry_mode', value: 'at'} },
      { name: 'allowed_server_ids', label: 'Allowed servers for this discount', type: 'checkbox-group', options: serverOptionsList, full: true, placeholder: 'Leave empty to allow all servers' },
      { name: 'allowed_category_ids', label: 'Allowed categories (empty = all)', type: 'checkbox-group', options: categoryOptionsList, full: true },
      { name: 'allowed_plan_ids', label: 'Allowed plans (empty = all)', type: 'checkbox-group', options: planOptionsList, full: true }
    ]
  };
}

function resellerForm(r?: ResellerItem, servers: ServerItem[] = []): ModalForm {
  const billingDefaults = { billing_mode: r?.billing_mode || 'volume', wallet_adjustment_irt: 0, billing_operation_id: crypto.randomUUID(), billing_note: '' };
  const expiryDate = r?.expires_at ? String(r.expires_at).slice(0, 10) : '';
  const inboundOptionsByServer: Record<string, { value: string | number; label: string }[]> = {};
  for (const server of servers) {
    const rows = server.inbounds?.length ? server.inbounds : (server.inbound_ids || []).map((raw: any) => ({ id: Number(typeof raw === 'object' ? raw.id : raw), remark: '', protocol: '' }));
    inboundOptionsByServer[String(server.id)] = rows
      .filter((row: any) => Number(row.id) > 0 && row.enable !== false)
      .map((row: any) => ({ value: Number(row.id), label: `#${Number(row.id)} · ${row.remark || `Inbound ${Number(row.id)}`}${row.protocol ? ` (${row.protocol})` : ''}` }));
  }
  const groupOptionsByServer: Record<string, { value: string | number; label: string }[]> = {};
  for (const server of servers.filter(s=>s.server_type==='xui')) {
    groupOptionsByServer[String(server.id)] = [
      { value: '', label: 'No client group' },
      ...(server.client_groups || []).map((group) => ({ value: group.name, label: group.client_count == null ? group.name : `${group.name} (${group.client_count} clients)` })),
    ];
  }
  if (r?.server_id && r.group_name) {
    const key = String(r.server_id);
    const options = groupOptionsByServer[key] || [{ value: '', label: 'No client group' }];
    if (!options.some((option) => String(option.value) === r.group_name)) {
      options.push({ value: r.group_name, label: `${r.group_name} (current — refresh groups if unavailable)` });
    }
    groupOptionsByServer[key] = options;
  }
  const savedPolicies:Record<string,{mode:'manual'|'automatic';inbound_ids:number[];group_name?:string}>=r?.inbound_policies?JSON.parse(JSON.stringify(r.inbound_policies)):{};
  if(r?.server_id&&r.group_name&&!Object.hasOwn(savedPolicies[String(r.server_id)]||{},'group_name'))savedPolicies[String(r.server_id)]={...savedPolicies[String(r.server_id)],mode:savedPolicies[String(r.server_id)]?.mode||r.inbound_mode||'automatic',inbound_ids:savedPolicies[String(r.server_id)]?.inbound_ids||r.inbound_ids||[],group_name:r.group_name};
  for(const [sid,policy] of Object.entries(savedPolicies)){
    const options=groupOptionsByServer[sid];
    if(options&&policy.group_name&&!options.some(o=>o.value===policy.group_name))options.push({value:policy.group_name,label:policy.group_name+' (current)'});
  }
  const serverLabels=Object.fromEntries(servers.map(server=>[String(server.id),server.display_name||server.name]));
  const resellerServers = servers.filter((server) => ['reseller','all'].includes(server.scope||'') && (server.is_active || (r?.allowed_server_ids || []).includes(server.id)));
  const defaults = r ? { total_gb: r.total_bytes / 1024 ** 3, expires_at: expiryDate, allowed_server_ids: r.allowed_server_ids?.length ? r.allowed_server_ids : r.server_id ? [r.server_id] : [], server_id: r.server_id || 0, inbound_mode: r.inbound_mode || 'automatic', inbound_ids: r.inbound_ids || [], inbound_policies_json: JSON.stringify(Object.keys(savedPolicies).length ? savedPolicies : r.server_id && r.inbound_mode === 'manual' ? { [String(r.server_id)]: { mode: 'manual', inbound_ids: r.inbound_ids || [] } } : {}), group_name: r.group_name || '' } : { total_gb: 0, days: 30, allowed_server_ids: [], inbound_policies_json: '{}' };
  return {
    title: r ? 'Edit Reseller' : 'Add Reseller',
    action: r ? `/admin/resellers/${r.id}/edit` : '/admin/resellers/add',
    defaults: { ...defaults, ...billingDefaults },
    fields: r ? [
      { name:'billing_mode',label:'Current financial system',hidden:true},
      {name:'wallet_adjustment_irt',label:'Reseller wallet adjustment (Toman, + credit / - debit)',type:'number',showWhen:{name:'billing_mode',value:'payg'}},
      {name:'billing_note',label:'Reason for wallet adjustment',showWhen:{name:'billing_mode',value:'payg'}},
      {name:'billing_operation_id',label:'Operation ID',hidden:true},
      { name: 'total_gb', label: 'Prepaid GB balance (preserved in PAYG)', type: 'number', step:'any', required: true },
      { name: 'expires_at', label: 'Expiry date', type: 'date', required: false, full: true },
      { name: 'allowed_server_ids', label: 'Allowed servers — Sanaei / PasarGuard / MikroTik / OpenVPN (select multiple)', type: 'checkbox-group', required: true, options: resellerServers.map(server => ({ value: server.id, label: `${server.display_name || server.name} (${server.server_type})` })), full: true },
      { name: 'inbound_policies_json', label: 'Per-server inbound/group restrictions (choose for each selected server)', type: 'reseller-inbounds', optionsBy: { name: 'allowed_server_ids', map: inboundOptionsByServer }, groupOptionsBy:groupOptionsByServer,serverLabels, full: true }
    ] : [
      { name: 'billing_mode', label: 'Financial system', type: 'select', required: true, options: [{value:'volume',label:'Volume purchase'},{value:'payg',label:'Pay As You Go'}], full: true },

      { name: 'user_search', label: 'Find user from database', type: 'user-search', full: true },
      { name: 'telegram_id', label: 'Telegram numeric ID', type: 'number', min: '1', step: '1', required: true },
      { name: 'full_name', label: 'Full name' },
      { name: 'username', label: 'Telegram username' },
      { name: 'total_gb', label: 'Total GB', type: 'number', min: '0', step: 'any' },
      { name: 'days', label: 'Remaining days', type: 'number', min: '0', step: '1' },
      { name: 'allowed_server_ids', label: 'Allowed servers — Sanaei / PasarGuard / MikroTik / OpenVPN (select multiple)', type: 'checkbox-group', required: true, options: resellerServers.map(server => ({ value: server.id, label: `${server.display_name || server.name} (${server.server_type})` })), full: true },
      { name: 'inbound_policies_json', label: 'Per-server inbound/group restrictions', type: 'reseller-inbounds', optionsBy: { name: 'allowed_server_ids', map: inboundOptionsByServer }, groupOptionsBy:groupOptionsByServer,serverLabels, full: true }
    ]
  };
}
function serviceTypeForm(s?: ServiceTypeItem): ModalForm { return { title: s ? 'Edit Service Type' : 'Add Service Type', action: s ? '/admin/service-types/edit' : '/admin/service-types/add', defaults: s ? { key: s.key, name: s.value, badge_color: s.badge_color || '#2563eb', server_type: s.server_type_mode === 'manual' ? (s.server_type || 'xui') : 'auto' } : { server_type: 'auto', badge_color: '#2563eb' }, fields: [...(s ? [{ name: 'key', label: 'Key', type: 'text' as const, hidden: true }] : []), { name: 'name', label: 'Service name', required: true, full: true }, { name: 'badge_color', label: 'Service badge color', type: 'color', full: true }, { name: 'server_type', label: 'Backend provider', type: 'select', required: true, full: true, options: [{ value: 'auto', label: 'Auto detect — compatible with existing types' }, { value: 'v2ray', label: 'V2Ray — Sanaei / 3x-ui + PasarGuard' }, { value: 'xui', label: 'X-UI / 3x-ui / Sanaei (legacy mode)' }, { value: 'pasarguard', label: 'PasarGuard' }, {value:'nx',label:'NX Panel'}, {value:'rebecca',label:'Rebecca'}, { value: 'mikrotik', label: 'MikroTik / OpenVPN / L2TP' }] }] }; }
function settingsWebsiteForm(map: Record<string, string>, language: 'en' | 'fa' = 'en'): ModalForm {
  const s = (en: string, fa: string) => language === 'fa' ? fa : en;
  return {
    title: s('Website & SSL — Edit Setup','وب‌سایت و SSL — ویرایش راه‌اندازی'), action: '/admin/settings/website',
    defaults: {
      web_path: map.web_path || 'dbot',
      username: map.web_admin_username || 'admin',
      password: '',
    },
    fields: [
      { name: 'web_path', label: s('Web Path','مسیر وب'), required: true, placeholder: 'dbot-a1b2c3d4' },
      { name: 'username', label: s('Current Web Admin Username','نام کاربری فعلی مدیریت وب'), required: true },
      { name: 'password', label: s('New password — leave empty to keep current','رمز عبور جدید؛ برای حفظ رمز فعلی خالی بگذارید'), type: 'password' },
    ],
  };
}

function openvpnProfileForm(serverOptionsList: any[], p?: OpenVPNProfileItem): ModalForm { return { title: p ? 'Edit OpenVPN Profile' : 'Add OpenVPN Profile', action: p ? `/admin/openvpn-profiles/${p.id}/edit` : '/admin/openvpn-profiles/add', defaults: p || { server_id: 0, file_name: 'profile.ovpn' }, fields: [{ name: 'name', label: 'Profile name', required: true }, { name: 'server_id', label: 'Bind to MikroTik / Custom server', type: 'select', options: serverOptionsList }, { name: 'file_name', label: 'File name', required: true }, { name: 'file', label: 'Upload .ovpn file', type: 'file', placeholder: '.ovpn', full: true }, { name: 'content', label: 'OVPN content', type: 'textarea', required: !p, full: true, placeholder: 'Paste .ovpn file content here or upload a file above' }] }; }
function backupForm(): ModalForm { return { title: 'Backup Settings', action: '/admin/backup/save', defaults: { channel: '@dbot_backup_channel', time: '03:00' }, fields: [{ name: 'channel', label: 'Backup channel', required: true }, { name: 'time', label: 'Backup time', type: 'time', required: true }] }; }

function SkeletonGrid() { return <div className="cards4" role="status" aria-label="Loading" aria-busy="true"><div className="skeleton" /><div className="skeleton" /><div className="skeleton" /><div className="skeleton" /></div>; }
function EmptyState({ message }: { message: string }) { return <div className="empty" role="status">{message}</div>; }
function EmptyInline() { return <div className="muted">No items found.</div>; }
