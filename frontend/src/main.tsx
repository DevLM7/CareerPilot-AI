import { StrictMode, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { create } from 'zustand';
import { motion, useReducedMotion } from 'framer-motion';
import {
  Activity, BarChart3, Bell, BriefcaseBusiness, CalendarDays, ChevronRight, ClipboardCheck,
  Command, Compass, FileText, LayoutDashboard, Mail, Menu, Moon, Search, Settings as SettingsIcon,
  ShieldCheck, Sparkles, Sun, UsersRound, Workflow, Contact, Send, NotebookPen, Files,
} from 'lucide-react';
import '@fontsource-variable/inter';
import './styles.css';
import { api, type Profile, type Session, date, label, rememberSession, sessionExpired } from './api';
import { type Navigate, AnalyticsPage, Applications, Dashboard, Jobs } from './career';
import { EmailPage, Interviews, Recruiters, Resumes, Settings } from './workspace';
import { Automation } from './automation';
import { DraftQueue, Reports, Sales } from './recruitment';
import { ErrorText, Field, Loading, Modal, Notice, formValues, useData } from './ui';

const navigation = [
  { title: 'Workspace', links: [
    { id: 'dashboard', name: 'Dashboard', icon: LayoutDashboard },
    { id: 'jobs', name: 'Job Discovery', icon: Search },
    { id: 'command', name: 'AI Command Center', icon: Sparkles },
    { id: 'applications', name: 'Application Pipeline', icon: BriefcaseBusiness },
    { id: 'approvals', name: 'Approval Center', icon: ClipboardCheck },
  ] },
  { title: 'Career tools', links: [
    { id: 'resumes', name: 'Resume Studio', icon: FileText },
    { id: 'recruiters', name: 'Recruiter CRM', icon: UsersRound },
    { id: 'sales', name: 'Sales Navigator', icon: Contact },
    { id: 'outreach', name: 'Outreach Review', icon: Send },
    { id: 'email', name: 'Email Intelligence', icon: Mail },
    { id: 'interviews', name: 'Interview Center', icon: CalendarDays },
    { id: 'branding', name: 'LinkedIn Profile', icon: NotebookPen },
  ] },
  { title: 'Management', links: [
    { id: 'automation', name: 'Automation Studio', icon: Workflow },
    { id: 'reports', name: 'Report Imports', icon: Files },
    { id: 'analytics', name: 'Analytics', icon: BarChart3 },
    { id: 'settings', name: 'Settings', icon: SettingsIcon },
  ] },
];
const links = navigation.flatMap((group) => group.links);

function fromHash() {
  const [page, focus] = window.location.hash.slice(1).split('/');
  return { page: links.some((link) => link.id === page) ? page : 'dashboard', focus };
}

type WorkspaceState = {
  page: string;
  focus?: string;
  theme: 'dark' | 'light';
  menu: boolean;
  navigate: Navigate;
  toggleTheme: () => void;
  toggleMenu: () => void;
};

function initialTheme() {
  try { return localStorage.getItem('careerpilot-theme') === 'light' ? 'light' : 'dark'; }
  catch { return 'dark'; }
}

const useWorkspace = create<WorkspaceState>((set) => ({
  ...fromHash(),
  theme: initialTheme(),
  menu: false,
  navigate: (page, focus) => {
    const hash = `#${page}${focus ? `/${focus}` : ''}`;
    if (window.location.hash !== hash) window.location.hash = hash;
    set({ page, focus, menu: false });
    window.scrollTo(0, 0);
  },
  toggleTheme: () => set((state) => {
    const theme = state.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('careerpilot-theme', theme); } catch { /* Private browsing may disable storage. */ }
    return { theme };
  }),
  toggleMenu: () => set((state) => ({ menu: !state.menu })),
}));

const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: 5000, retry: false } } });

function Brand() {
  return <span className="brand"><span className="brand-icon"><Compass size={22} strokeWidth={2.15} /></span><span>CareerPilot <strong>AI</strong><small>Career workspace</small></span></span>;
}

