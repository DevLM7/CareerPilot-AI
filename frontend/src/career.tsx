import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import {
  Activity, ArrowUpRight, Bookmark, BriefcaseBusiness, CalendarDays, Check, ChevronRight,
  ClipboardCheck, Download, FileCheck2, FileText, List, MapPin, Plus, ScanSearch, Search,
  Send, Sparkles, SquareKanban, Target, TrendingUp, Trophy,
} from 'lucide-react';
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import {
  type Analytics, type Application, type Interview, type Job, type Performance, type Profile, type VerifiedAnswer, date, label, portalLink, pretty,
} from './api';
import { Badge, Empty, ErrorText, Field, Loading, Modal, Notice, OriginalLink, PageHead, Panel, formValues, useAction, useData } from './ui';
import { ResumeJobFinder } from './resume-search';

export type Navigate = (page: string, focus?: string) => void;
const emptyAnalysis = { discovered: 0, eligible: 0, prepared: 0, pending: 0, submitted: 0, interviews: 0, offers: 0, response_rate: 0, by_status: {}, by_source: {}, daily_activity: [] };
const percentage = (value: number) => `${Number.isFinite(value) ? Math.round(value) : 0}%`;
const score = (job: Job) => job.match?.score ?? -1;
const approvalStates = ['awaiting_approval'];
const isFixture = (job: Job) => job.source === 'fixture';
const jobPortals = [
  { id: 'linkedin', name: 'LinkedIn Jobs', search: (q: string, l: string) => `https://www.linkedin.com/jobs/search/?${new URLSearchParams({ keywords: q, location: l })}` },
  { id: 'indeed', name: 'Indeed', search: (q: string, l: string) => `https://in.indeed.com/jobs?${new URLSearchParams({ q, l })}` },
  { id: 'unstop', name: 'Unstop', search: () => 'https://unstop.com/jobs' },
  { id: 'naukri', name: 'Naukri', search: () => 'https://www.naukri.com/jobs-in-india' },
];
const sourceLabel = (key: string) => jobPortals.find(({ id }) => id === key)?.name ?? label(key);
const pageSize = 50;

function Company({ name, size = 'normal' }: { name: string; size?: 'normal' | 'large' }) {
  const sum = [...name].reduce((total, character) => total + character.charCodeAt(0), 0);
  return <span className={`company company-${sum % 5} ${size}`} aria-hidden="true">{name.trim()[0]?.toUpperCase() || '•'}</span>;
}

function JobLine({ job, select }: { job: Job; select: () => void }) {
  return <button className="job-line" onClick={select}>
    <Company name={job.company} />
    <span className="row-main"><b>{job.title}</b><small>{job.company}{job.location && ` · ${job.location}`}</small></span>
    {isFixture(job) && <Badge value="test fixture" tone="amber" />}
    {job.match && <span className="match-score">{percentage(job.match.score)}<small> match</small></span>}
    <ChevronRight size={16} />
  </button>;
}

const stats = [
  { key: 'discovered', title: 'Jobs discovered', text: 'Across connected sources', icon: ScanSearch, tone: 'violet', destination: 'jobs' },
  { key: 'eligible', title: 'Eligible opportunities', text: 'Meet known requirements', icon: Target, tone: 'blue', destination: 'jobs' },
  { key: 'prepared', title: 'Applications prepared', text: 'Role-specific application packs', icon: FileCheck2, tone: 'green', destination: 'applications' },
  { key: 'pending', title: 'Pending approvals', text: 'Ready for your review', icon: ClipboardCheck, tone: 'amber', destination: 'approvals' },
] as const;

function ActivityChart({ analytics }: { analytics: Analytics }) {
  const rows = [...(analytics.daily_activity ?? [])].map((point) => ({
    date: point.date, count: point.count ?? point.applications ?? point.prepared ?? 0,
  })).sort((a, b) => a.date.localeCompare(b.date));
  if (!rows.some((row) => row.count > 0)) return <div className="blank-chart"><div className="chart-lines" /><div className="blank-chart-label"><Activity size={22} /><b>No application activity yet</b><small>Activity will appear as you prepare and track applications.</small></div></div>;
  return <div className="chart" aria-label="Application activity by date">
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={rows} margin={{ left: -22, right: 12, top: 12, bottom: 6 }}>
        <defs><linearGradient id="activity-fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#9874ff" stopOpacity={0.4} /><stop offset="100%" stopColor="#9874ff" stopOpacity={0.015} /></linearGradient></defs>
        <CartesianGrid vertical={false} strokeDasharray="4 4" stroke="var(--line)" />
        <XAxis dataKey="date" tickLine={false} axisLine={false} fontSize={12} tick={{ fill: 'var(--muted)' }} tickFormatter={(value) => date(value).split(',')[0]} />
        <YAxis allowDecimals={false} axisLine={false} tickLine={false} fontSize={12} tick={{ fill: 'var(--muted)' }} />
        <Tooltip labelFormatter={(value) => date(String(value))} contentStyle={{ background: 'var(--surface)', borderColor: 'var(--line)', borderRadius: 10 }} />
        <Area type="monotone" dataKey="count" name="Applications" stroke="#a388ff" strokeWidth={2} fill="url(#activity-fill)" />
      </AreaChart>
    </ResponsiveContainer>
  </div>;
}

