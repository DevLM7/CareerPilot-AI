import { useState } from 'react';
import type { FormEvent } from 'react';
import { ArrowUpRight, Search, Sparkles } from 'lucide-react';
import type { Job, Resume } from './api';
import { Badge, Empty, ErrorText, Field, Loading, Modal, Notice, OriginalLink, useAction, useData } from './ui';

type SearchPlan = {
  role: string;
  roles: string[];
  location: string;
  skills: string[];
  include_remote: boolean;
};

type SearchResult = SearchPlan & {
  jobs: (Job & { resume_score: number; resume_reasons: string[] })[];
  sources: { name: string; status: string; count?: number }[];
};

function searchLinks(role: string, location: string) {
  const slug = (text: string) => text.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const roleSlug = slug(role);
  const locationSlug = slug(location);
  return [
    { name: 'LinkedIn', url: 'https://www.linkedin.com/jobs/search/?' + new URLSearchParams({ keywords: role, location }) },
    { name: 'Indeed', url: 'https://in.indeed.com/jobs?' + new URLSearchParams({ q: role, l: location }) },
    { name: 'Naukri', url: roleSlug
      ? 'https://www.naukri.com/' + roleSlug + '-jobs' + (locationSlug ? '-in-' + locationSlug : '')
      : 'https://www.naukri.com/jobs-in-india' },
  ];
}

export function ResumeJobFinder({ initialResume, close, openResumes, selectJob }: {
  initialResume?: number; close: () => void; openResumes: () => void; selectJob: (id: number) => void;
}) {
  const resumes = useData<Resume[]>('/resumes');
  const [selected, setSelected] = useState(initialResume);
  const available = resumes.data ?? [];
  const resume = available.find((item) => item.id === selected) ?? available.find((item) => item.verified) ?? available[0];

  return <Modal title="Find jobs from your resume" close={close}>
    <ErrorText error={resumes.error} />
    {resumes.isPending ? <Loading /> : resume ? <>
      <Field label="Resume">
        <select value={resume.id} onChange={(event) => setSelected(Number(event.target.value))}>
          {available.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select>
      </Field>
      <SearchResume key={resume.id} id={resume.id} selectJob={selectJob} />
    </> : !resumes.error && <Empty title="Save a resume to get started" action={
      <button type="button" className="button primary" onClick={openResumes}>Open Resume Studio</button>
    }>CareerPilot uses your saved resume to suggest job titles and match public postings.</Empty>}
  </Modal>;
}

function SearchResume({ id, selectJob }: { id: number; selectJob: (id: number) => void }) {
  const path = '/resume-job-search/' + id;
  const suggested = useData<SearchPlan>(path);
  const search = useAction<SearchResult>();
  const [roleInput, setRoleInput] = useState<string>();
  const [locationInput, setLocationInput] = useState<string>();
  const [remote, setRemote] = useState(true);
  const [copyNotice, setCopyNotice] = useState('');
  const role = (roleInput ?? suggested.data?.role ?? '').trim();
  const location = (locationInput ?? suggested.data?.location ?? '').trim();
  const results = search.data;

  function find(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    search.mutate({ path, body: { role, location, include_remote: remote } });
  }

  async function copyForUnstop() {
    try {
      await navigator.clipboard.writeText(role);
      setCopyNotice('Search title copied.');
    } catch {
      setCopyNotice('Search for ' + role + ' on Unstop.');
    }
  }

  return <div className="section-stack">
    <ErrorText error={suggested.error} />
    {suggested.isPending && <Loading />}
    <form className="form-grid" onSubmit={find}>
      <Field label="Target job title"><input list="resume-suggested-roles" required maxLength={100} disabled={search.isPending}
        value={roleInput ?? suggested.data?.role ?? ''} placeholder="e.g. Data Analyst"
        onChange={(event) => { setRoleInput(event.target.value); search.reset(); }} />
        <datalist id="resume-suggested-roles">{suggested.data?.roles.map((item) => <option key={item} value={item} />)}</datalist>
      </Field>
      <Field label="Preferred job location"><input maxLength={100} disabled={search.isPending}
        value={locationInput ?? suggested.data?.location ?? ''} placeholder="Anywhere"
        onChange={(event) => { setLocationInput(event.target.value); search.reset(); }} /></Field>
      {suggested.data?.skills.length ? <div className="button-row wide" aria-label="Skills found in your resume">
        {suggested.data.skills.slice(0, 10).map((skill) => <Badge key={skill} value={skill} />)}
      </div> : null}
      <label className="check wide"><input type="checkbox" checked={remote} disabled={search.isPending} onChange={(event) => {
        setRemote(event.target.checked); search.reset();
      }} /><span>Include remote jobs</span></label>
      <button className="button primary wide" disabled={!role || search.isPending}>
        <Search size={17} /> {search.isPending ? 'Finding matching jobs…' : 'Find matching jobs'}
      </button>
    </form>
    {role && <section className="details-card">
      <h3>Search on job portals</h3>
      <p className="muted">Open LinkedIn, Indeed, or Naukri with your search terms already filled in. For Unstop, copy the title and use its search box.</p>
      <div className="button-row">
        {searchLinks(role, location).map((site) => <OriginalLink key={site.name} href={site.url}>Search {site.name}</OriginalLink>)}
        <button type="button" className="button secondary" onClick={copyForUnstop}>Copy title for Unstop</button>
        <OriginalLink href="https://unstop.com/jobs-and-internships">Open Unstop</OriginalLink>
      </div>
      {copyNotice && <Notice>{copyNotice}</Notice>}
    </section>}
    {search.isPending && <Notice>Checking public employer boards and matching listings against your resume.</Notice>}
    <ErrorText error={search.error} />
    {results && <section className="section-stack">
      <h3>{results.jobs.length ? 'Matches found in CareerPilot' : 'No matching listings found'}</h3>
      <p className="muted">Ranked for {results.role}{results.location && ' · ' + results.location}. Review location and eligibility before applying.</p>
      <div className="button-row" aria-label="Job source status">
        {results.sources.map((source) => <Badge key={source.name} value={source.name + ' · ' + source.status} />)}
      </div>
      {!results.jobs.length ? <p>Try a related title or use the portal searches above.</p> : results.jobs.map((job) =>
        <article key={job.id} className="details-card">
          <div className="button-row">
            <h4>{job.title}</h4><Badge value={job.resume_score + '% resume match'} />
          </div>
          <p className="muted">{[job.company, job.location, job.source === 'himalayas' ? 'Himalayas' : job.source].filter(Boolean).join(' · ')}</p>
          <p>{job.resume_reasons.join(' · ')}</p>
          <div className="button-row">
            <button className="button secondary" onClick={() => selectJob(job.id)} type="button">View match <ArrowUpRight size={15} /></button>
            <OriginalLink href={job.url}>Original listing</OriginalLink>
          </div>
        </article>)}
    </section>}
  </div>;
}