function App() {
  const { theme } = useWorkspace();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const session = useQuery({ queryKey: ['session'], queryFn: () => api<Session>('/session').then(rememberSession), staleTime: 15000 });
  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  useEffect(() => {
    const expire = () => {
      queryClient.setQueryData(['session'], rememberSession({ authenticated: false, csrf: '' }));
      queryClient.removeQueries({ predicate: ({ queryKey }) => queryKey[0] !== 'session' });
      setError(new Error('Your session expired. Sign in again to continue.'));
    };
    window.addEventListener(sessionExpired, expire);
    return () => window.removeEventListener(sessionExpired, expire);
  }, []);

  async function authenticate(password?: string) {
    setError(undefined);
    setBusy(true);
    try {
      const data = await api<Session>('/session', password !== undefined ? 'POST' : 'DELETE', password !== undefined ? { password } : undefined);
      if (password === undefined) {
        await queryClient.cancelQueries();
        queryClient.setQueryData(['session'], rememberSession({ authenticated: false, csrf: '' }));
        queryClient.removeQueries({ predicate: ({ queryKey }) => queryKey[0] !== 'session' });
      } else queryClient.setQueryData(['session'], rememberSession(data));
    } catch (reason) { setError(reason); }
    finally { setBusy(false); }
  }

  if (session.isPending) return <div className="auth-screen"><Loading /></div>;
  if (session.error) return <div className="auth-screen"><main className="auth-card"><Brand /><h1>Workspace unavailable</h1><ErrorText error={session.error} /><button className="button primary" onClick={() => session.refetch()}>Try again</button></main></div>;
  if (!session.data?.authenticated) return <div className="auth-screen"><main className="auth-card">
    <Brand /><div><h1>Sign in to CareerPilot</h1><p>Enter the local password you chose while running setup.bat.</p></div>
    <form className="form-grid" onSubmit={(event) => authenticate(String(formValues(event).password))}>
      <Field label="Workspace password" wide><input name="password" type="password" autoComplete="current-password" required autoFocus /></Field>
      <ErrorText error={error} /><button className="button primary wide" disabled={busy}><ShieldCheck size={17} />{busy ? 'Signing in…' : 'Sign in'}</button>
    </form>
  </main></div>;
  return <Workspace logout={() => void authenticate()} error={error} />;
}

interface Notification { id: number | string; title: string; kind: string; due_at?: string }

