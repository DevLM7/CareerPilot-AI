import { useState } from 'react';
import type { FormEvent } from 'react';
import { Activity, CalendarClock, CircleStop, FlaskConical, GitBranch, Pause, Play, Plus, Sparkles, Terminal, Trash2 } from 'lucide-react';
import { type Control, type Integrations, type Run, type Schedule, type Template, date, label, pretty } from './api';
import { type Navigate } from './career';
import { Badge, Empty, ErrorText, Field, Loading, Modal, Notice, PageHead, Panel, formValues, useAction, useData } from './ui';

interface ResolvedCommand {
  template_id: string;
  input: Record<string, unknown>;
  needs_input?: boolean | string[];
}

export function Automation({ command = false, focus, navigate }: { command?: boolean; focus?: string; navigate: Navigate }) {
  const templates = useData<Template[]>('/automation/templates');
  const runs = useData<Run[]>('/automation/runs', 4000);
  const schedules = useData<Schedule[]>('/automation/schedules', 10000);
  const controls = useData<Control>('/automation/control', 4000);
  const [initial, initialApplication] = (focus ?? '').split(':');
  const [activeId, setActiveId] = useState(initial);
  const [defaults, setDefaults] = useState<Record<string, unknown>>(initialApplication ? { application_id: Number(initialApplication) } : {});
  const [selectedRun, setSelectedRun] = useState<Run['id']>();
  const [scheduled, setScheduled] = useState(false);
  const [notice, setNotice] = useState('');
  const [localError, setLocalError] = useState<Error>();
  const [formVersion, setFormVersion] = useState(0);
  const activeTemplate = templates.data?.find((template) => template.id === activeId) ?? templates.data?.[0];
  const action = useAction<Run | { job_id: number; application_id?: number }>((value, operation) => {
    switch (operation.path) {
      case '/automation/runs':
        if (value && 'id' in value) setSelectedRun(value.id);
        setNotice('Workflow queued.');
        break;
      case '/automation/schedules':
        setNotice('Schedule saved.');
        setScheduled(false);
        break;
      case '/automation/fixture':
        if (value && 'job_id' in value) {
          if (value.application_id) navigate('approvals', String(value.application_id));
          else navigate('jobs', String(value.job_id));
        }
        break;
      default:
        setNotice('Automation updated.');
    }
  });
  const plan = useAction<ResolvedCommand>((data) => {
    setActiveId(data.template_id);
    setDefaults(data.input ?? {});
    setFormVersion((revision) => revision + 1);
    setNotice(data.needs_input === true || (Array.isArray(data.needs_input) && data.needs_input.length) ? 'Review the suggested workflow and enter the required details.' : 'Review the suggested workflow and run it when ready.');
  });
  const control = controls.data;

  function execute(event: FormEvent<HTMLFormElement>, template: Template, createSchedule = false) {
    const { schedule_name, interval_minutes, trigger_on, retry_limit, wall_time, timezone, ...values } = formValues(event);
    setLocalError(undefined);
    setNotice('');
    try {
      const input = { ...defaults, ...Object.fromEntries(template.fields.flatMap((field) => {
        const value = values[field.key];
        if (!value && !field.required) {
          return field.type === 'boolean' ? [[field.key, false]] : [];
        }
        if (['number', 'integer', 'int'].includes(field.type)) return [[field.key, Number(value)]];
        if (field.type === 'boolean') return [[field.key, value === 'on']];
        if (['object', 'array', 'json'].includes(field.type)) return [[field.key, JSON.parse(String(value))]];
        return [[field.key, String(value)]];
      })) };
      for (const field of template.fields) {
        if (!values[field.key] && !field.required && field.type !== 'boolean') delete input[field.key];
      }
      if (createSchedule) action.mutate({ path: '/automation/schedules', body: { name: schedule_name, template_id: template.id, input, interval_minutes: Number(interval_minutes), retry_limit: Number(retry_limit), ...(trigger_on ? { trigger_on } : {}), ...(wall_time ? { wall_time, timezone } : {}) } });
      else action.mutate({ path: '/automation/runs', body: { template_id: template.id, input } });
    } catch {
      setLocalError(new Error('Check the JSON format for workflow inputs.'));
    }
  }

  return <>
    <PageHead title={command ? 'AI Command Center' : 'Automation Studio'} description={command ? 'Describe the work you want to do, then review the workflow before running it.' : 'Configure recurring workflows and review runs, dependencies, and execution logs.'}>
      {control && <div className="button-row">
        <button className="button secondary" disabled={action.isPending || control.emergency_stopped} onClick={() => action.mutate({ path: '/automation/control', body: { action: control.paused ? 'resume' : 'pause' } })}>{control.paused ? <Play size={16} /> : <Pause size={16} />}{control.paused ? 'Resume' : 'Pause'}</button>
        <button className={`button ${control.emergency_stopped ? 'secondary' : 'danger'}`} disabled={action.isPending} onClick={() => action.mutate({ path: '/automation/control', body: { action: control.emergency_stopped ? 'reset' : 'stop' } })}><CircleStop size={16} />{control.emergency_stopped ? 'Reset stop' : 'Emergency stop'}</button>
      </div>}
    </PageHead>
    {notice && <Notice>{notice}</Notice>}<ErrorText error={templates.error || runs.error || schedules.error || controls.error || (!scheduled && action.error) || localError} />
    {activeTemplate?.id === 'resume_application_assistant' && <Notice>Schedule daily searches and review new drafts together in Approval Center. Open start-assistant.bat and sign in once to let supported employer forms open and fill in background tabs.</Notice>}
    {command && <Panel title="Plan a workflow" description="Try “Prepare my shortlisted opportunities” or “Run a weekly career analysis.”">
      <form className="panel-form form-grid" onSubmit={(event) => plan.mutate({ path: '/automation/command', body: formValues(event) })}>
        <Field label="What would you like to do?" wide><textarea name="command" rows={3} required placeholder="Find recently posted software engineering jobs…" /></Field>
        <ErrorText error={plan.error} /><button className="button primary wide" disabled={plan.isPending}><Sparkles size={17} /> {plan.isPending ? 'Planning…' : 'Plan workflow'}</button>
      </form>
    </Panel>}
    <div className="dashboard-grid automation-grid">
      <Panel title="Workflow templates" description="Pick a workflow to configure." action={control && <Badge value={control.emergency_stopped ? 'stopped' : control.paused ? 'paused' : 'accepting runs'} />}>
        {templates.isPending ? <Loading /> : templates.data?.length ? <div className="simple-list">{templates.data.map((item) => <button className={`job-line ${item.id === activeTemplate?.id ? 'selected' : ''}`} key={item.id} aria-pressed={item.id === activeTemplate?.id} onClick={() => { setActiveId(item.id); setDefaults({}); setFormVersion(0); setLocalError(undefined); }}>
          <span className="stat-icon violet"><GitBranch size={17} /></span><span className="row-main"><b>{item.title}</b><small>{item.description}</small></span>
        </button>)}</div> : <Empty title="No templates available">Workflow templates appear when automation is configured.</Empty>}
      </Panel>
      {activeTemplate && <Panel title={activeTemplate.title} description={activeTemplate.description}>
        <ol className="workflow-chain">{activeTemplate.steps.map((step) => <li key={step.id}><span className="chain-node" /><div><b>{step.title}</b>{step.depends_on.length > 0 && <small>After {step.depends_on.map((id) => activeTemplate.steps.find((point) => point.id === id)?.title ?? label(id)).join(', ')}</small>}</div></li>)}</ol>
        <form className="panel-form form-grid" key={`${activeTemplate.id}:${formVersion}`} onSubmit={(event) => execute(event, activeTemplate)}>
          <TemplateFields template={activeTemplate} defaults={defaults} />
          <div className="button-row wide"><button className="button primary" disabled={action.isPending || control?.paused || control?.emergency_stopped}><Play size={16} /> Run workflow</button>
            {activeTemplate.schedulable !== false && <button type="button" className="button secondary" onClick={() => { action.reset(); setScheduled(true); }}><CalendarClock size={16} /> Schedule</button>}</div>
        </form>
      </Panel>}
    </div>
    <Panel title="Execution history" description="Open a run to see its results and activity.">
      {runs.isPending ? <Loading /> : runs.data?.length ? <div className="table-scroll"><table><thead><tr><th>Workflow</th><th>Status</th><th>Created</th><th>Attempt</th><th><span className="visually-hidden">Logs</span></th></tr></thead><tbody>
        {runs.data.map((item) => <tr key={item.id}><td><b>{templates.data?.find((template) => template.id === item.template_id)?.title ?? label(item.template_id)}</b></td><td><Badge value={item.status} /></td><td>{date(item.created_at)}</td><td>{item.attempt}</td><td><button className="text-button" onClick={() => { action.reset(); setSelectedRun(item.id); }}><Terminal size={16} /> View results</button></td></tr>)}
      </tbody></table></div> : <Empty title="No workflow runs">Run a template to see execution status and logs.</Empty>}
    </Panel>
    {!command && <>
      <Panel title="Schedules" description="Recurring workflows persist across application restarts.">
        {schedules.isPending ? <Loading /> : schedules.data?.length ? <div className="section-rows">{schedules.data.map((schedule) => <div key={schedule.id}>
          <span><b>{schedule.name}</b><small>{formatInterval(schedule.interval_minutes)} · Next {date(schedule.next_run_at)}</small></span>
          <button className="button secondary" disabled={action.isPending} onClick={() => action.mutate({ path: `/automation/schedules/${schedule.id}`, method: 'PATCH', body: { enabled: !schedule.enabled } })}>{schedule.enabled ? 'Pause' : 'Enable'}</button>
          <button className="icon-button destructive-icon" aria-label={`Delete schedule ${schedule.name}`} disabled={action.isPending} onClick={() => { if (window.confirm(`Delete schedule “${schedule.name}”?`)) action.mutate({ path: `/automation/schedules/${schedule.id}`, method: 'DELETE' }); }}><Trash2 size={16} /></button>
        </div>)}</div> : <Empty title="No schedules">Choose a workflow and set how often to run it.</Empty>}
      </Panel>
      <Panel title="Browser test lab" description="Create a labeled local application to test approval, form completion, and confirmation.">
        <div className="panel-form"><button className="button secondary" disabled={action.isPending} onClick={() => action.mutate({ path: '/automation/fixture' })}><FlaskConical size={17} /> Create test opportunity</button></div>
      </Panel>
    </>}
    {command && <AiAssist />}
    {scheduled && activeTemplate && <Modal title={`Schedule ${activeTemplate.title}`} close={() => setScheduled(false)}><form className="form-grid" onSubmit={(event) => execute(event, activeTemplate, true)}>
      <Field label="Schedule name" wide><input name="schedule_name" defaultValue={activeTemplate.title} required /></Field>
      <Field label="Repeat"><select name="interval_minutes"><option value="1440">Daily</option><option value="10080">Weekly</option></select></Field>
      <Field label="Retry limit"><input name="retry_limit" type="number" min="0" max="5" defaultValue="2" required /></Field>
        <Field label="Local start time (optional)"><input name="wall_time" type="time" /></Field>
        <Field label="Time zone"><input name="timezone" defaultValue={Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Kolkata'} /></Field>
      <Field label="Also run after a successful workflow" wide><select name="trigger_on"><option value="">No dependency</option>{templates.data?.filter((item) => item.id !== activeTemplate.id && item.schedulable !== false).map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}</select></Field>
      <TemplateFields template={activeTemplate} defaults={defaults} />
      <ErrorText error={action.error || localError} /><button className="button primary wide" disabled={action.isPending}><Plus size={16} /> Save schedule</button>
    </form></Modal>}
    {selectedRun !== undefined && <RunDetail id={selectedRun} openRun={setSelectedRun} close={() => setSelectedRun(undefined)} />}
  </>;
}

function TemplateFields({ template, defaults }: { template: Template; defaults: Record<string, unknown> }) {
  return <>{template.fields.map((field) => {
    const initial = defaults[field.key] ?? field.default;
    const value = pretty(initial);
    if (field.type === 'boolean') return <label key={field.key} className="check wide"><input name={field.key} type="checkbox" defaultChecked={Boolean(initial)} />{field.label}</label>;
    if (field.options?.length) return <Field key={field.key} label={field.label}><select name={field.key} required={field.required} defaultValue={value}><option value="">Choose an option</option>{field.options.map((option) => <option key={option} value={option}>{label(option)}</option>)}</select></Field>;
    const number = ['number', 'integer', 'int'].includes(field.type);
    return <Field key={field.key} label={field.label} wide={['array', 'object', 'json', 'textarea'].includes(field.type)}>
      {['array', 'object', 'json', 'textarea'].includes(field.type) ? <textarea name={field.key} required={field.required} defaultValue={value} rows={3} /> :
        <input name={field.key} required={field.required} type={number ? 'number' : 'text'} min={field.min} max={field.max} defaultValue={value} />}
    </Field>;
  })}</>;
}

function RecruitmentResults({ run, openRun }: { run: Run; openRun: (id: number) => void }) {
  const retry = useAction<Run>(next => openRun(next.id));
  const result = run.result as { source?: { role?: string; location?: string; source?: string; candidates?: unknown[]; sources?: {name: string; status: string}[] }; discover?: {job_ids: number[]}; prepare?: {application_ids: number[]} } | undefined;
  if (!run.opportunities || !result?.discover) return null;
  const source = result.source;
  const count = result.discover.job_ids.length;
  return <section className="details-card"><h3>{count} matched {count === 1 ? 'job' : 'jobs'} · {result.prepare?.application_ids.length ?? 0} application drafts</h3>
    {source && <p>{[source.role, source.location, source.source === 'workspace' ? 'Stored opportunities' : 'Public board search'].filter(Boolean).join(' · ')}</p>}
    {!count && <Notice>{source?.candidates?.length ? 'Candidates were found, but none passed the score and eligibility checks.' : 'No new openings matched these filters. Jobs already in your pipeline are excluded.'}</Notice>}
    {!count && run.search_country && <button className="button primary" disabled={retry.isPending} onClick={() => retry.mutate({ path: '/automation/runs', body: {
      template_id: 'recruitment_manager', input: { ...run.input, discovery: 'refresh public boards', opportunities: 'internships', location: run.search_country, role: 'Software Engineer' }
    } })}>Search software internships across {run.search_country}</button>}
    <ErrorText error={retry.error} />
    {run.opportunities.map(job => <div className="details-card" key={job.id}><a href={'#jobs/' + job.id}><strong>{job.title}</strong></a><p>{job.company} · {job.location}</p>{job.application_id && <a className="button secondary" href={'#applications/' + job.application_id}>Open application · {label(job.stage ?? 'draft')}</a>}</div>)}
    <div className="button-row"><a className="button secondary" href="#applications">Application pipeline</a><a className="button secondary" href="#jobs">Browse job listings</a></div>
    {!!source?.sources?.length && <details><summary>Sources checked</summary>{source.sources.map(s => <p key={s.name}>{s.name} · {label(s.status)}</p>)}</details>}
  </section>;
}

function RunDetail({ id, close, openRun }: { id: Run['id']; close: () => void; openRun: (id: number) => void }) {
  const query = useData<Run>(`/automation/runs/${id}`, 2000);
  const run = query.data;
  const action = useAction();
  const browser = (run?.result as { browser?: { application_id?: number; screenshot?: boolean } } | undefined)?.browser;
  return <Modal title={`Workflow run ${id}`} close={close}>
    <ErrorText error={query.error || action.error} />
    {query.isPending && <Loading />}
    {run && <>
      <div className="button-row"><Badge value={run.status} /><span>{label(run.template_id)}</span>{['queued', 'running', 'retry_scheduled'].includes(run.status) && <button className="button danger" onClick={() => action.mutate({ path: `/automation/runs/${id}/cancel` })} disabled={action.isPending}><CircleStop size={16} /> Cancel run</button>}</div>
      {run.error && <ErrorText error={run.error} />}
      <RecruitmentResults run={run} openRun={openRun} />
      <ol className="run-logs">{run.logs?.map((log, index) => <li key={index}><div><Badge value={log.level} /><b>{label(log.step)}</b><time dateTime={log.created_at}>{new Date(log.created_at).toLocaleTimeString()}</time></div><p>{log.message}</p></li>)}</ol>
      {!run.logs?.length && <Empty title="No logs yet">Agent logs appear as steps execute.</Empty>}
      {browser?.screenshot && browser.application_id && <a className="button secondary" href={`/api/automation/fixture/${browser.application_id}/screenshot`} target="_blank" rel="noreferrer">Review confirmation screenshot</a>}
      {run.result !== undefined && run.result !== null && <details className="details-card"><summary>Run result</summary><pre className="pre-text">{pretty(run.result)}</pre></details>}
    </>}
  </Modal>;
}

function AiAssist() {
  const integrations = useData<Integrations>('/integrations');
  const usage = useData<{ provider: string; status: string; requests: number; input_chars: number; output_chars: number }[]>('/ai/usage');
  const [draft, setDraft] = useState('');
  const providers = integrations.data?.providers.filter((provider) => provider.available) ?? [];
  const action = useAction<{ text: string }>((result) => setDraft(result.text));
  return <Panel title="Draft with an AI provider" description="Only include information you want to send to the selected provider.">
    <form className="panel-form form-grid" onSubmit={(event) => action.mutate({ path: '/ai/assist', body: formValues(event) })}>
      <Field label="Provider"><select name="provider" required>{providers.length ? providers.map((item) => <option key={item.name} value={item.name}>{label(item.name)}</option>) : <option value="">No providers available</option>}</select></Field>
      <Field label="Task"><select name="task">{['plan', 'research', 'interview', 'review'].map(task => <option key={task} value={task}>{label(task)}</option>)}</select></Field>
      <Field label="Context" wide><textarea name="text" rows={4} required /></Field>
      <ErrorText error={integrations.error || action.error} />
      <button className="button secondary wide" disabled={action.isPending || !providers.length}><Activity size={16} /> {action.isPending ? 'Generating…' : 'Generate draft'}</button>
      {draft && <Field label="Generated draft" wide><textarea rows={8} value={draft} onChange={(event) => setDraft(event.target.value)} /></Field>}
      {!!usage.data?.length && <details className="details-card wide"><summary>Provider usage</summary>{usage.data.map(row => <p key={row.provider + row.status}>{label(row.provider)} · {row.requests} {row.status} · {row.input_chars} input and {row.output_chars} output characters</p>)}</details>}
    </form>
  </Panel>;
}

function formatInterval(minutes: number) {
  if (minutes === 1440) return 'Daily';
  if (minutes === 10080) return 'Weekly';
  return `Every ${minutes} minutes`;
}