export function Dashboard({ navigate }: { navigate: Navigate }) {
  const recruitment = useData<{ outreach_to_review: number; leads_with_jobs: number; last_report: string | null }>('/recruitment/summary');
  const analytics = useData<Analytics>('/analytics');
  const profile = useData<Profile>('/profile');
  const jobs = useData<Job[]>('/jobs');
  const interviews = useData<Interview[]>('/interviews');
  const summary = analytics.data;
  const recommendations = [...(jobs.data ?? [])].filter((job) => !isFixture(job) && !job.expired && job.match && job.match.recommended !== false && job.match.eligibility !== 'ineligible').sort((a, b) => score(b) - score(a)).slice(0, 4);
  const upcoming = (interviews.data ?? []).filter((interview) => interview.scheduled_at && new Date(interview.scheduled_at) >= new Date()).sort((a, b) => String(a.scheduled_at).localeCompare(String(b.scheduled_at))).slice(0, 4);
  const name = profile.data?.name.trim().split(/\s+/)[0];
  return <>
    <PageHead title={name ? `Welcome, ${name}` : 'Dashboard'} description="Your job search, applications, and next steps in one place." />
    <section className="hero">
      <div className="hero-art" aria-hidden="true">
        <div className="orbit orbit-a"><i /></div><div className="orbit orbit-b"><i /></div><div className="orbit orbit-c"><i /></div>
        <div className="orbit-core"><Target size={68} strokeWidth={1.15} /></div>
      </div>
      <div className="hero-content"><span className="hero-label"><Sparkles size={15} /> CareerPilot AI</span>
        <h2>Find your next opportunity</h2>
        <p>Discover relevant roles, compare them against your profile, and get your application ready to review.</p>
        <div className="button-row"><button className="button primary" onClick={() => navigate('jobs')}><Search size={17} /> Explore jobs</button>
          <button className="button hero-secondary" onClick={() => navigate('command')}><Sparkles size={17} /> AI Command Center</button></div>
      </div>
    </section>
    <ErrorText error={analytics.error || profile.error || jobs.error || interviews.error} />
    <div className="stat-grid">{stats.map(({ key, title, text, icon: Icon, tone, destination }) =>
      <button className="stat" key={key} onClick={() => navigate(destination, key === 'eligible' ? 'eligible' : undefined)}>
        <span className={`stat-icon ${tone}`}><Icon size={19} /></span><ArrowUpRight size={15} className="stat-arrow" />
        <span className="stat-title">{title}</span><strong>{summary?.[key] ?? '—'}</strong><small>{text}</small>
      </button>)}</div>
    <div className="dashboard-grid">
      <Panel title="Recommended opportunities" description="Ranked against your career profile" action={<button className="text-button" onClick={() => navigate('jobs')}>View job feed <ChevronRight size={15} /></button>}>
        {jobs.isPending ? <Loading /> : recommendations.length ? <div className="job-lines">{recommendations.map((job) => <JobLine key={job.id} job={job} select={() => navigate('jobs', String(job.id))} />)}</div> :
          <Empty title="No recommendations yet" action={<button className="button secondary" onClick={() => navigate('jobs', 'sync')}><Plus size={17} /> Add opportunities</button>}>Import jobs from a public board or add a listing to start matching.</Empty>}
      </Panel>
      <Panel title="Application activity" description="Daily application records" action={<button className="text-button" onClick={() => navigate('analytics')}>Analytics <ChevronRight size={15} /></button>}>
        {analytics.isPending ? <Loading /> : <ActivityChart analytics={summary ?? emptyAnalysis} />}
        <div className="chart-footer"><span><Send size={14} /> Submitted <strong>{summary?.submitted ?? '—'}</strong></span><span><Trophy size={14} /> Offers <strong>{summary?.offers ?? '—'}</strong></span><span><TrendingUp size={14} /> Response <strong>{summary ? percentage(summary.response_rate) : '—'}</strong></span></div>
      </Panel>
      <Panel title="Upcoming interviews" description="Scheduled conversations" action={<button className="text-button" onClick={() => navigate('interviews')}>Interview Center <ChevronRight size={15} /></button>}>
        {upcoming.length ? <div className="simple-list">{upcoming.map((interview) => <button className="job-line" key={interview.id} onClick={() => navigate('interviews')}><CalendarDays size={19} /><span className="row-main"><b>{interview.title}</b><small>{date(interview.scheduled_at)} · {label(interview.kind)}</small></span><ChevronRight size={16} /></button>)}</div> :
          <Empty title="No upcoming interviews">Scheduled interviews will appear here.</Empty>}
      </Panel>
      <Panel title="Recruitment workspace" action={<span className="stat-icon violet"><Sparkles size={17} /></span>}>
        <div className="simple-list onboarding">
          <button className="job-line" onClick={() => navigate('automation', 'recruitment_manager')}><Activity size={18} /><span className="row-main"><b>Run recruitment manager</b><small>Match opportunities and prepare applications</small></span><ChevronRight size={16} /></button>
          <button className="job-line" onClick={() => navigate('sales')}><Target size={18} /><span className="row-main"><b>Work with recruiters</b><small>{recruitment.data?.leads_with_jobs ?? '—'} leads linked to opportunities</small></span><ChevronRight size={16} /></button>
          <button className="job-line" onClick={() => navigate('outreach')}><Send size={18} /><span className="row-main"><b>Review outreach</b><small>{recruitment.data?.outreach_to_review ?? '—'} drafts awaiting review</small></span><ChevronRight size={16} /></button>
          <button className="job-line" onClick={() => navigate('reports')}><FileText size={18} /><span className="row-main"><b>Import a report</b><small>{recruitment.data?.last_report ?? 'Daily discovery and email reports'}</small></span><ChevronRight size={16} /></button>
        </div>
      </Panel>
    </div>
  </>;
}

