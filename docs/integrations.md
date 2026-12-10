# Integration matrix

| Platform | Discovery | Application, email, or event handling |
| --- | --- | --- |
| Greenhouse | Documented public board API | Assisted Only |
| Lever | Documented public postings API | Assisted Only |
| Ashby | Documented public postings API | Assisted Only |
| Himalayas | Public remote jobs search ranked against the selected resume | Open original Himalayas listing |
| LinkedIn Jobs, Indeed, and Naukri | Resume-derived searches opened on each portal | Apply using your browser session |
| Unstop | Copy the resume-derived title and open Unstop's search | Apply using your browser session |
| LinkedIn Sales Navigator | Saved people-search filters, manual lead capture and authorized contact imports | Company and opportunity links, outreach review and manual contact history |
| ChatGPT reports | Import structured job, email and lead records from an existing task | Reconcile repeat records in the local CRM |
| Internshala, Wellfound, Glassdoor, Foundit, Cutshort, Instahyre | Assisted Only via link import | Manual navigation |
| Workday, SmartRecruiters, Google Careers, Microsoft Careers, Amazon Jobs, other career sites | Assisted Only via link import | Manual navigation |
| Gmail | Requires Authorization | Read-only recruitment email sorting and association |
| Google Calendar | Requires Authorization | Private interview event after explicit user action |
| Browser lab | Synthetic fixture | Automated submission and receipt local to the controlled lab |

Sources for public adapters and authentication include the [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html), [Lever Postings API](https://github.com/lever/postings-api), [Ashby Job Postings API](https://developers.ashbyhq.com/docs/public-job-posting-api), [Google web server OAuth](https://developers.google.com/identity/protocols/oauth2/web-server), and [Codex noninteractive mode](https://learn.chatgpt.com/docs/non-interactive-mode).

The native portal searches open in your regular browser session. LinkedIn and Indeed keep their search results on their sites. CareerPilot's in-app results use public employer boards and the [Himalayas Remote Jobs API](https://himalayas.app/docs/remote-jobs-api). You can set `CAREERPILOT_HIMALAYAS_API_KEY` to use your own free Himalayas API key. Searches work without a key at the public rate limit.

