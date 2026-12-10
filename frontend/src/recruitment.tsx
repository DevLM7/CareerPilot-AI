import { useState } from 'react';
import { date, label, portalLink, type Recruiter } from './api';
import type { Navigate } from './career';
import { Badge, Empty, ErrorText, Field, Loading, Modal, Notice, OriginalLink, PageHead, Panel, formValues, useAction, useData } from './ui';

const roleTypes = { connection: 'Connection note', inmail: 'InMail', internship_inquiry: 'Internship inquiry', referral: 'Referral request', introduction: 'Recruiter introduction', follow_up: 'Follow-up' };
const brandTypes = { headline: 'Headline', about: 'About', education: 'Education', experience: 'Experience', skills: 'Skills', projects: 'Project descriptions', certifications: 'Certifications', project_post: 'Project post' };
const filterNames = ['role', 'company', 'location', 'alumni'] as const;
type LeadFilter = typeof filterNames[number];
type Filters = Partial<Record<LeadFilter, string>>;
type Lead = Recruiter & { location?: string; alumni?: string };
interface Opportunity { id: number; title: string; company: string }
interface LeadSpace { opportunities: Opportunity[]; links: { recruiter_id: number; job_id: number }[]; searches: { id: number; name: string; filters: Filters }[] }
interface ReviewDraft { id: number; hash: string; revision: number; kind: string; body: string; state: string; recruiter_id?: number; resume_id?: number; job_id?: number; updated_at: string; history: { action: string; at: string; body: string }[] }
interface Report { id: number; name: string; created_at: string; replay?: boolean; records: { type: 'job' | 'email' | 'lead'; id: number; created: boolean }[] }

export function Reports({ navigate }: { navigate: Navigate }) {
  const reports = useData<Report[]>('/recruitment/reports');
  const [format, setFormat] = useState('json');
  const [notice, setNotice] = useState('');
  const [selected, setSelected] = useState<number>();
  const action = useAction<Report>(report => {
    setSelected(report.id);
    const added = report.records.filter(row => row.created).length;
    setNotice(report.replay ? 'This report was already imported.' : added + ' added · ' + (report.records.length - added) + ' already in the workspace');
  });
  const sample = format === 'json' ? '[{"type":"job","title":"…","company":"…","url":"https://…"}]' : ['type','title','company','url'].join(format === 'csv' ? ',' : '\t');
  return <><PageHead title="Report imports" description="Reconcile ChatGPT discovery reports, recruitment email and authorized contacts with your workspace." />
    <Panel title="Import a report"><form className="form-grid" onSubmit={event => action.mutate({ path: '/recruitment/reports', body: formValues(event) })}>
      <Field label="Report name"><input name="name" placeholder="Morning internship search" maxLength={150} required /></Field>
      <Field label="Format"><select name="format" value={format} onChange={event => setFormat(event.target.value)}><option value="json">JSON</option><option value="csv">CSV</option><option value="tsv">Tab-separated text</option></select></Field>
      <Field label="Report content" wide><textarea name="content" rows={6} maxLength={1000000} placeholder={sample} required /></Field>
      <details className="details-card wide"><summary>Supported fields</summary><p>Give each row a type. A job needs title, company and url. It can include location, description, posted_at, deadline, start_date and duration_months. Use YYYY-MM-DD for dates.</p><p>An email needs sender, subject and body. A lead needs name and company and can include role, location, alumni, contact and source. Paste a JSON array, a records object or a table with column headers.</p></details>
      <button className="button primary" disabled={action.isPending}>Import report</button>
    </form></Panel><ErrorText error={reports.error || action.error} />{notice && <Notice>{notice}</Notice>}
    <Panel title="Import history">{reports.isPending ? <Loading /> : !reports.data?.length ? <Empty title="No reports imported">Imported records will appear here with links to their workspace.</Empty> :
      reports.data.map(report => <div className="details-card" key={report.id}><button className="job-line" onClick={() => setSelected(selected === report.id ? undefined : report.id)}><span className="row-main"><b>{report.name}</b><small>{date(report.created_at)} · {report.records.length} records</small></span></button>
        {selected === report.id && <div className="button-row">{report.records.map((row, index) => <button className="button secondary" key={index} onClick={() => navigate({ job: 'jobs', lead: 'sales', email: 'email' }[row.type], String(row.id))}>{label(row.type)} {row.id} · {row.created ? 'Added' : 'Matched'}</button>)}</div>}</div>)}</Panel></>;
}