function Workspace({ logout, error }: { logout: () => void; error: unknown }) {
  const { page, focus, theme, navigate, toggleTheme, menu, toggleMenu } = useWorkspace();
  const profile = useData<Profile>('/profile');
  const notices = useData<Notification[]>('/notifications', 60000);
  const [overlay, setOverlay] = useState<'search' | 'notices' | null>(null);
  const [search, setSearch] = useState('');
  const reduce = useReducedMotion();
  useEffect(() => {
    const hashChanged = () => useWorkspace.setState({ ...fromHash(), menu: false });
    const handleShortcut = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setSearch('');
        setOverlay('search');
      }
    };
    window.addEventListener('hashchange', hashChanged);
    window.addEventListener('keydown', handleShortcut);
    return () => {
      window.removeEventListener('hashchange', hashChanged);
      window.removeEventListener('keydown', handleShortcut);
    };
  }, []);
  const screen = links.find((link) => link.id === page)?.name ?? 'Dashboard';
  const name = profile.data?.name.trim();
  const initials = name ? name.split(/\s+/).slice(0, 2).map((part) => part[0]).join('').toUpperCase() : 'CP';
  const destinations = links.filter((link) => link.name.toLowerCase().includes(search.trim().toLowerCase()));
  const inViewport: Record<string, JSXElement> = {
    dashboard: <Dashboard navigate={navigate} />,
    jobs: <Jobs focus={focus} navigate={navigate} />,
    command: <Automation command focus={focus} navigate={navigate} />,
    applications: <Applications focus={focus} navigate={navigate} />,
    approvals: <Applications approval focus={focus} navigate={navigate} />,
    resumes: <Resumes navigate={navigate} />,
    recruiters: <Recruiters />,
    email: <EmailPage focus={focus} />,
    sales: <Sales focus={focus} navigate={navigate} />,
    outreach: <DraftQueue navigate={navigate} />,
    branding: <DraftQueue branding navigate={navigate} />,
    reports: <Reports navigate={navigate} />,
    interviews: <Interviews />,
    automation: <Automation focus={focus} navigate={navigate} />,
    analytics: <AnalyticsPage />,
    settings: <Settings theme={theme} toggleTheme={toggleTheme} logout={logout} />,
  };

  return <div className="shell">
    <a href="#workspace-content" className="skip-link" onClick={(event) => { event.preventDefault(); document.getElementById('workspace-content')?.focus(); }}>Skip to content</a>
    {menu && <button className="overlay-scrim" aria-label="Close navigation" onClick={toggleMenu} />}
    <aside className={`sidebar ${menu ? 'sidebar-open' : ''}`}>
      <button className="brand-button" onClick={() => navigate('dashboard')}><Brand /></button>
      <nav aria-label="Main navigation">
        {navigation.map((group) => <div className="nav-group" key={group.title}><p>{group.title}</p>{group.links.map(({ id, name: title, icon: Icon }) => <a href={`#${id}`} className={page === id ? 'current' : ''} aria-current={page === id ? 'page' : undefined} key={id} onClick={(event) => {
          if (event.metaKey || event.ctrlKey || event.shiftKey) return;
          event.preventDefault();
          navigate(id);
        }}><Icon size={17} strokeWidth={1.8} /><span>{title}</span>{page === id && <span className="nav-marker" />}</a>)}</div>)}
      </nav>
      <button className="profile-button" onClick={() => navigate('settings')}><span className="avatar">{initials}</span><span><b>{name || 'Candidate profile'}</b><small>Personal workspace</small></span><ChevronRight size={16} /></button>
    </aside>
    <div className="workspace">
      <header className="topbar">
        <div className="breadcrumb"><button className="icon-button mobile-menu" aria-label="Open navigation" aria-expanded={menu} onClick={toggleMenu}><Menu size={21} /></button><span>Workspace</span><ChevronRight size={15} /><strong>{screen}</strong></div>
        <div className="topbar-actions">
          <button className="search-button" onClick={() => { setSearch(''); setOverlay('search'); }}><Search size={16} /><span>Quick navigation</span><kbd><Command size={13} /> K</kbd></button>
          <button className="icon-button theme-button" aria-label={theme === 'dark' ? 'Use light mode' : 'Use dark mode'} onClick={toggleTheme}>{theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}</button>
          <button className="icon-button notification-button" aria-label={`Notifications${notices.data?.length ? ` (${notices.data.length})` : ''}`} onClick={() => setOverlay('notices')}><Bell size={18} />{Boolean(notices.data?.length) && <span className="notification-dot" />}</button>
        </div>
      </header>
      <main id="workspace-content" className="workspace-content" tabIndex={-1}>
        <ErrorText error={error} />
        <motion.div className="screen" key={`${page}:${focus ?? ''}`} initial={reduce ? false : { opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.18 }}>
          {inViewport[page]}
        </motion.div>
      </main>
      <footer className="footer"><span><Activity size={15} /> Local workspace</span><span>CareerPilot AI</span></footer>
    </div>
    {overlay === 'search' && <Modal title="Quick navigation" close={() => setOverlay(null)}>
      <label className="input-icon"><Search size={17} /><input autoFocus aria-label="Find a page" placeholder="Find a page…" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
      <div className="simple-list quick-results">{destinations.map(({ id, name: title, icon: Icon }) => <button className="job-line" key={id} onClick={() => { setOverlay(null); navigate(id); }}><Icon size={17} /><b>{title}</b><ChevronRight size={16} /></button>)}</div>
      {!destinations.length && <Notice>No pages match this search.</Notice>}
    </Modal>}
    {overlay === 'notices' && <Modal title="Notifications" close={() => setOverlay(null)}>
      <ErrorText error={notices.error} />{notices.isPending ? <Loading /> : notices.data?.length ? <ul className="timeline">{notices.data.map((item) => <li key={item.id}><b>{item.title}</b><span>{label(item.kind)}{item.due_at && ` · ${date(item.due_at)}`}</span></li>)}</ul> : <Notice>No notifications.</Notice>}
    </Modal>}
  </div>;
}

type JSXElement = ReturnType<typeof Dashboard>;
createRoot(document.getElementById('root')!).render(<StrictMode><QueryClientProvider client={queryClient}><App /></QueryClientProvider></StrictMode>);
