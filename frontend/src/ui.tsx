import type { FormEvent, ReactNode } from 'react';
import { useEffect, useId, useRef } from 'react';
import { AlertCircle, ArrowUpRight, Circle, ClipboardList, LoaderCircle, X } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, label } from './api';

export function useData<T>(path: string, poll?: number, enabled = true) {
  return useQuery({ queryKey: [path], queryFn: () => api<T>(path), refetchInterval: poll, enabled });
}

type Operation = { path: string; method?: string; body?: unknown };

export function useAction<T = unknown>(onSuccess?: (data: T, operation: Operation) => void) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ path, method, body }: Operation) => api<T>(path, method ?? 'POST', body),
    onSuccess: (data, operation) => {
      client.invalidateQueries({ predicate: (query) => query.queryKey[0] !== 'session' });
      onSuccess?.(data, operation);
    },
  });
}

export function ErrorText({ error }: { error: unknown }) {
  return error ? <p role="alert" className="notice notice-error"><AlertCircle size={17} />{String(error instanceof Error ? error.message : error)}</p> : null;
}

export function Notice({ children }: { children: ReactNode }) {
  return <p role="status" className="notice">{children}</p>;
}

export function Loading() {
  return <div className="loading" role="status"><LoaderCircle size={19} className="spin" /> Loading workspace…</div>;
}

export function Empty({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return <div className="empty"><span className="empty-icon"><ClipboardList size={22} /></span><b>{title}</b><p>{children}</p>{action}</div>;
}

export function Badge({ value, tone }: { value: string; tone?: string }) {
  const inferred = /eligible|verified|connected|succeeded|offer|ready|fully supported/.test(value) &&
    !/ineligible|unverified|disconnected/.test(value) ? 'green' :
    /reject|ineligible|failed|expired|stopped/.test(value) ? 'red' :
    /uncertain|pending|awaiting|requires|retry|paused/.test(value) ? 'amber' : 'violet';
  return <span className={`badge ${tone ?? inferred}`}><Circle size={7} fill="currentColor" />{label(value)}</span>;
}

export function PageHead({ title, description, children }: { title: string; description: string; children?: ReactNode }) {
  return <header className="page-head"><div><h1>{title}</h1><p>{description}</p></div><div className="head-actions">{children}</div></header>;
}

export function Panel({ title, description, action, children, className = '' }: { title: string; description?: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}><header className="panel-head"><div><h2>{title}</h2>{description && <p>{description}</p>}</div>{action}</header>{children}</section>;
}

export function Field({ label: name, children, wide = false }: { label: string; children: ReactNode; wide?: boolean }) {
  return <label className={`field ${wide ? 'wide' : ''}`}><span>{name}</span>{children}</label>;
}

export function Modal({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return <dialog ref={dialog} className="modal" aria-labelledby={titleId} onCancel={(event) => { event.preventDefault(); close(); }}>
    <header><h2 id={titleId}>{title}</h2><button type="button" className="icon-button" aria-label="Close dialog" onClick={close}><X size={20} /></button></header>
    <div className="modal-body">{children}</div>
  </dialog>;
}

export function OriginalLink({ href, children }: { href?: string; children: ReactNode }) {
  if (!href) return null;
  return <a className="button secondary" href={href} target="_blank" rel="noreferrer">{children}<ArrowUpRight size={15} /></a>;
}

export function formValues(event: FormEvent<HTMLFormElement>) {
  event.preventDefault();
  return Object.fromEntries(new FormData(event.currentTarget));
}

export function whenEmpty<T>(data: T[] | undefined, view: (data: T[]) => ReactNode, empty: ReactNode) {
  return data?.length ? view(data) : empty;
}