export function Sales({ navigate, focus }: { navigate: Navigate; focus?: string }) {
  const space = useData<LeadSpace>('/recruitment/leads');
  const recruiters = useData<Lead[]>('/recruiters');
  const [filters, setFilters] = useState<Filters>({});
  const [leadId, setLeadId] = useState(Number(focus) || 0);
  const [capture, setCapture] = useState(false);
  const [notice, setNotice] = useState('');
  const action = useAction<{ id?: number }>((data, operation) => {
    if (operation.path === '/recruiters') { setCapture(false); setLeadId(data.id ?? 0); }
    if (operation.path.endsWith('/draft')) { navigate('outreach'); return; }
    setNotice(operation.path.endsWith('/searches') ? 'Search saved.' : operation.path === '/recruiters' ? 'Lead saved to Recruiter CRM.' : 'Opportunity linked.');
  });
  const leads = recruiters.data ?? [];
  const selected = leads.find(row => row.id === leadId);
  const opportunities = (space.data?.opportunities ?? []).filter(job => job.company.toLowerCase() === selected?.company.toLowerCase());
  const linked = new Set(space.data?.links.filter(link => link.recruiter_id === leadId).map(link => link.job_id));
  const rolesPerCompany = new Map<string, number>();
  for (const job of space.data?.opportunities ?? []) {
    const company = job.company.toLowerCase();
    rolesPerCompany.set(company, (rolesPerCompany.get(company) ?? 0) + 1);
  }
  const openRoles = (lead: Lead) => rolesPerCompany.get(lead.company.toLowerCase()) ?? 0;
  const visible = leads.filter(row => filterNames.every(key => (row[key] ?? '').toLowerCase().includes((filters[key] ?? '').toLowerCase())))
    .sort((a, b) => openRoles(b) - openRoles(a));
  return <><PageHead title="Sales Navigator" description="Find the right people at companies with open roles and keep their contact history in one place.">
    <OriginalLink href="https://www.linkedin.com/sales/search/people">Search on LinkedIn</OriginalLink>
    <button className="button secondary" onClick={() => navigate('reports')}>Import contacts</button><button className="button primary" onClick={() => { action.reset(); setCapture(true); }}>Capture lead</button>
    </PageHead>
    <Panel title="Lead search" description="Use these filters in Sales Navigator or apply them to your saved contacts.">
      <form className="form-grid" onSubmit={event => action.mutate({ path: '/recruitment/searches', body: { ...filters, ...formValues(event) } })}>
        {filterNames.map(key => <Field label={key === 'alumni' ? 'School or alumni network' : label(key)} key={key}><input value={filters[key] ?? ''} onChange={event => setFilters({ ...filters, [key]: event.target.value })} placeholder={key === 'role' ? 'Technical recruiter' : undefined} /></Field>)}
        <Field label="Save search as"><input name="name" required maxLength={150} /></Field><button className="button secondary" disabled={action.isPending}>Save search</button>
      </form>{!!space.data?.searches.length && <div className="button-row">{space.data.searches.map(s => <button key={s.id} className="button secondary" onClick={() => setFilters(s.filters)}>{s.name}</button>)}</div>}
      {Object.values(filters).some(Boolean) && <div className="button-row"><button className="button secondary" onClick={async () => {
        try { await navigator.clipboard.writeText(filterNames.filter(k => filters[k]).map(k => label(k) + ' · ' + filters[k]).join('\n')); setNotice('Search filters copied for Sales Navigator.'); }
        catch { setNotice('Use the displayed filter values in your Sales Navigator search.'); }
      }}>Copy search filters</button><button className="button secondary" onClick={() => setFilters({})}>Clear filters</button></div>}
    </Panel>
    <ErrorText error={space.error || recruiters.error || (!capture && action.error)} />{notice && <Notice>{notice}</Notice>}
    <Panel title="Recruitment leads" description="Contacts at companies with more open roles appear first.">{recruiters.isPending ? <Loading /> : visible.length ? visible.map(row => <button key={row.id} className="job-line" onClick={() => { setLeadId(row.id); action.reset(); }}><span className="row-main"><b>{row.name}</b><small>{[row.role, row.company, row.location, row.alumni].filter(Boolean).join(' · ')}</small></span><small>{openRoles(row)} open roles</small></button>) : <Empty title="No matching leads">Capture a lead or import an authorized contact list.</Empty>}</Panel>
    {capture && <Modal title="Capture recruitment lead" close={() => setCapture(false)}><form className="form-grid" onSubmit={event => {
      const values = formValues(event);
      action.mutate({ path: '/recruiters', body: { ...values, source: String(values.contact).includes('/sales/') ? 'LinkedIn Sales Navigator' : 'Manual capture' } });
    }}>
      {['name', 'company', ...filterNames.filter(k => k !== 'company'), 'contact'].map(key => <Field key={key} label={key === 'contact' ? 'Profile link or work email' : label(key)}><input name={key} required={key === 'name' || key === 'company'} /></Field>)}
      <Field label="Networking notes" wide><textarea name="notes" /></Field><ErrorText error={action.error} /><button className="button primary" disabled={action.isPending}>Save lead</button>
    </form></Modal>}
    {selected && !capture && <Modal title={selected.name} close={() => setLeadId(0)}><p>{[selected.role, selected.company, selected.location, selected.alumni].filter(Boolean).join(' · ')}</p>
      {selected.contact && (portalLink(selected.contact) ? <OriginalLink href={portalLink(selected.contact)}>Open profile</OriginalLink> : <p>{selected.contact}</p>)}
      {selected.notes && <p>{selected.notes}</p>}
      <form className="form-grid" onSubmit={event => { const values = formValues(event); action.mutate({ path: '/recruitment/leads/' + leadId + '/jobs/' + values.job_id, method: 'PUT' }); }}>
        <Field label="Company opportunity"><select name="job_id" required><option value="">Select role</option>{opportunities.filter(job => !linked.has(job.id)).map(j => <option key={j.id} value={j.id}>{j.title}</option>)}</select></Field><button className="button secondary" disabled={action.isPending || opportunities.every(j => linked.has(j.id))}>Link opportunity</button>
      </form>
      {opportunities.filter(j => linked.has(j.id)).map(j => <button className="button secondary" key={j.id} onClick={() => navigate('jobs', String(j.id))}>{j.title}</button>)}
      <form className="form-grid" onSubmit={event => {
        const values = formValues(event); action.mutate({ path: '/recruiters/' + leadId + '/draft', body: { kind: values.kind, job_id: Number(values.job_id) || null } });
      }}><Field label="Outreach type"><select name="kind">{Object.entries(roleTypes).map(([value, name]) => <option key={value} value={value}>{name}</option>)}</select></Field>
        <Field label="Role to mention"><select name="job_id"><option value="">General interest</option>{opportunities.map(j => <option key={j.id} value={j.id}>{j.title}</option>)}</select></Field>
        <button className="button primary wide" disabled={action.isPending}>Prepare outreach</button></form>
      {!!selected.interactions?.length && <details className="details-card"><summary>Interaction history</summary>{selected.interactions.map(i => <p key={i.id}><b>{label(i.kind)} · {date(i.created_at)}</b><br />{i.message}</p>)}</details>}
      <ErrorText error={action.error} /></Modal>}
  </>;
}

