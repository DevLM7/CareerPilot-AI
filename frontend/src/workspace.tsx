import { useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import {
  CalendarPlus, ClipboardCheck, Download, FileText, Mail, MessageSquare, Plus, RefreshCw, Sparkles, Upload, UserRound,
} from 'lucide-react';
import {
  type Application, type Email, type Integrations, type Interview, type Job, type Profile, type Recruiter, type Resume, type ResumeExtraction, type ResumePreview, type VerifiedAnswer,
  date, label, portalLink, pretty, splitList, timestamp,
} from './api';
import { Badge, Empty, ErrorText, Field, Loading, Modal, Notice, OriginalLink, PageHead, Panel, formValues, useAction, useData } from './ui';
import type { Navigate } from './career';

function ExportLink({ href, children }: { href: string; children: ReactNode }) {
  return <a className="button secondary" href={href} download><Download size={16} />{children}</a>;
}

export function Resumes({ navigate }: { navigate: Navigate }) {
  const query = useData<Resume[]>('/resumes');
  const jobs = useData<Job[]>('/jobs');
  const [selected, setSelected] = useState<number>();
  const [importing, setImporting] = useState(false);
  const [preview, setPreview] = useState<ResumePreview>();
  const [notice, setNotice] = useState('');
  const extractor = useAction<ResumePreview>((result) => setPreview(result));
  const profileDraft = useAction<{ changed: boolean }>((result) => setNotice(result.changed
    ? 'Details copied to your candidate profile. Review and verify them in Settings.'
    : 'Your profile already has these details.'));
  const action = useAction<Resume>((resume, operation) => {
    setImporting(false);
    setPreview(undefined);
    if (resume?.id) setSelected(resume.id);
    setNotice(operation.method === 'PUT' ? 'Resume version saved.' : operation.path.endsWith('/tailor') ? 'Role-specific resume created.' : 'Resume imported. Verify the extracted text before preparing applications.');
  });
  const resume = query.data?.find((item) => item.id === selected);
  function extract(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    extractor.mutate({ path: '/resumes/extract', body: new FormData(event.currentTarget) });
  }
  function openExtractor() {
    action.reset();
    extractor.reset();
    setPreview(undefined);
    setImporting(true);
  }
  return <>
    <PageHead title="Resume Studio" description="Import, verify, and export the resumes you use to prepare applications.">
      {!!query.data?.length && <button className="button secondary" onClick={() => navigate('jobs', 'resume-search')}><Sparkles size={17} /> Find jobs from resume</button>}
      <button className="button primary" onClick={openExtractor}><Upload size={17} /> Extract resume</button>
    </PageHead>
    <ErrorText error={query.error} />{notice && <Notice>{notice}</Notice>}
    <Panel title="Master resumes" description="Verify extracted information before using a resume.">
      {query.isPending ? <Loading /> : query.data?.length ? <div className="simple-list">{query.data.map((item) => <button className="job-line" key={item.id} onClick={() => { action.reset(); setSelected(item.id); }}>
        <span className="stat-icon violet"><FileText size={18} /></span><span className="row-main"><b>{item.title}</b><small>{item.source_resume_id ? 'Tailored' : 'Master'} · Version {item.version} · {date(item.created_at)}</small></span><Badge value={item.verified ? 'verified' : 'unverified'} />
      </button>)}</div> : <Empty title="No resumes imported" action={<button className="button secondary" onClick={openExtractor}><Upload size={16} /> Extract your first resume</button>}>Choose a PDF, DOCX, or plain text resume to begin.</Empty>}
    </Panel>
    {importing && <Modal title={preview ? 'Review extracted resume' : 'Resume extractor'} close={() => { setImporting(false); setPreview(undefined); }}>
      {preview ? <form className="form-grid" onSubmit={(event) => {
        const data = formValues(event);
        action.mutate({ path: '/resumes/manual', body: { title: data.title, text: data.text, verified: !!data.verified } });
      }}>
        <div className="wide"><ExtractedDetails extraction={preview.extraction} /></div>
        <Field label="Resume title" wide><input required name="title" defaultValue={preview.title} maxLength={150} /></Field>
        <Field label="Extracted text" wide><textarea required name="text" rows={12} defaultValue={preview.text} /></Field>
        <label className="check wide"><input name="verified" type="checkbox" /><span>I have verified the edited resume.</span></label>
        <ErrorText error={action.error} />
        <div className="button-row wide"><button type="button" className="button secondary" onClick={() => setPreview(undefined)}>Choose another file</button><button className="button primary" disabled={action.isPending}>Save resume</button></div>
      </form> : <form className="form-grid" onSubmit={extract}>
        <Field label="Resume file" wide><input name="file" type="file" accept=".pdf,.docx,.txt" required /></Field>
        <p className="wide muted">PDF, DOCX, or TXT up to 8 MB. English scans are read locally. Review the extracted details before saving.</p>
        <ErrorText error={extractor.error} /><button className="button primary wide" disabled={extractor.isPending}>{extractor.isPending ? 'Extracting text…' : 'Extract and review'}</button>
      </form>}
    </Modal>}
    {resume && !importing && <Modal title="Review resume" close={() => setSelected(undefined)}>
      <form key={`${resume.id}:${resume.version}`} className="form-grid" onSubmit={(event) => {
        const data = formValues(event);
        action.mutate({ path: `/resumes/${resume.id}`, method: 'PUT', body: { title: data.title, text: data.text, verified: !!data.verified } });
      }}>
        <Field label="Resume title" wide><input required name="title" defaultValue={resume.title} /></Field>
        <Field label="Resume text" wide><textarea required name="text" rows={14} defaultValue={resume.text} /></Field>
        <label className="check wide"><input name="verified" type="checkbox" defaultChecked={resume.verified} /><span>I have checked these details and can use them in applications.</span></label>
        <ErrorText error={action.error} />
        <div className="button-row wide"><button className="button primary" disabled={action.isPending}><ClipboardCheck size={16} /> Save version</button><ExportLink href={`/api/resumes/${resume.id}/pdf`}>PDF</ExportLink><ExportLink href={`/api/resumes/${resume.id}/docx`}>DOCX</ExportLink></div>
      </form>
      <ResumeHistory resume={resume} />
      <div className="button-row"><button className="button secondary" onClick={() => navigate('jobs', `resume-${resume.id}`)}><Sparkles size={16} /> Find jobs from this resume</button></div>
      {resume.verified && <div className="button-row"><button className="button secondary" disabled={profileDraft.isPending} onClick={() => {
        profileDraft.mutate({ path: `/resumes/${resume.id}/profile-draft` });
      }}>Copy contacts and skills to profile</button></div>}
      <ErrorText error={profileDraft.error} />
      {resume.verified && !resume.source_resume_id && <details className="details-card"><summary>Create a role-specific variation</summary>
        <form className="form-grid" onSubmit={(event) => {
          const data = formValues(event);
          action.mutate({ path: `/resumes/${resume.id}/tailor`, body: { job_id: Number(data.job_id) } });
        }}>
          <Field label="Target opportunity" wide><select name="job_id" required><option value="">Choose a job</option>{jobs.data?.filter((job) => !job.expired).map((job) => <option value={job.id} key={job.id}>{job.title} · {job.company}</option>)}</select></Field>
          <button className="button secondary wide" disabled={action.isPending}>Generate tailored resume</button>
        </form>
      </details>}
      {notice && <Notice>{notice}</Notice>}
    </Modal>}
  </>;
}

function ExtractedDetails({ extraction }: { extraction: ResumeExtraction }) {
  return <details className="details-card" open>
    <summary>Detected resume details</summary>
    {extraction.name_candidate && <p><b>Possible name</b> {extraction.name_candidate}</p>}
    {!!extraction.emails?.length && <p><b>Email</b> {extraction.emails.join(', ')}</p>}
    {!!extraction.phones?.length && <p><b>Phone</b> {extraction.phones.join(', ')}</p>}
    {!!extraction.links?.length && <p className="pre-text"><b>Links</b> {extraction.links.join(', ')}</p>}
    {!!extraction.skills?.length && <p><b>Identified skills</b> {extraction.skills.join(', ')}</p>}
    {Object.entries(extraction.sections ?? {}).filter(([, lines]) => lines.length).map(([section, lines]) =>
      <section key={section}><h3>{label(section)}</h3><ul>{lines.map((line, index) => <li key={index}>{line}</li>)}</ul></section>)}
  </details>;
}

function ResumeHistory({ resume }: { resume: Resume }) {
  const versions = useData<Omit<Resume, 'id'>[]>(`/resumes/${resume.id}/versions`);
  const extraction = useData<Resume>(`/resumes/${resume.id}`);
  const [selected, setSelected] = useState('');
  const version = versions.data?.find((item) => String(item.version) === selected);
  const extracted = extraction.data?.extraction;
  return <>
    {extracted && <ExtractedDetails extraction={extracted} />}
    <details className="details-card"><summary>Version history and comparison</summary>
      <ErrorText error={versions.error} />
      <Field label="Compare with version"><select value={selected} onChange={(event) => setSelected(event.target.value)}><option value="">Choose a saved version</option>{versions.data?.map((item) => <option key={item.version} value={item.version}>Version {item.version} · {date(item.created_at)}</option>)}</select></Field>
      {version && <div className="detail-columns"><section><h3>Version {version.version}</h3><p className="pre-text">{version.text}</p></section><section><h3>Current version {resume.version}</h3><p className="pre-text">{resume.text}</p></section></div>}
    </details>
  </>;
}

export function Recruiters() {
  const query = useData<Recruiter[]>('/recruiters');
  const [adding, setAdding] = useState(false);
  const [navigatorLead, setNavigatorLead] = useState(false);
  const [selected, setSelected] = useState<Recruiter>();
  const [draft, setDraft] = useState('');
  const action = useAction<unknown>((result, operation) => {
    if (operation.path.endsWith('/draft')) {
      const fields = result as { draft?: string; message?: string; text?: string };
      setDraft(fields?.draft ?? fields?.message ?? fields?.text ?? pretty(result));
    } else setAdding(false);
  });
  return <>
    <PageHead title="Recruiter CRM" description="Organize verified recruiter contacts and draft personalized follow-ups.">
      <OriginalLink href="https://www.linkedin.com/sales/">Open Sales Navigator</OriginalLink>
      <button className="button secondary" onClick={() => { action.reset(); setNavigatorLead(true); setAdding(true); }}>Save Sales Navigator lead</button>
      <button className="button primary" onClick={() => { action.reset(); setNavigatorLead(false); setAdding(true); }}><Plus size={17} /> Add recruiter</button>
    </PageHead>
    <ErrorText error={query.error} />
    <Panel title="Recruiter directory">
      {query.isPending ? <Loading /> : query.data?.length ? <div className="simple-list">{query.data.map((row) => <button className="job-line" key={row.id} onClick={() => { action.reset(); setSelected(row); setDraft(row.interactions?.at(-1)?.message ?? ''); }}>
        <span className="stat-icon blue"><UserRound size={18} /></span><span className="row-main"><b>{row.name}</b><small>{[row.role, row.company].filter(Boolean).join(' · ')}</small></span>{row.follow_up_at && <small>Follow up {date(row.follow_up_at)}</small>}
      </button>)}</div> : <Empty title="No recruiter contacts">Add contacts from sources you trust and keep a record of your follow-up dates.</Empty>}
    </Panel>
    {adding && <Modal title={navigatorLead ? 'Save Sales Navigator lead' : 'Add recruiter'} close={() => setAdding(false)}><form className="form-grid" onSubmit={(event) => {
      const { follow_up_at, ...fields } = formValues(event);
      action.mutate({ path: '/recruiters', body: { ...fields, ...(navigatorLead ? { source: 'LinkedIn Sales Navigator' } : {}), follow_up_at: timestamp(String(follow_up_at)) } });
    }}>
      <Field label="Full name"><input name="name" required /></Field><Field label="Company"><input name="company" required /></Field>
      <Field label="Role"><input name="role" /></Field><Field label={navigatorLead ? 'Sales Navigator lead URL' : 'Email or profile URL'}><input name="contact" type={navigatorLead ? 'url' : 'text'} required /></Field>
      {!navigatorLead && <Field label="Contact source"><input name="source" /></Field>}<Field label="Follow-up date"><input name="follow_up_at" type="date" /></Field>
      <Field label="Notes" wide><textarea name="notes" rows={4} /></Field><ErrorText error={action.error} /><button className="button primary wide" disabled={action.isPending}>Save contact</button>
    </form></Modal>}
    {selected && <Modal title={selected.name} close={() => setSelected(undefined)}>
      <h3>{[selected.role, selected.company].filter(Boolean).join(' · ')}</h3>
      {portalLink(selected.contact) ? <OriginalLink href={selected.contact}>Open recruiter profile</OriginalLink> : <p>{selected.contact}</p>}
      <p className="muted">{selected.source}</p><p className="pre-text">{selected.notes}</p>
      {selected.follow_up_at && <p>Follow up {date(selected.follow_up_at)}</p>}
      <ErrorText error={action.error} />
      <form className="form-grid" onSubmit={(event) => action.mutate({ path: `/recruiters/${selected.id}/draft`, body: formValues(event) })}>
        <Field label="Draft type" wide><select name="kind" defaultValue="follow_up"><option value="connection">Connection request</option><option value="message">Recruiter message</option><option value="email">Cold email</option><option value="follow_up">Follow-up</option></select></Field>
        <button className="button primary wide" disabled={action.isPending}><MessageSquare size={16} /> Generate draft</button>
      </form>
      {draft && <div className="details-card"><p className="pre-text">{draft}</p><a className="button secondary" href="#outreach">Edit and approve in Outreach Review</a></div>}
      {!!selected.interactions?.length && <details className="details-card"><summary>Interaction history</summary><ul className="timeline">{selected.interactions.map((item) => <li key={item.id}><b>{label(item.kind)}</b><span>{date(item.created_at)}</span><p className="pre-text">{item.message}</p></li>)}</ul></details>}
    </Modal>}
  </>;
}

export function EmailPage({ focus }: { focus?: string }) {
  const messages = useData<Email[]>('/email');
  const recruiters = useData<Recruiter[]>('/recruiters');
  const integrations = useData<Integrations>('/integrations');
  const applications = useData<Application[]>('/applications');
  const [filter, setFilter] = useState('');
  const [selectedId, setSelectedId] = useState<number>(Number(focus) || 0);
  const [importing, setImporting] = useState(false);
  const [notice, setNotice] = useState('');
  const action = useAction<{ applied?: boolean }>((result, operation) => {
    setImporting(false);
    setNotice(operation.path.endsWith('/import') ? 'Message imported and classified.' :
      operation.path.endsWith('/recruiter') ? 'Recruiter linked.' : operation.path.endsWith('/associate') ? result?.applied ? 'Application tracker updated with this message.' : 'Message linked to the application.' : 'Gmail synchronization completed.');
  });
  const selected = messages.data?.find((item) => item.id === selectedId);
  const items = (messages.data ?? []).filter((item) => !filter || item.category === filter);
  return <>
    <PageHead title="Email Intelligence" description="Review recruitment messages, applications, and suggested replies.">
      <button className="button secondary" onClick={() => { action.reset(); setImporting(true); }}><Plus size={17} /> Import message</button>
      {integrations.data?.google?.connected && <button className="button primary" onClick={() => action.mutate({ path: '/email/sync' })} disabled={action.isPending}><RefreshCw size={16} /> Sync Gmail</button>}
    </PageHead>
    <ErrorText error={messages.error || (!importing && action.error)} />{notice && <Notice>{notice}</Notice>}
    <Panel title="Recruitment inbox" description={integrations.data?.google?.connected ? 'Gmail is connected' : 'Import a message or connect Gmail in Settings.'} action={
      <select aria-label="Filter by email category" value={filter} onChange={(event) => setFilter(event.target.value)}><option value="">All categories</option>{[...new Set((messages.data ?? []).map((item) => item.category))].map((item) => <option value={item} key={item}>{label(item)}</option>)}</select>}>
      {messages.isPending ? <Loading /> : items.length ? <div className="simple-list">{items.map((item) => <button className="job-line" key={item.id} onClick={() => { action.reset(); setNotice(''); setSelectedId(item.id); }}>
        <span className="stat-icon violet"><Mail size={18} /></span><span className="row-main"><b>{item.subject}</b><small>{item.sender} · {date(item.received_at)}</small></span><Badge value={item.category} />
      </button>)}</div> : <Empty title="No messages to review">Imported recruitment emails and their classifications appear here.</Empty>}
    </Panel>
    {importing && <Modal title="Import a recruitment email" close={() => setImporting(false)}><form className="form-grid" onSubmit={(event) => {
      const { application_id, ...fields } = formValues(event);
      action.mutate({ path: '/email/import', body: { ...fields, ...(application_id ? { application_id: Number(application_id) } : {}) } });
    }}>
      <Field label="Sender" wide><input name="sender" required /></Field><Field label="Subject" wide><input name="subject" required /></Field>
      <Field label="Related application" wide><select name="application_id"><option value="">Select if known</option>{applications.data?.map((item) => <option key={item.id} value={item.id}>{item.job.company} · {item.job.title}</option>)}</select></Field>
      <Field label="Message text" wide><textarea name="body" rows={7} required /></Field>
      <ErrorText error={action.error} /><button className="button primary wide" disabled={action.isPending}>Import and classify</button>
    </form></Modal>}
    {selected && <Modal title={selected.subject} close={() => setSelectedId(0)}>
      <Badge value={selected.category} /><p>{selected.sender} · {date(selected.received_at)}</p><p className="pre-text">{selected.body}</p>
      {selected.application_id && <p>Linked application {selected.application_id}</p>}
      {selected.next_action && <Notice>{selected.next_action}</Notice>}
      {selected.deadline_text && <p>Deadline mentioned · {selected.deadline_text}</p>}
      {selected.thread_id && <p>Gmail thread · {selected.thread_id}</p>}
      {!!recruiters.data?.length && <form className="form-grid" onSubmit={event => action.mutate({ path: '/email/' + selected.id + '/recruiter', body: formValues(event) })}>
        <Field label="Recruiter contact"><select key={selected.id + '-' + selected.recruiter_id} defaultValue={selected.recruiter_id ?? ''} name="recruiter_id" required><option value="">Select contact</option>{recruiters.data.map(r => <option key={r.id} value={r.id}>{r.name} · {r.company}</option>)}</select></Field><button className="button secondary" disabled={action.isPending}>Link recruiter</button>
      </form>}
      {selected.reply && <details className="details-card" open><summary>Suggested reply</summary><p className="pre-text">{selected.reply}</p></details>}
      {selected.suggested_status && <p>Suggested tracker stage <Badge value={selected.suggested_status} /></p>}
      {!!applications.data?.length && <form className="form-grid" onSubmit={(event) => {
        const data = formValues(event);
        action.mutate({ path: `/email/${selected.id}/associate`, body: { application_id: Number(data.application_id) } });
      }}>
        <Field label="Associate with application" wide><select name="application_id" required defaultValue={selected.application_id ?? ''}><option value="">Choose an application</option>{applications.data.filter((app) => app.job.source !== 'fixture').map((app) => <option value={app.id} key={app.id}>{app.job.company} · {app.job.title}</option>)}</select></Field>
        <button className="button secondary wide" disabled={action.isPending}>Confirm tracker update</button>
      </form>}
      <ErrorText error={action.error} />{notice && <Notice>{notice}</Notice>}
    </Modal>}
  </>;
}

export function Interviews() {
  const query = useData<Interview[]>('/interviews');
  const apps = useData<Application[]>('/applications');
  const integrations = useData<Integrations>('/integrations');
  const [adding, setAdding] = useState(false);
  const [selectedId, setSelectedId] = useState<number>();
  const [notice, setNotice] = useState('');
  const selected = query.data?.find((item) => item.id === selectedId);
  const action = useAction<unknown>((_data, operation) => {
    if (operation.path.endsWith('/prepare')) setNotice('Interview preparation updated.');
    else if (operation.path.startsWith('/calendar/')) setNotice('Calendar event created.');
    else setAdding(false);
  });
  return <>
    <PageHead title="Interview Center" description="Record interview dates and prepare examples grounded in your experience.">
      <button className="button primary" onClick={() => { action.reset(); setAdding(true); }}><CalendarPlus size={17} /> Add interview</button>
    </PageHead>
    <ErrorText error={query.error} />
    <Panel title="Interview schedule">
      {query.isPending ? <Loading /> : query.data?.length ? <div className="simple-list">{query.data.map((item) => <button className="job-line" key={item.id} onClick={() => {
        action.reset(); setSelectedId(item.id); setNotice('');
      }}>
        <span className="stat-icon green"><CalendarPlus size={18} /></span><span className="row-main"><b>{item.title}</b><small>{date(item.scheduled_at)} · {label(item.kind)}</small></span>
      </button>)}</div> : <Empty title="No interviews scheduled">Add a date manually or import a recruitment email.</Empty>}
    </Panel>
    {adding && <Modal title="Record an interview" close={() => setAdding(false)}><form className="form-grid" onSubmit={(event) => {
      const { scheduled_at, application_id, ...fields } = formValues(event);
      action.mutate({ path: '/interviews', body: { ...fields, scheduled_at: timestamp(String(scheduled_at)), ...(application_id ? { application_id: Number(application_id) } : {}) } });
    }}>
      <Field label="Title" wide><input name="title" required /></Field>
      <Field label="Date and time"><input name="scheduled_at" type="datetime-local" required /></Field>
      <Field label="Interview type"><select name="kind"><option value="technical">Technical</option><option value="hr">HR</option><option value="behavioral">Behavioral</option><option value="screening">Screening</option><option value="other">Other</option></select></Field>
      <Field label="Related application" wide><select name="application_id"><option value="">Select if known</option>{apps.data?.map((app) => <option value={app.id} key={app.id}>{app.job.company} · {app.job.title}</option>)}</select></Field>
      <Field label="Notes" wide><textarea name="notes" rows={4} /></Field><ErrorText error={action.error} />
      <button className="button primary wide" disabled={action.isPending}>Save interview</button>
    </form></Modal>}
    {selected && <Modal title={selected.title} close={() => setSelectedId(undefined)}>
      <div className="button-row"><Badge value={selected.kind} /><span>{date(selected.scheduled_at)}</span></div>
      {selected.notes && <p className="pre-text">{selected.notes}</p>}
      <button className="button primary" disabled={action.isPending} onClick={() => action.mutate({ path: `/interviews/${selected.id}/prepare` })}><Sparkles size={16} /> Generate preparation</button>
      <ErrorText error={action.error} />{notice && <Notice>{notice}</Notice>}
      {selected.preparation && <Preparation key={selected.id} interview={selected} />}
      {integrations.data?.google?.connected && selected.scheduled_at && <details className="details-card"><summary>Add to Google Calendar</summary><form className="form-grid" onSubmit={(event) => {
        const data = formValues(event);
        action.mutate({ path: `/calendar/${selected.id}`, body: { start: timestamp(String(data.start)), end: timestamp(String(data.end)), timezone: Intl.DateTimeFormat().resolvedOptions().timeZone } });
      }}>
        <Field label="Starts"><input required name="start" type="datetime-local" defaultValue={localInputDate(selected.scheduled_at)} /></Field>
        <Field label="Ends"><input required name="end" type="datetime-local" defaultValue={localInputDate(selected.scheduled_at, 60)} /></Field>
        <button className="button secondary wide" disabled={action.isPending}><CalendarPlus size={16} /> Create calendar event</button>
      </form></details>}
    </Modal>}
  </>;
}

function Preparation({ interview }: { interview: Interview }) {
  const [completed, setCompleted] = useState(interview.completed ?? []);
  const action = useAction();
  return <section className="details-card">
    <h3>Preparation guide</h3>
    {Object.entries(interview.preparation ?? {}).filter(([, value]) => Boolean(Array.isArray(value) ? value.length : value)).map(([section, value]) =>
      Array.isArray(value) ? <details key={section} className="details-card" open={section === 'study_plan'}><summary>{label(section)}</summary><div className="section-stack">{value.map((item, index) => {
        const key = `${section}:${index}`;
        return <label className="check" key={key}><input type="checkbox" checked={completed.includes(key)} onChange={(event) => {
          const checked = event.target.checked;
          setCompleted((previous) => checked ? [...previous, key] : previous.filter((entry) => entry !== key));
        }} />{pretty(item)}</label>;
      })}</div></details> : <section key={section}><h3>{label(section)}</h3><p className="pre-text">{pretty(value)}</p></section>)}
    <ErrorText error={action.error} />{action.isSuccess && <Notice>Preparation progress saved.</Notice>}
    <button className="button secondary" disabled={action.isPending} onClick={() => action.mutate({ path: `/interviews/${interview.id}/progress`, method: 'PUT', body: { completed } })}><ClipboardCheck size={16} />Save preparation progress</button>
  </section>;
}

function localInputDate(iso: string, minutes = 0) {
  const parsed = new Date(iso);
  return Number.isFinite(+parsed) ? new Date(+parsed + (minutes - parsed.getTimezoneOffset()) * 60000).toISOString().slice(0, 16) : '';
}

export function Settings({ toggleTheme, theme, logout }: { toggleTheme: () => void; theme: string; logout: () => void }) {
  const profile = useData<Profile>('/profile');
  const integrations = useData<Integrations>('/integrations');
  const [tab, setTab] = useState('profile');
  return <>
    <PageHead title="Settings" description="Manage your candidate profile, integrations, providers, and local workspace." />
    <div className="tabs">{[['profile', 'Candidate profile'], ['answers', 'Verified answers'], ['integrations', 'Integrations'], ['workspace', 'Workspace']].map(([id, title]) => <button className={tab === id ? 'active' : ''} key={id} onClick={() => setTab(id)}>{title}</button>)}</div>
    <ErrorText error={profile.error || integrations.error} />
    {tab === 'profile' && (profile.isPending ? <Loading /> : profile.data && <ProfileForm profile={profile.data} />)}
    {tab === 'answers' && <VerifiedAnswers />}
    {tab === 'integrations' && (integrations.isPending ? <Loading /> : integrations.data && <IntegrationSettings integrations={integrations.data} />)}
    {tab === 'workspace' && <Panel title="Local workspace"><div className="section-rows">
      <div><span><b>Appearance</b><small>Choose the dashboard theme.</small></span><button className="button secondary" onClick={toggleTheme}>Use {theme === 'dark' ? 'light' : 'dark'} mode</button></div>
      <div><span><b>Data export</b><small>Download a copy of your records.</small></span><ExportLink href="/api/export">Export records</ExportLink></div>
      <div><span><b>Account session</b><small>Lock the workspace when you are done.</small></span><button className="button secondary" onClick={logout}>Sign out</button></div>
    </div></Panel>}
  </>;
}

function VerifiedAnswers() {
  const query = useData<VerifiedAnswer[]>('/answers');
  const [editing, setEditing] = useState<VerifiedAnswer | 'new'>();
  const action = useAction(() => setEditing(undefined));
  const record = editing === 'new' ? undefined : editing;
  return <Panel title="Verified answers" description="Save reusable responses. Sensitive answers require individual attachment to an application." action={<button className="button secondary" onClick={() => { action.reset(); setEditing('new'); }}><Plus size={16} /> Add answer</button>}>
    <ErrorText error={query.error || (!editing && action.error)} />
    {query.isPending ? <Loading /> : query.data?.length ? <div className="simple-list">{query.data.map((answer) => <button className="job-line" key={answer.id} onClick={() => { action.reset(); setEditing(answer); }}>
      <span className="stat-icon violet"><ClipboardCheck size={17} /></span><span className="row-main"><b>{answer.question}</b></span><Badge value={answer.sensitive ? 'sensitive' : 'verified'} tone={answer.sensitive ? 'amber' : 'green'} />
    </button>)}</div> : <Empty title="No verified answers">Save confirmed responses to questions you see repeatedly.</Empty>}
    {editing && <Modal title={record ? 'Edit verified answer' : 'Add verified answer'} close={() => setEditing(undefined)}>
      <form className="form-grid" onSubmit={(event) => {
        const values = formValues(event);
        action.mutate({ path: '/answers', body: { question: values.question, answer: values.answer, sensitive: Boolean(values.sensitive) } });
      }}>
        <Field label="Screening question" wide><input name="question" required maxLength={350} defaultValue={record?.question} readOnly={Boolean(record)} /></Field>
        <Field label="Verified response" wide><textarea name="answer" required maxLength={5000} rows={6} defaultValue={record?.answer} /></Field>
        <label className="check wide"><input type="checkbox" name="sensitive" defaultChecked={record?.sensitive} />Contains sensitive information</label>
        <ErrorText error={action.error} />
        <button className="button primary wide" disabled={action.isPending}>Save verified answer</button>
      </form>
      {record && <button className="button danger" disabled={action.isPending} onClick={() => {
        if (window.confirm('Remove this verified answer? Related drafts may need to be prepared again.')) action.mutate({ path: `/answers/${record.id}`, method: 'DELETE' });
      }}>Delete answer</button>}
    </Modal>}
  </Panel>;
}

const profileKeys = ['skills', 'roles', 'locations', 'companies', 'industries'] as const;
const recordKeys = ['education', 'experience', 'projects', 'certifications'] as const;
const preferenceFields = [
  ['graduation_year', 'Graduation year', 'number'], ['years_experience', 'Years of experience', 'number'],
  ['work_authorization', 'Work authorization', 'text'], ['work_mode', 'Work mode', 'select'],
  ['expected_compensation', 'Expected compensation', 'text'], ['availability', 'Availability', 'text'],
  ['notice_period', 'Notice period', 'text'], ['internship_duration', 'Internship duration', 'text'],
  ['portfolio', 'Portfolio URL', 'url'], ['github', 'GitHub URL', 'url'], ['linkedin', 'LinkedIn URL', 'url'],
] as const;
const profileRecords = {
  education: [['degree', 'Degree'], ['institution', 'Institution'], ['graduation_year', 'Graduation year']],
  experience: [['role', 'Role'], ['company', 'Company'], ['description', 'Experience']],
  projects: [['name', 'Project name'], ['description', 'Details'], ['url', 'Project URL']],
  certifications: [['name', 'Certification'], ['issuer', 'Issuer'], ['url', 'Verification URL']],
} as const;

type RecordGroup = typeof recordKeys[number];
type ProfileRecords = Record<RecordGroup, { id: number; value: Record<string, unknown> }[]>;

function ProfileForm({ profile }: { profile: Profile }) {
  const [error, setError] = useState<Error>();
  const [notice, setNotice] = useState('');
  const nextId = useRef(0);
  const [records, setRecords] = useState<ProfileRecords>(() => Object.fromEntries(recordKeys.map((key) => [
    key, (profile[key] ?? []).map((value) => ({ id: nextId.current++, value: typeof value === 'string' ? { [profileRecords[key][0][0]]: value } : value })),
  ])) as ProfileRecords);
  const [skills, setSkills] = useState(profile.skills.join(', '));
  const suggestions = useData<{ skills?: string[]; education?: (string | Record<string, unknown>)[] }>('/profile/suggestions', undefined, false);
  const weightFields = ['skills', 'role', 'education', 'experience', 'location', 'company', 'freshness'];
  const action = useAction(() => setNotice('Candidate profile saved.'));
  function save(event: FormEvent<HTMLFormElement>) {
    const values = formValues(event);
    setError(undefined);
    setNotice('');
    const weights = Object.fromEntries(weightFields.map((key) => [key, Number(values[`weight_${key}`])]));
    if (Math.abs(Object.values(weights).reduce((sum, weight) => sum + weight, 0) - 100) > 0.01) {
      setError(new Error('Match weights must total 100.')); return;
    }
    const preferences = { ...profile.preferences, relocate: !!values.relocate };
    for (const [key, , type] of preferenceFields) {
      const value = values[key];
      if (!value) delete (preferences as Record<string, unknown>)[key];
      else Object.assign(preferences, { [key]: type === 'number' ? Number(value) : value });
    }
    const body: Record<string, unknown> = {
      ...profile, name: values.name, email: values.email, phone: values.phone, location: values.location, summary: values.summary,
      verified: !!values.verified, preferences, weights,
    };
    for (const key of profileKeys) body[key] = splitList(String(values[key]));
    for (const key of recordKeys) body[key] = records[key].map((row) => row.value).filter((row) => Object.values(row).some(String));
    action.mutate({ path: '/profile', method: 'PUT', body });
  }
  return <Panel title="Candidate information" description="Update your experience and career preferences, then verify the information for use in applications.">
    <form className="form-grid panel-form" onSubmit={save}>
      <Field label="Name"><input name="name" defaultValue={profile.name} /></Field><Field label="Email"><input name="email" type="email" defaultValue={profile.email} /></Field>
      <Field label="Phone"><input name="phone" type="tel" defaultValue={profile.phone} /></Field><Field label="Current location"><input name="location" defaultValue={profile.location} /></Field>
      <Field label="Professional summary" wide><textarea name="summary" rows={3} defaultValue={profile.summary} /></Field>
      <Field label="Skills (comma separated)" wide><input name="skills" value={skills} onChange={(event) => setSkills(event.target.value)} /></Field>
      {profileKeys.filter((key) => key !== 'skills').map((key) => <Field key={key} label={`${label(key)} (comma separated)`} wide={key === 'roles'}><input name={key} defaultValue={profile[key]?.join(', ')} /></Field>)}
      <details className="details-card wide"><summary>Education, experience, projects, and certifications</summary>
        {recordKeys.map((key) => <section key={key} className="profile-records">
          <h3>{label(key)}</h3>
          {records[key].map(({ id, value }, index) => <div className="form-grid profile-record" key={id}>
            {profileRecords[key].map(([field, title]) => <Field key={field} label={title} wide={field === 'description'}>
              <input type={field === 'graduation_year' ? 'number' : field === 'url' ? 'url' : 'text'} value={String(value[field] ?? '')} onChange={(event) => {
                const content = event.target.value;
                setRecords((previous) => ({ ...previous, [key]: previous[key].map((row) => row.id === id ? { id, value: { ...row.value, [field]: field === 'graduation_year' && content ? Number(content) : content } } : row) }));
              }} />
            </Field>)}
            <button type="button" className="button secondary" aria-label={`Remove ${key} entry ${index + 1}`} onClick={() => setRecords((previous) => ({ ...previous, [key]: previous[key].filter((row) => row.id !== id) }))}>Remove entry</button>
          </div>)}
          <button type="button" className="button secondary" aria-label={`Add ${key} entry`} onClick={() => {
            const id = nextId.current++;
            setRecords((previous) => ({ ...previous, [key]: [...previous[key], { id, value: {} }] }));
          }}><Plus size={15} /> Add entry</button>
        </section>)}
      </details>
      <details className="details-card wide"><summary>Career preferences</summary><div className="form-grid">
        {preferenceFields.map(([key, title, type]) => <Field key={key} label={title}>{type === 'select' ?
          <select name={key} defaultValue={String(profile.preferences[key] ?? '')}><option value="">No preference</option><option value="remote">Remote</option><option value="hybrid">Hybrid</option><option value="onsite">On-site</option></select> :
          <input name={key} type={type} min={key === 'graduation_year' ? 1900 : 0} step={key === 'years_experience' ? 0.1 : undefined} defaultValue={String(profile.preferences[key] ?? '')} />}</Field>)}
        <label className="check wide"><input name="relocate" type="checkbox" defaultChecked={!!profile.preferences.relocate} />Open to relocation</label>
      </div></details>
      <details className="details-card wide"><summary>Match weights</summary>
        <p className="muted">Set the relative weight of each factor. Weights must total 100.</p>
        <div className="form-grid">{weightFields.map((key) => <Field label={label(key)} key={key}><input name={`weight_${key}`} type="number" min="0" max="100" step="0.01" defaultValue={profile.weights[key] ?? 0} /></Field>)}</div>
      </details>
      <details className="details-card wide"><summary>Suggested skills and education</summary>
        <p className="muted">Add only entries that match your qualifications.</p>
        {!suggestions.data && <button type="button" className="button secondary" onClick={() => suggestions.refetch()} disabled={suggestions.isFetching}>Show suggestions</button>}
        <ErrorText error={suggestions.error} />
        <div className="button-row">{suggestions.data?.skills?.map((skill) => <button key={skill} type="button" className="button secondary" disabled={splitList(skills).includes(skill)} onClick={() => setSkills((current) => [...splitList(current), skill].join(', '))}>+ {skill}</button>)}</div>
        {suggestions.data?.education?.map((value, index) => <button type="button" key={index} className="button secondary" onClick={() => {
          const id = nextId.current++;
          setRecords((previous) => ({ ...previous, education: [...previous.education, { id, value: typeof value === 'string' ? { degree: value } : value }] }));
        }}>+ {typeof value === 'string' ? value : [value.degree, value.institution].filter(Boolean).join(' · ')}</button>)}
      </details>
      <label className="check wide"><input name="verified" type="checkbox" defaultChecked={profile.verified} /><span>I have verified the information entered above.</span></label>
      <ErrorText error={error ?? action.error} />{notice && <Notice>{notice}</Notice>}
      <button className="button primary wide" disabled={action.isPending}>Save candidate profile</button>
    </form>
  </Panel>;
}

function IntegrationSettings({ integrations }: { integrations: Integrations }) {
  const action = useAction<{ url?: string }>((result) => {
    const link = portalLink(result?.url);
    if (link) window.location.assign(link);
  });
  const google = integrations.google;
  return <div className="section-stack">
    <ErrorText error={action.error} />
    <Panel title="Google Workspace" description="Gmail recruitment synchronization and approved calendar events.">
      <div className="section-rows"><div><span><b>Google OAuth</b><small>{google?.configured ? 'Managed with your Google authorization.' : 'Set Google OAuth credentials in the local environment to connect.'}</small></span>
        <Badge value={google?.connected ? 'connected' : 'disconnected'} />
        {google?.configured && <button className="button secondary" disabled={action.isPending} onClick={() => action.mutate({ path: google.connected ? '/integrations/google/disconnect' : '/integrations/google/connect' })}>{google.connected ? 'Disconnect' : 'Connect Google'}</button>}
      </div></div>
    </Panel>
    <Panel title="Portal capabilities" description="Discovery and application permissions by platform.">
      <div className="table-scroll"><table><thead><tr><th>Platform</th><th>Status</th><th>Discovery</th><th>Applications</th><th>Last sync</th></tr></thead><tbody>
        {integrations.platforms.map((item) => <tr key={item.name}><td>{item.url ? <OriginalLink href={item.url}>{item.name}</OriginalLink> : <b>{item.name}</b>}</td><td><Badge value={item.status} /></td><td>{capability(item.discovery)}</td><td>{capability(item.applications)}</td><td>{date(item.last_sync)}</td></tr>)}
      </tbody></table></div>
    </Panel>
    <Panel title="AI providers">
      <div className="section-rows">{integrations.providers.map((provider) => <div key={provider.name}><span><b>{label(provider.name)}</b><small>{provider.detail}</small></span><Badge value={provider.available ? 'available' : 'unavailable'} /></div>)}</div>
    </Panel>
  </div>;
}

function capability(value: boolean | string) {
  return typeof value === 'boolean' ? value ? 'Available' : 'Unavailable' : value;
}