export function Jobs({ focus, navigate }: { focus?: string; navigate: Navigate }) {
  const savedSearches = useData<{ id: number; name: string; filters: Record<string, string> }[]>('/saved-searches');
  const [query, setQuery] = useState('');
  const [source, setSource] = useState('');
  const [location, setLocation] = useState('');
  const [year, setYear] = useState('');
  const [salary, setSalary] = useState('');
  const [savedId, setSavedId] = useState('');
  const [filter, setFilter] = useState(focus === 'eligible' ? 'eligible' : focus === 'test' ? 'test' : 'all');
  const [ordering, setOrdering] = useState('match');
  const [searchTerms, setSearchTerms] = useState({ query: '', location: '' });
  useEffect(() => {
    const timer = window.setTimeout(() => setSearchTerms({ query: query.trim(), location: location.trim() }), 250);
    return () => window.clearTimeout(timer);
  }, [query, location]);
  const knownSources = useData<string[]>('/job-sources');
  const filters = new URLSearchParams({ limit: String(pageSize + 1), sort: ordering === 'match' ? 'match' : 'recent' });
  if (searchTerms.query) filters.set('q', searchTerms.query);
  if (searchTerms.location) filters.set('location', searchTerms.location);
  if (filter === 'test') filters.set('source', 'fixture');
  else if (source) filters.set('source', source);
  if (year.length === 4) filters.set('graduation_year', year);
  if (/^\d+$/.test(salary)) filters.set('min_salary', salary);
  if (filter === 'shortlisted') filters.set('shortlisted', 'true');
  else if (!['all', 'test'].includes(filter)) filters.set('eligibility', filter);
  const filterKey = filters.toString();
  const [page, setPage] = useState({ key: '', index: 0 });
  const pageIndex = page.key === filterKey ? page.index : 0;
  const jobs = useData<Job[]>(`/jobs?${filterKey}&offset=${pageIndex * pageSize}`);
  const [selected, setSelected] = useState<number | undefined>(Number(focus) || undefined);
  const focusedResume = /^resume-(\d+)$/.exec(focus ?? '')?.[1];
  const [finding, setFinding] = useState(Boolean(focusedResume) || focus === 'resume-search');
  const [dialog, setDialog] = useState<'add' | 'sync' | 'save-search' | null>(focus === 'sync' ? 'sync' : null);
  const [importSource, setImportSource] = useState('manual');
  const [update, setUpdate] = useState('');
  const action = useAction<{ id?: number; imported?: number; received?: number }>((data, operation) => {
    if (operation.path.endsWith('/prepare') && data?.id) navigate('approvals', String(data.id));
    if (operation.path === '/integrations/sync') setUpdate(`Imported ${data.imported ?? 0} new listings from ${data.received ?? 0} received.`);
    if (operation.path === '/saved-searches' && data.id) { setSavedId(String(data.id)); setUpdate('Search saved.'); }
    if (operation.method === 'DELETE') { setSavedId(''); setUpdate('Saved search removed.'); }
    if (operation.path === '/jobs' && data.id) setSelected(data.id);
    setDialog(null);
  });
  const allJobs = jobs.data ?? [];
  const jobDetail = useData<Job>(`/jobs/${selected}`, undefined, selected !== undefined);
  const selectedJob = jobDetail.data ?? allJobs.find((job) => job.id === selected);
  const matching = allJobs.slice(0, pageSize);
  const sourceOptions = [...new Set([...jobPortals.map(({ id }) => id), ...(knownSources.data ?? []), ...allJobs.map(({ source }) => source)])]
    .filter((name) => name !== 'fixture');

  function loadSearch(id: string) {
    setSavedId(id);
    const filters = savedSearches.data?.find((item) => String(item.id) === id)?.filters;
    if (!filters) return;
    setQuery(filters.query ?? '');
    setSource(filters.source ?? '');
    setLocation(filters.location ?? '');
    setYear(filters.year ?? '');
    setSalary(filters.salary ?? '');
    setFilter(filters.filter ?? 'all');
    setOrdering(filters.ordering ?? 'match');
  }

  function saveListing(event: FormEvent<HTMLFormElement>) {
    const { posted_at, ...values } = formValues(event);
    action.mutate({ path: '/jobs', body: { ...values, source: importSource, ...(posted_at ? { posted_at: `${posted_at}T00:00:00Z` } : {}) } });
  }

  return <>
    <PageHead title="Job Discovery" description="Find live opportunities that match your resume and shortlist the roles you want to pursue.">
      <button className="button secondary" onClick={() => { action.reset(); setImportSource('manual'); setDialog('add'); }}><Plus size={17} /> Add listing</button>
      <button className="button secondary" onClick={() => { action.reset(); setDialog('sync'); }}><ScanSearch size={17} /> Sync job board</button>
      <button className="button primary" onClick={() => setFinding(true)}><Sparkles size={17} /> Find jobs from resume</button>
    </PageHead>
    {update && <Notice>{update}</Notice>}{!dialog && <ErrorText error={jobs.error || jobDetail.error || savedSearches.error || action.error} />}
    <div className="toolbar filter-bar">
      <label className="input-icon"><Search size={17} /><input aria-label="Search job feed" placeholder="Search roles, companies, or skills" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
      <input aria-label="Filter jobs by location" placeholder="Location" value={location} onChange={(event) => setLocation(event.target.value)} />
      <select aria-label="Filter jobs by source" value={source} disabled={filter === 'test'} onChange={(event) => setSource(event.target.value)}><option value="">All sources</option>{sourceOptions.map((name) => <option value={name} key={name}>{sourceLabel(name)}</option>)}</select>
      <select aria-label="Sort jobs" value={ordering} onChange={(event) => setOrdering(event.target.value)}><option value="match">Best match</option><option value="latest">Most recent</option></select>
    </div>
    <details className="details-card">
      <summary>Manual portal tools</summary>
      <div className="section-rows">{jobPortals.map((portal) => <div key={portal.id}>
        <b>{portal.name}</b><div className="button-row">
          <OriginalLink href={portal.search(query.trim(), location.trim())}>Open {portal.name}</OriginalLink>
          <button className="button secondary" onClick={() => { action.reset(); setImportSource(portal.id); setDialog('add'); }}>Import from {portal.name}</button>
        </div>
      </div>)}</div>
    </details>
    <details className="details-card"><summary>More filters and saved searches</summary>
      <div className="toolbar">
        <input aria-label="Required graduation year" type="number" min="1900" max="2200" placeholder="Graduation year" value={year} onChange={(event) => setYear(event.target.value)} />
        <input aria-label="Minimum advertised salary" type="number" min="0" placeholder="Minimum salary" value={salary} onChange={(event) => setSalary(event.target.value)} />
        <select aria-label="Saved searches" value={savedId} onChange={(event) => loadSearch(event.target.value)}><option value="">Saved searches</option>{savedSearches.data?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
        <button className="button secondary" onClick={() => { action.reset(); setDialog('save-search'); }}><Bookmark size={16} /> Save search</button>
        {savedId && <button className="button danger" onClick={() => { if (window.confirm('Remove this saved search?')) action.mutate({ path: `/saved-searches/${savedId}`, method: 'DELETE' }); }}>Remove saved search</button>}
      </div>
    </details>
    <div className="tabs" aria-label="Job categories">{[['all', 'All jobs'], ['shortlisted', 'Shortlisted'], ['eligible', 'Eligible'], ['uncertain', 'Needs review'], ['ineligible', 'Ineligible'], ['test', 'Test fixtures']].map(([key, title]) =>
      <button key={key} className={filter === key ? 'active' : ''} aria-pressed={filter === key} onClick={() => { setFilter(key); setSource(''); }}>{title}</button>)}</div>
    <Panel title={matching.length ? `Opportunities ${pageIndex * pageSize + 1}–${pageIndex * pageSize + matching.length}` : 'Opportunities'}>
      {jobs.isPending ? <Loading /> : matching.length ? <div className="job-lines">{matching.map((job) => <JobLine key={job.id} job={job} select={() => { action.reset(); setSelected(job.id); }} />)}</div> :
        <Empty title="No listings on this page">Adjust the filters, sync a supported company board, or import a listing.</Empty>}
      {(pageIndex > 0 || allJobs.length > pageSize) && <div className="button-row">
        <button className="button secondary" disabled={pageIndex === 0 || jobs.isPending} onClick={() => setPage({ key: filterKey, index: pageIndex - 1 })}>Previous page</button>
        <button className="button secondary" disabled={allJobs.length <= pageSize || jobs.isPending} onClick={() => setPage({ key: filterKey, index: pageIndex + 1 })}>Next page</button>
      </div>}
    </Panel>
    {finding && <ResumeJobFinder initialResume={focusedResume ? Number(focusedResume) : undefined}
      close={() => setFinding(false)} openResumes={() => navigate('resumes')} selectJob={(id) => {
        setFinding(false);
        action.reset();
        setSelected(id);
      }} />}
    {selectedJob && !dialog && !finding && <JobDetail job={selectedJob} close={() => { setSelected(undefined); action.reset(); }} action={action} />}
    {dialog && <Modal title={dialog === 'sync' ? 'Sync a public job board' : dialog === 'save-search' ? 'Save job search' : 'Add a job listing'} close={() => setDialog(null)}>
      {dialog === 'save-search' ? <form className="form-grid" onSubmit={(event) => action.mutate({ path: '/saved-searches', body: { ...formValues(event), filters: { query, source, location, year, salary, filter, ordering } } })}>
        <Field label="Search name" wide><input name="name" required maxLength={150} /></Field><ErrorText error={action.error} /><button className="button primary wide" disabled={action.isPending}>Save search</button>
      </form> : dialog === 'sync' ? <form className="form-grid" onSubmit={(event) => action.mutate({ path: '/integrations/sync', body: formValues(event) })}>
        <Field label="Source"><select name="source"><option value="greenhouse">Greenhouse</option><option value="lever">Lever</option><option value="ashby">Ashby</option></select></Field>
        <Field label="Company board slug"><input name="board" placeholder="company-name" required pattern="[A-Za-z0-9_-]+" /></Field><ErrorText error={action.error} />
        <button className="button primary wide" disabled={action.isPending}><ScanSearch size={17} /> {action.isPending ? 'Syncing…' : 'Sync listings'}</button>
      </form> : <form className="form-grid" onSubmit={saveListing}>
        <Field label="Job portal" wide><select value={importSource} onChange={(event) => setImportSource(event.target.value)}><option value="manual">Detect from link</option>{jobPortals.map((portal) => <option value={portal.id} key={portal.id}>{portal.name}</option>)}</select></Field>
        <Field label="Job title"><input name="title" required /></Field><Field label="Company"><input name="company" required /></Field>
        <Field label="Location"><input name="location" /></Field><Field label="Date posted"><input name="posted_at" type="date" /></Field>
        <Field label="Original listing URL" wide><input name="url" type="url" required /></Field>
        <Field label="Job description" wide><textarea name="description" rows={6} placeholder="Paste the posting text for a better match" /></Field><ErrorText error={action.error} />
        <button className="button primary wide" disabled={action.isPending}>Add and match listing</button>
      </form>}
    </Modal>}
  </>;
}

function JobDetail({ job, close, action }: { job: Job; close: () => void; action: ReturnType<typeof useAction<{ id?: number; imported?: number; received?: number }>> }) {
  const research = useData<Record<string, unknown>>(`/jobs/${job.id}/research`, undefined, false);
  return <Modal title="Opportunity details" close={close}>
    <div className="detail-summary"><Company name={job.company} size="large" /><div><h2>{job.title}</h2><p>{job.company} {job.location && <><MapPin size={14} />{job.location}</>}</p></div></div>
    <div className="button-row detail-badges"><Badge value={job.source} />{job.match && <><Badge value={job.match.eligibility} /><span className="match-score">{percentage(job.match.score)} match</span></>}{isFixture(job) && <Badge value="test fixture" tone="amber" />}{job.expired && <Badge value="expired" />}</div>
    {job.match && <div className="detail-columns">
      <section><h3>Matching skills</h3><p>{job.match.matching_skills.join(', ') || 'No verified matches recorded.'}</p></section>
      <section><h3>Missing skills</h3><p>{job.match.missing_skills.join(', ') || 'No missing skills identified.'}</p></section>
      <section><h3>Why it matches</h3><ul>{job.match.reasons.map((item) => <li key={item}>{item}</li>)}</ul></section>
      <section><h3>Application risks</h3><p>{job.match.risks.join(' ') || 'No risks flagged by matching.'}</p></section>
      <section><h3>Confidence</h3><p>{String(job.match.confidence ?? '—')}</p></section>
      <section><h3>Suggested strategy</h3><p>{job.match.strategy ?? 'Review the listing and its eligibility.'}</p></section>
    </div>}
    {!isFixture(job) && <JobRequirements job={job} />}
    {job.salary_min !== undefined && job.salary_min !== null && <p>Published compensation {new Intl.NumberFormat().format(job.salary_min)}{job.salary_max !== undefined && job.salary_max !== null ? ` to ${new Intl.NumberFormat().format(job.salary_max)}` : ''} {job.currency}</p>}
    <h3>Description</h3><p className="pre-text detail-description">{job.description || 'No description available.'}</p>
    <div className="button-row"><button type="button" className="button secondary" onClick={() => research.refetch()} disabled={research.isFetching}>Review company signals</button><OriginalLink href={portalLink(job.url)}>Original listing</OriginalLink></div>
    <ErrorText error={research.error || action.error} />
    {research.data && <div className="details-card"><h3>Company signals</h3>{Object.entries(research.data).map(([key, value]) => <p key={key}><b>{label(key)}</b> {Array.isArray(value) ? value.join(', ') : pretty(value)}</p>)}</div>}
    <div className="modal-footer button-row"><button className="button secondary" disabled={action.isPending} onClick={() => action.mutate({ path: `/jobs/${job.id}/shortlist`, body: { shortlisted: !job.shortlisted } })}><Bookmark size={16} />{job.shortlisted ? 'Remove shortlist' : 'Shortlist'}</button>
      <button className="button primary" disabled={action.isPending || job.expired || job.match?.eligibility === 'ineligible'} onClick={() => action.mutate({ path: `/jobs/${job.id}/prepare` })}><Sparkles size={16} />Prepare application</button></div>
  </Modal>;
}

function JobRequirements({ job }: { job: Job }) {
  const requirements = job.requirements ?? {};
  const action = useAction();
  return <details className="details-card"><summary>Review mandatory requirements</summary>
    <form className="form-grid" onSubmit={(event) => {
      const values = formValues(event);
      action.mutate({ path: `/jobs/${job.id}/requirements`, method: 'PUT', body: {
        ...values,
        graduation_year: values.graduation_year ? Number(values.graduation_year) : null,
        deadline: values.deadline || null, start_date: values.start_date || null,
        duration_months: values.duration_months ? Number(values.duration_months) : null,
        min_years_experience: values.min_years_experience ? Number(values.min_years_experience) : null,
        skills: String(values.skills).split(',').map((item) => item.trim()).filter(Boolean),
        reviewed: Boolean(values.reviewed),
      } });
    }}>
      <Field label="Required graduation year"><input name="graduation_year" type="number" min="1900" max="2200" defaultValue={requirements.graduation_year} /></Field>
      <Field label="Required degree"><input name="degree" defaultValue={requirements.degree} /></Field>
      <Field label="Application deadline"><input type="date" name="deadline" defaultValue={requirements.deadline ?? ''} /></Field>
      <Field label="Required start date"><input type="date" name="start_date" defaultValue={requirements.start_date ?? ''} /></Field>
      <Field label="Duration in months"><input type="number" name="duration_months" min="1" max="60" defaultValue={requirements.duration_months ?? ''} /></Field>
      <Field label="Minimum years of experience"><input name="min_years_experience" type="number" step="0.1" min="0" max="100" defaultValue={requirements.min_years_experience} /></Field>
      <Field label="Required location"><input name="location" defaultValue={requirements.location} /></Field>
      <Field label="Work authorization"><input name="work_authorization" defaultValue={requirements.work_authorization} /></Field>
      <Field label="Mandatory skills (comma separated)"><input name="skills" defaultValue={requirements.skills?.join(', ')} /></Field>
      <label className="check wide"><input name="reviewed" type="checkbox" defaultChecked={requirements.reviewed} />I reviewed the listing’s mandatory requirements.</label>
      <ErrorText error={action.error} />{action.isSuccess && <Notice>Requirements saved.</Notice>}
      <button className="button secondary wide" disabled={action.isPending}>Save requirements</button>
    </form>
  </details>;
}

const lanes = [
  ['Preparation', ['discovered', 'analyzed', 'shortlisted', 'documents_prepared', 'awaiting_approval', 'approved', 'form_preparation', 'ready_for_submission']],
  ['Submitted', ['submitted', 'confirmation_received', 'under_review']],
  ['In progress', ['assessment', 'interview']],
  ['Closed', ['offer', 'rejected', 'withdrawn', 'expired', 'approval_rejected']],
  ['Needs attention', ['blocked', 'requires_information', 'requires_authentication', 'manual_action_required', 'duplicate', 'failed', 'retry_scheduled']],
] as const;

export function Applications({ approval = false, focus, navigate }: { approval?: boolean; focus?: string; navigate: Navigate }) {
  const [selected, setSelected] = useState(Number(focus) || undefined);
  const [mode, setMode] = useState('table');
  const [showHistory, setShowHistory] = useState(false);
  const [fixtures, setFixtures] = useState(false);
  const [selectedDrafts, setSelectedDrafts] = useState<Record<number, string>>({});
  const [batchReview, setBatchReview] = useState(false);
  const batch = useAction(() => { setBatchReview(false); setSelectedDrafts({}); });
  const apps = useData<Application[]>(fixtures ? '/applications?include_fixture=true' : '/applications');
  const appDetail = useData<Application>(`/applications/${selected}`, undefined, selected !== undefined);
  const rows = (apps.data ?? []).filter((app) => (fixtures === isFixture(app.job)) && (!approval || (showHistory ? Boolean(app.approval_history?.length) : approvalStates.includes(app.status))));
  const selectedApp = appDetail.data ?? (apps.data ?? []).find((app) => app.id === selected);
  const reviewing = approval && !showHistory;
  const drafts = rows.filter((app) => selectedDrafts[app.id] === app.content_hash);
  return <>
    <PageHead title={approval ? 'Approval Center' : 'Application Pipeline'}
      description={approval ? 'Review the prepared content before approving each application.' : 'Monitor application stages, follow-ups, and submission evidence.'}>
      {reviewing && drafts.length > 0 && <button className="button primary" onClick={() => { batch.reset(); setBatchReview(true); }}><Check size={16} /> Review selected ({drafts.length})</button>}
      <button className="button secondary" aria-pressed={fixtures} onClick={() => { setFixtures(!fixtures); setSelectedDrafts({}); }}>{fixtures ? 'Show real applications' : 'Show test fixtures'}</button>
      {approval ? <button className="button secondary" onClick={() => { setShowHistory(!showHistory); setSelectedDrafts({}); }}>{showHistory ? 'Show pending' : 'Show history'}</button> :
        <div className="segmented"><button aria-pressed={mode === 'table'} onClick={() => setMode('table')}><List size={17} /> Table</button><button aria-pressed={mode === 'board'} onClick={() => setMode('board')}><SquareKanban size={17} /> Board</button></div>}
    </PageHead>
    <ErrorText error={apps.error || appDetail.error} />
    {apps.isPending ? <Loading /> : !rows.length ? <Panel title={approval ? 'Review queue' : 'Applications'}>
      <Empty title={approval ? 'No approvals waiting' : 'No applications yet'} action={<button className="button secondary" onClick={() => navigate('jobs')}>Explore job listings</button>}>Prepare a listing to create a record and review its documents here.</Empty>
    </Panel> : mode === 'board' ? <div className="kanban">
      {lanes.map(([title, statuses]) => <section key={title}><h2>{title}</h2>{rows.filter((app) => (statuses as readonly string[]).includes(app.status)).map((app) => <button className="kanban-card" key={app.id} onClick={() => setSelected(app.id)}><b>{app.job.title}</b><small>{app.job.company}</small><Badge value={app.status} /></button>)}</section>)}
    </div> : <Panel title={approval ? (showHistory ? 'Approval history' : 'Review queue') : 'Applications'}>
      <div className="table-scroll"><table><thead><tr>{reviewing && <th><span className="visually-hidden">Select drafts</span></th>}<th>Role</th><th>Status</th><th>Updated</th><th><span className="visually-hidden">Open details</span></th></tr></thead><tbody>{rows.map((app) => <tr key={app.id}>
        {reviewing && <td><input type="checkbox" aria-label={`Select ${app.job.title} at ${app.job.company}`} checked={selectedDrafts[app.id] === app.content_hash} onChange={(event) => {
          const checked = event.target.checked;
          setSelectedDrafts((previous) => {
            const next = { ...previous };
            if (checked) next[app.id] = app.content_hash;
            else delete next[app.id];
            return next;
          });
        }} /></td>}
        <td><div className="cell-title"><Company name={app.job.company} /><span><b>{app.job.title}</b><small>{app.job.company}{isFixture(app.job) ? ' · Test fixture' : ''}</small></span></div></td>
        <td><Badge value={app.status} /></td><td>{date(app.updated_at)}</td><td><button className="text-button" onClick={() => setSelected(app.id)}>Review <ChevronRight size={15} /></button></td>
      </tr>)}</tbody></table></div>
    </Panel>}
    {selectedApp && <ApplicationDetail app={selectedApp} close={() => setSelected(undefined)} navigate={navigate} />}
    {batchReview && <Modal title="Review selected applications" close={() => setBatchReview(false)}>
      {drafts.map((app) => <details className="details-card" key={app.id}><summary>{app.job.title} · {app.job.company}</summary>
        <h3>Cover letter</h3><p className="pre-text">{app.content.cover_letter}</p><h3>Resume</h3><p className="pre-text">{app.content.resume_text}</p>
        <h3>Screening answers</h3><pre className="pre-text">{pretty(app.content.answers)}</pre>
      </details>)}
      <form className="form-grid" onSubmit={(event) => {
        const values = formValues(event);
        if (!values.reviewed || !drafts.length) return;
        batch.mutate({ path: '/applications/approve-batch', body: { approvals: Object.fromEntries(drafts.map((app) => [app.id, selectedDrafts[app.id]])), confirm_sensitive: Boolean(values.confirm_sensitive) } });
      }}>
        <label className="check wide"><input type="checkbox" name="reviewed" required />I reviewed these versions and approve their contents.</label>
        <label className="check wide"><input type="checkbox" name="confirm_sensitive" />I verified any sensitive answers included in these applications.</label>
        <ErrorText error={batch.error} />
        <button className="button primary wide" disabled={batch.isPending || !drafts.length}><Check size={17} />Approve {drafts.length} versions</button>
      </form>
    </Modal>}
  </>;
}

function ApplicationDetail({ app, close, navigate }: { app: Application; close: () => void; navigate: Navigate }) {
  const detail = useData<Application>(`/applications/${app.id}`);
  const record = detail.data ?? app;
  const [status, setStatus] = useState('');
  const [confirmedSensitive, setConfirmedSensitive] = useState(false);
  const [editError, setEditError] = useState<Error>();
  const action = useAction();
  const content = record.content;
  const canApprove = approvalStates.includes(record.status);
  const fixture = isFixture(record.job);
  const verifiedAnswers = useData<VerifiedAnswer[]>('/answers', undefined, !fixture && canApprove);
  const transitions = (record.available_transitions ?? []).filter((item) => !fixture || item !== 'submitted');
  const requiresEvidence = ['submitted', 'confirmation_received', 'under_review', 'assessment', 'interview', 'offer', 'rejected'].includes(status);
  function edit(event: FormEvent<HTMLFormElement>) {
    const data = formValues(event);
    setEditError(undefined);
    try {
      const answers = JSON.parse(String(data.answers));
      if (Array.isArray(answers) || !answers || typeof answers !== 'object' || Object.values(answers).some((value) => typeof value !== 'string')) throw new Error();
      action.mutate({ path: `/applications/${record.id}`, method: 'PATCH', body: { content_hash: record.content_hash, cover_letter: data.cover_letter, answers } });
    } catch { setEditError(new Error('Enter screening answers as a JSON object with text answers.')); }
  }
  return <Modal title="Application review" close={close}>
    <div className="detail-summary"><Company name={record.job.company} size="large" /><div><h2>{record.job.title}</h2><p>{record.job.company}</p></div></div>
    <div className="button-row detail-badges"><Badge value={record.status} />{fixture && <Badge value="test fixture" tone="amber" />}{record.reference && <span>Reference {record.reference}</span>}</div>
    <details className="details-card" open><summary>Cover letter</summary><p className="pre-text">{content?.cover_letter || 'No cover letter recorded.'}</p></details>
    <details className="details-card"><summary>Prepared resume</summary><p className="pre-text">{content?.resume_text || 'No resume content recorded.'}</p></details>
    <details className="details-card"><summary>Screening answers</summary><pre className="pre-text">{pretty(content?.answers) || 'No answers recorded.'}</pre></details>
    <div className="button-row">
      {([['resume', 'Resume', content?.resume_text], ['cover-letter', 'Cover letter', content?.cover_letter]] as const).flatMap(([kind, title, text]) => text ?
        ['pdf', 'docx'].map((format) => <a key={`${kind}-${format}`} className="button secondary" href={`/api/applications/${record.id}/documents/${kind}/${format}`} download><Download size={15} />{title} {format.toUpperCase()}</a>) : [])}
    </div>
    {!!content?.requires_information?.length && <div className="notice"><ClipboardCheck size={17} /><span><b>Information needed</b> {content.requires_information.join(' · ')}</span></div>}
    <details className="details-card"><summary>Application timeline</summary>{record.timeline?.length ? <ul className="timeline">{record.timeline.map((event, index) => <li key={index}><b>{label(event.status ?? event.event ?? 'update')}</b><span>{date(event.created_at)}</span>{event.note && <p>{event.note}</p>}{event.evidence && <p>{event.evidence}</p>}</li>)}</ul> : <p>No recorded events.</p>}</details>
    {!!record.approval_history?.length && <details className="details-card"><summary>Approval history</summary><ul className="timeline">{record.approval_history.map((item) => <li key={item.id}><b>{label(item.decision)}</b><span>{date(item.created_at)} · Version {item.content_hash.slice(0, 10)}</span></li>)}</ul></details>}
    {['awaiting_approval', 'approved', 'requires_information', 'documents_prepared'].includes(record.status) && <details className="details-card">
      <summary>Edit draft content</summary><form className="form-grid" key={record.content_hash} onSubmit={edit}>
        <Field label="Cover letter" wide><textarea name="cover_letter" rows={6} defaultValue={content?.cover_letter} /></Field>
        <Field label="Screening answers (JSON)" wide><textarea name="answers" rows={4} defaultValue={pretty(content?.answers ?? {})} /></Field>
        <button className="button secondary wide" disabled={action.isPending}>Save revised draft</button>
      </form>
    </details>}
    {!!verifiedAnswers.data?.length && canApprove && <details className="details-card"><summary>Attach a verified answer</summary>
      <form className="form-grid" onSubmit={(event) => {
        const data = formValues(event);
        action.mutate({ path: `/applications/${record.id}/answers/${data.answer_id}`, body: { content_hash: record.content_hash } });
      }}>
        <Field label="Verified answer" wide><select name="answer_id" required><option value="">Choose an answer</option>{verifiedAnswers.data.map((item) => <option value={item.id} key={item.id}>{item.question}{item.sensitive ? ' (sensitive)' : ''}</option>)}</select></Field>
        <button className="button secondary wide" disabled={action.isPending}>Attach to this version</button>
      </form>
    </details>}
    <ErrorText error={detail.error || action.error || editError} />
    {canApprove && <label className="check"><input type="checkbox" checked={confirmedSensitive} onChange={(event) => setConfirmedSensitive(event.target.checked)} />I verified any sensitive answers included in this application.</label>}
    {canApprove && <div className="button-row modal-footer">
      <button className="button secondary" disabled={action.isPending} onClick={() => action.mutate({ path: `/applications/${record.id}/reject` })}>Reject draft</button>
      <button className="button primary" disabled={action.isPending} onClick={() => action.mutate({ path: `/applications/${record.id}/approve`, body: { content_hash: record.content_hash, confirm_sensitive: confirmedSensitive } })}><Check size={17} />Approve this version</button>
    </div>}
    {fixture && record.status === 'approved' && <button className="button primary" onClick={() => navigate('automation', `application_execution:${record.id}`)}>Open test execution workflow</button>}
    {['requires_information', 'approval_rejected'].includes(record.status) && <button className="button secondary" disabled={action.isPending} onClick={() => action.mutate({ path: `/jobs/${record.job_id}/prepare` })}>Prepare updated version</button>}
    <OriginalLink href={fixture ? undefined : portalLink(record.job.url)}>Open application portal</OriginalLink>
    {!!transitions.length && !canApprove && <details className="details-card"><summary>Record an application update</summary><form className="form-grid" onSubmit={(event) => action.mutate({ path: `/applications/${record.id}/transition`, body: formValues(event) })}>
      <Field label="Stage"><select name="status" required value={status} onChange={(event) => setStatus(event.target.value)}><option value="">Select a stage</option>{transitions.map((value) => <option key={value} value={value}>{label(value)}</option>)}</select></Field>
      <Field label="Confirmation reference"><input name="reference" required={status === 'submitted'} /></Field><Field label="Evidence" wide><input name="evidence" required={requiresEvidence} /></Field><Field label="Notes" wide><textarea name="note" rows={2} /></Field>
      <button className="button primary wide" disabled={action.isPending || !status}>Save update</button>
    </form></details>}
  </Modal>;
}

export function AnalyticsPage() {
  const query = useData<Analytics>('/analytics');
  const summary = query.data;
  return <>
    <PageHead title="Analytics" description="Review application outcomes, activity, and job-source coverage." />
    <ErrorText error={query.error} />
    {query.isPending ? <Loading /> : summary && <>
      <div className="stat-grid">{[
        ['Submitted', summary.submitted, Send], ['Interviews', summary.interviews, CalendarDays],
        ['Offers', summary.offers, Trophy], ['Response rate', percentage(summary.response_rate), TrendingUp],
      ].map(([title, value, Icon]) => {
        const StatIcon = Icon as typeof Send;
        return <div className="stat" key={String(title)}><span className="stat-icon violet"><StatIcon size={19} /></span><span className="stat-title">{String(title)}</span><strong>{String(value)}</strong></div>;
      })}</div>
      <div className="dashboard-grid"><Panel title="Application activity"><ActivityChart analytics={summary} /></Panel>
        <Panel title="Application funnel">
          <div className="progress-list">{[['Discovered', summary.discovered], ['Eligible', summary.eligible], ['Prepared', summary.prepared], ['Submitted', summary.submitted], ['Interviews', summary.interviews], ['Offers', summary.offers]].map(([name, count]) => <div key={name}><span>{name}</span><progress max={Math.max(summary.discovered, Number(count), 1)} value={Number(count)} aria-label={String(name)} /><b>{count}</b></div>)}</div>
        </Panel><Panel title="Application stages"><Counts data={summary.by_status} /></Panel><Panel title="Discovery sources"><Counts data={summary.by_source} /></Panel>
        <Panel title="Frequently missing skills"><Counts data={summary.missing_skills ?? {}} /></Panel>
        <Panel title="Interview conversion"><div className="panel-form"><strong>{percentage(summary.interview_conversion_rate ?? 0)}</strong><p className="muted">Share of submitted applications that reached interview stage.</p></div></Panel>
      </div>
      <div className="dashboard-grid">{([
        ['Platform performance', summary.source_stats], ['Role performance', summary.role_stats],
        ['Company outcomes', summary.company_stats], ['Resume performance', summary.resume_stats],
      ] as const).map(([title, data]) => <Panel title={title} key={title}><PerformanceTable data={data} /></Panel>)}</div>
    </>}
  </>;
}

function PerformanceTable({ data }: { data?: Record<string, Performance> }) {
  const rows = Object.entries(data ?? {});
  if (!rows.length) return <Empty title="No application records">Outcomes appear as applications progress.</Empty>;
  return <div className="table-scroll"><table><thead><tr><th>Group</th><th>Prepared</th><th>Submitted</th><th>Responses</th><th>Interviews</th></tr></thead><tbody>
    {rows.map(([name, item]) => <tr key={name}><td>{label(name)}</td><td>{item.prepared}</td><td>{item.submitted}</td><td>{item.responses}</td><td>{item.interviews}</td></tr>)}
  </tbody></table></div>;
}

function Counts({ data }: { data: Record<string, number> }) {
  const rows = Object.entries(data ?? {});
  return rows.length ? <ul className="counts">{rows.sort((a, b) => b[1] - a[1]).map(([name, count]) => <li key={name}><span>{label(name)}</span><b>{count}</b></li>)}</ul> : <Empty title="No records yet">Counts update as you use the workspace.</Empty>;
}