function DraftEditor({ row, close }: { row: ReviewDraft; close: () => void }) {
  const [body, setBody] = useState(row.body);
  const [notice, setNotice] = useState('');
  const action = useAction<ReviewDraft>((saved) => { setBody(saved.body); setNotice('Saved · ' + label(saved.state)); });
  const closed = ['recorded', 'archived'].includes(row.state);
  const changed = body !== row.body;
  function update(operation: string) {
    action.mutate({ path: '/recruitment/drafts/' + row.id, body: { action: operation, revision: row.revision, hash: row.hash, ...(operation === 'save' ? { body } : {}) } });
  }
  return <Modal title={label(row.kind)} close={close}><Badge value={row.state} /><Field label="Draft text"><textarea rows={9} value={body} readOnly={closed} maxLength={12000} onChange={event => setBody(event.target.value)} /></Field>
    <div className="button-row">{!closed && <>
      {changed && <button className="button primary" disabled={action.isPending || !body.trim()} onClick={() => update('save')}>Save edits</button>}
      {!changed && row.state === 'draft' && <button className="button primary" disabled={action.isPending} onClick={() => update('approve')}>Approve this text</button>}
      <button className="button secondary" disabled={action.isPending || changed} onClick={() => update('archive')}>Archive</button>
    </>}
    {!changed && row.state === 'approved' && <><button className="button secondary" onClick={async () => { try { await navigator.clipboard.writeText(body); setNotice('Copied.'); } catch { setNotice('Select the draft text and copy it manually.'); } }}>Copy approved text</button>
      <button className="button secondary" disabled={action.isPending} onClick={() => update('record_manual')}>{row.recruiter_id ? 'I sent this manually' : 'I published this manually'}</button></>}</div>
    <ErrorText error={action.error} />{notice && <Notice>{notice}</Notice>}
    {!!row.history.length && <details className="details-card"><summary>Revision history</summary>{row.history.map((event, i) => <p key={i}><b>{label(event.action)} · {date(event.at)}</b><br />{event.body}</p>)}</details>}</Modal>;
}

