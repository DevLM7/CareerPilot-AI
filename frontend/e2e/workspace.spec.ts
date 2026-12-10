import { expect, test } from '@playwright/test';

const profile = { name: 'Taylor Test', skills: ['Python'], roles: ['Python Developer'], preferences: {}, weights: {} };
const analytics = { discovered: 1, eligible: 1, prepared: 0, pending: 0, submitted: 0, interviews: 0, offers: 0, response_rate: 0, by_status: {}, by_source: {}, daily_activity: [] };
const job = { id: 1, title: 'Python Developer', company: 'Example Testing', location: 'Remote', description: 'Python engineering', source: 'manual', shortlisted: false, url: 'https://example.com/career', match: {
  score: 92, eligibility: 'eligible', matching_skills: ['Python'], missing_skills: [], reasons: ['Match on verified skills'], risks: [], components: {},
} };

test('signs in, opens a job, and approves its prepared version', async ({ page }) => {
  const hash = 'a'.repeat(64);
  let authenticated = false;
  let application: Record<string, unknown> | undefined;
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    const method = route.request().method();
    if (path === '/api/session') {
      if (method === 'POST') {
        expect(route.request().postDataJSON()).toEqual({ password: 'local-test-password' });
        authenticated = true;
      }
      if (method === 'DELETE') authenticated = false;
      return route.fulfill({ json: { authenticated, csrf: authenticated ? 'test-csrf' : '' } });
    }
    if (path === '/api/jobs/1/prepare') {
      expect(route.request().headers()['x-csrf-token']).toBe('test-csrf');
      application = { id: 11, job_id: 1, job, status: 'awaiting_approval', content_hash: hash, timeline: [], content: { cover_letter: 'A prepared test cover letter.', resume_text: 'A verified test resume.', answers: {}, requires_information: [] } };
      return route.fulfill({ json: application });
    }
    if (path === '/api/applications/11/approve') {
      expect(route.request().postDataJSON()).toEqual({ content_hash: hash, confirm_sensitive: false });
      application = { ...application, status: 'approved' };
      return route.fulfill({ json: application });
    }
    const data: Record<string, unknown> = {
      '/api/profile': profile, '/api/analytics': analytics, '/api/jobs': [job],
      '/api/jobs/1': job, '/api/applications': application ? [application] : [],
      '/api/applications/11': application, '/api/interviews': [], '/api/notifications': [],
    };
    return route.fulfill({ json: data[path] ?? [] });
  });

  await page.goto('/');
  await page.getByLabel('Workspace password').fill('local-test-password');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Welcome, Taylor' })).toBeVisible();
  await page.getByRole('navigation').getByRole('link', { name: 'Job Discovery' }).click();
  await page.getByRole('button', { name: /Python Developer/ }).click();
  await page.getByRole('button', { name: 'Prepare application' }).click();
  await expect(page.getByRole('heading', { name: 'Application review' })).toBeVisible();
  await expect(page.getByRole('paragraph').filter({ hasText: 'A prepared test cover letter.' })).toBeVisible();
  await page.getByRole('button', { name: 'Approve this version' }).click();
  await expect(page.getByText('Approved', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Close dialog' }).click();
  await page.getByRole('navigation').getByRole('link', { name: 'Settings' }).click();
  await page.getByRole('button', { name: 'Workspace', exact: true }).click();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in to CareerPilot' })).toBeVisible();
});

test('uses mobile navigation and shows integration status', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route('**/api/**', async (route) => {
    const routes: Record<string, unknown> = {
      '/api/session': { authenticated: true, csrf: 'test-csrf' },
      '/api/profile': { ...profile, education: [], experience: [], projects: [], certifications: [], preferences: {}, weights: {} },
      '/api/analytics': analytics,
      '/api/integrations': { platforms: [{ name: 'LinkedIn Jobs', status: 'Assisted Only', discovery: 'Link import', applications: 'Manual' }], google: { configured: false, connected: false }, providers: [] },
    };
    await route.fulfill({ json: routes[new URL(route.request().url()).pathname] ?? [] });
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Open navigation' }).click();
  await page.getByRole('navigation').getByRole('link', { name: 'Settings' }).click();
  await page.getByRole('button', { name: 'Integrations' }).click();
  await expect(page.getByRole('cell', { name: 'LinkedIn Jobs' })).toBeVisible();
  await expect(page.getByRole('cell', { name: 'Assisted Only' })).toBeVisible();
});

test('opens a resume-matched LinkedIn search and finds live matches without importing links', async ({ page }) => {
  const resume = { id: 8, title: 'Software resume', verified: true, version: 1, created_at: '2026-12-01', text: 'Backend Engineer\nPython' };
  const plan = { role: 'Backend Developer', roles: ['Backend Developer'], location: 'Pune', skills: ['Python'], include_remote: true };
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/resume-job-search/8' && route.request().method() === 'POST') {
      expect(route.request().postDataJSON()).toEqual({ role: 'Backend Developer', location: 'Bengaluru', include_remote: true });
      return route.fulfill({ json: { ...plan, location: 'Bengaluru', sources: [{ name: 'Himalayas', status: 'updated' }], jobs: [
        { ...job, title: 'Backend Engineer', source: 'himalayas', resume_score: 87, resume_reasons: ['Resume skills mentioned: Python'] },
      ] } });
    }
    const data: Record<string, unknown> = {
      '/api/session': { authenticated: true, csrf: 'test-csrf' },
      '/api/profile': profile, '/api/resumes': [resume], '/api/resume-job-search/8': plan,
    };
    return route.fulfill({ json: data[path] ?? [] });
  });

  await page.goto('/#resumes');
  await page.getByRole('button', { name: 'Find jobs from resume', exact: true }).click();
  await page.getByLabel('Preferred job location').fill('Bengaluru');
  const link = new URL((await page.getByRole('link', { name: 'Search LinkedIn' }).getAttribute('href'))!);
  expect(link.hostname).toBe('www.linkedin.com');
  expect(link.searchParams.get('keywords')).toBe('Backend Developer');
  expect(link.searchParams.get('location')).toBe('Bengaluru');
  await page.getByRole('button', { name: 'Find matching jobs' }).click();
  await expect(page.getByRole('heading', { name: 'Backend Engineer' })).toBeVisible();
  await expect(page.getByText('Resume skills mentioned: Python')).toBeVisible();
});