export function DraftQueue({ branding = false, navigate }: { branding?: boolean; navigate: Navigate }) {
  const drafts = useData<ReviewDraft[]>('/recruitment/drafts?workspace=' + (branding ? 'branding' : 'outreach'));
  const leads = useData<Lead[]>('/recruiters', undefined, !branding);
  const [selected, setSelected] = useState(0);
  const [filter, setFilter] = useState('');
  const [section, setSection] = useState('headline');
  const create = useAction<ReviewDraft>(row => setSelected(row.id));
  const row = drafts.data?.find(d => d.id === selected);
  const visible = (drafts.data ?? []).filter(d => !filter || d.state === filter);
  return <><PageHead title={branding ? 'LinkedIn profile' : 'Outreach review'} description={branding ? 'Prepare profile sections and posts from verified career information. Approve the text before publishing it on LinkedIn.' : 'Edit individual messages, approve the exact wording and record each manual send.'}>
    {branding ? <OriginalLink href="https://www.linkedin.com/in/me/">Open my LinkedIn profile</OriginalLink> : <button className="button primary" onClick={() => navigate('sales')}>Choose a lead</button>}</PageHead>
    {branding && <Panel title="Prepare a draft"><form className="form-grid" onSubmit={event => create.mutate({ path: '/recruitment/branding', body: formValues(event) })}>
      <Field label="Section or post"><select value={section} onChange={event => setSection(event.target.value)} name="kind">{Object.entries(brandTypes).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></Field>
      {['projects', 'project_post'].includes(section) && <Field label="Project name (optional)"><input name="project" placeholder="Name from your verified resume" /></Field>}
      <button className="button primary" disabled={create.isPending}>Prepare draft</button></form></Panel>}
    <ErrorText error={drafts.error || create.error || leads.error} /><Panel title={branding ? 'Profile drafts' : 'Message drafts'} action={<select aria-label="Draft status" value={filter} onChange={event => setFilter(event.target.value)}><option value="">All states</option>{['draft', 'approved', 'recorded', 'archived'].map(state => <option value={state} key={state}>{label(state)}</option>)}</select>}>
      {drafts.isPending ? <Loading /> : visible.length ? visible.map(d => <button className="job-line" key={d.id} onClick={() => setSelected(d.id)}><span className="row-main"><b>{leads.data?.find(l => l.id === d.recruiter_id)?.name ?? label(d.kind)}</b><small>{label(d.kind)} · {date(d.updated_at)}</small></span><Badge value={d.state} /></button>) : <Empty title="No drafts in this view">{branding ? 'Choose a profile section to create a draft.' : 'Choose a lead and prepare a message to start review.'}</Empty>}</Panel>
    {row && <DraftEditor key={row.id} row={row} close={() => setSelected(0)} />}</>;
}
