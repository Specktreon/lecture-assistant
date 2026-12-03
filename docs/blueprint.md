# AI Lecture Assistant — Technical Blueprint v1

Dec 2, 2026 · @Ridha

## Executive summary

The product is feasible today with off-the-shelf models, at about 1.2 USD of AI cost per lecture hour and about 220–250 USD a month for a 3-course pilot. The hard parts are capturing clean audio on an iPhone and getting university data-protection approval, not the AI.

**Recommended prototype in one paragraph.** One Next.js app for all roles and one FastAPI modular monolith (processes `api`, `ingest`, `worker`), on Supabase Postgres, Auth and Storage in Paris, plus Redis. The iPhone records in Safari with a wireless lavalier mic and streams numbered audio frames over a WebSocket. A hosted streaming ASR produces live text. Final sentences are translated once per language with Claude Haiku 5.5 and pushed to students over Server-Sent Events. After the lecture, a more accurate batch ASR pass, Claude Sonnet 5.5 notes with mandatory transcript citations, and a verifier pass produce drafts that the teacher corrects and publishes.

**Key decisions and why**

1. **Two ASR passes.** A fast streaming model for the live view and a cheaper, more accurate batch model for the official transcript. Pick both from a bake-off on 3 real lectures in week 1–2; Mistral's Voxtral family is the default (EU vendor, open-weight path).
2. **LLM translation, not a translation model.** It uses context and the slide glossary, costs cents per lecture, and avoids the non-commercial licenses of SeamlessM4T and NLLB.
3. **Grounded generation.** Every note block and flashcard cites transcript segments; unsupported content is flagged for the teacher, never silently published.
4. **SSE for students, WebSocket for the recorder.** Reconnect and gap-fill come built in; 300 viewers cost the same as 3.
5. **Browser recording is foreground-only.** Plan a thin native iOS wrapper as the fallback, decided by a device test in week 1.
6. **APIs now, self-hosting later.** A dedicated GPU costs more than the pilot's whole AI bill; adapters keep the self-hosted path open.

**First working prototype by week 12; pilot-ready by about week 22** with 2–3 developers. Seven decisions need your input (Section 17); each has a default so work can start now.

## 1. Requirements review: what the brief gets wrong or leaves open

The brief is sound overall, but 12 issues will cause rework if they are not settled before coding. The three that matter most are iPhone browser recording, microphone placement and the GDPR status of classroom audio.

| # | Issue | Why it matters | Recommendation |
| --- | --- | --- | --- |
| 1 | iPhone browser recording stops when the screen locks or Safari leaves the foreground | A 2-hour lecture can silently lose audio | Treat browser recording as foreground-only: Screen Wake Lock, plugged-in phone, local chunk buffer, loud on-screen warnings. Plan a thin native iOS recorder for the pilot (Phase 8). |
| 2 | An iPhone on the desk is a poor microphone for a lecturer who walks around | Audio quality drives ASR accuracy more than model choice | Budget a wireless lavalier mic (about 150–250 EUR) that plugs into the iPhone. It also keeps student voices out of the recording. |
| 3 | Live transcript cannot be teacher-reviewed, yet the brief wants all materials reviewed before students see them | Contradiction | Label live content "Live — unreviewed". Post-lecture drafts stay hidden until the teacher publishes. Make the transcript auto-publish rule a per-course setting. |
| 4 | Two join mechanisms: course code and lecture code or link | Unclear who may join what | Course code = enrollment. Lecture link = shortcut that only works for enrolled students; an unenrolled student who opens it is sent to the course join flow. |
| 5 | Students who speak in class are recorded but did not consent | GDPR (France: CNIL) — voice is personal data | Lavalier mic on the teacher only, a visible recording notice in the room and the app, no diarization of students, and a teacher "pause" button for discussions. |
| 6 | Unauthorized downloads cannot be fully prevented for content a student can read | Expectation risk | Enforce access with short-lived signed URLs, per-user rate limits and a name/email watermark on PDFs. Say plainly this deters, it does not prevent. |
| 7 | Using US AI APIs with French student data | GDPR transfers, university DPO approval | Prefer EU-hosted processing or providers with an EU region and a signed DPA. Never send student identity to AI providers — only lecture audio and text. |
| 8 | Per-student analytics can read as surveillance | Trust and GDPR proportionality | Admins see per-user auth events; teachers see only aggregated course engagement (minimum group size 5). Students see their own data. |
| 9 | Live translation of partial ASR text flickers and costs money on every revision | UX and cost | Translate only finalized segments, once per target language, cached and fanned out to all students. |
| 10 | Professors code-switch (French lecture, English terms) | Language-locked ASR mangles terms | Pick an ASR that handles FR and EN in one stream; feed slide vocabulary as keyterms. |
| 11 | Missing numbers: students per lecture, lectures per week, average length, budget | Cost and sizing depend on them | This blueprint assumes 3 courses, 150 students and 40 lecture hours a month for the pilot (see Section 12). |
| 12 | Missing: university single sign-on, accessibility law, retention period | Future integration and compliance | Design auth so SAML/CAS (Renater, eduGAIN) can be added later; follow WCAG 2.2 AA (French RGAA aligns with it); default audio retention 90 days. |

Two smaller points: the prototype rule "an admin may also act as a teacher" means users need a set of roles, not a single role column. And the product will also help deaf and hard-of-hearing students, which strengthens the case to universities and raises the accessibility bar.

## 2. Product specification (Deliverable 1)

The product is one responsive web app where a lecture is recorded once, transcribed once, translated once per language, and turned into teacher-approved study materials that students keep all year.

**Primary users.** International students in French universities following English- or French-taught courses. Secondary beneficiaries: deaf and hard-of-hearing students, students who miss a lecture, and teachers who want reusable course notes.

**Core value, in order.** (1) Follow the lecture live in your own language. (2) Get a complete, corrected transcript afterwards. (3) Revise from structured notes and flashcards the teacher has approved.

### Roles

| Role | Gets an account by | Can do |
| --- | --- | --- |
| Student | Self-registration + email verification | Join courses by code, follow live lectures, read published materials, study flashcards, see own activity |
| Teacher | Admin invitation email, sets own password | Manage assigned courses and lectures, record, upload slides, correct transcripts, edit and publish materials |
| Admin | Created by another admin (first admin by a seed script) | Everything, plus users, courses, teacher assignment, settings, analytics, system status |

A user can hold several roles (prototype: the team's admins also teach). Roles are stored server-side and can only be changed by an admin.

### User journeys

**J1 — Student onboarding.** Register (name, email, password) → verify email → enter course code from the teacher → land on the course dashboard → set preferred language once (changeable anywhere).

**J2 — Teacher prepares a lecture.** Open course → Create lecture (title, date, language, optional slides) → system extracts slide text and proposes a glossary → teacher shares the lecture link in the course channel.

**J3 — Recording.** On the iPhone, open the recorder page, sign in once, pick today's lecture → confirm the consent notice → Start. The screen shows a large timer, audio level meter, connection state and a Pause button. At the end: Stop → the phone uploads any buffered audio → "Recording safe" confirmation.

**J4 — Student follows live.** Open the lecture link → transcript appears 1–3 s behind speech in the chosen language, with the original underneath → switch language at any time without losing scroll position → if Wi-Fi drops, the page reconnects and fills the gap.

**J5 — Post-lecture processing (automatic).** Recording stops → high-accuracy re-transcription → translations → notes, summary and flashcards generated as drafts → teacher gets an email "Lecture 3 is ready for review" (target: under 30 minutes after the lecture).

**J6 — Teacher review.** Open review screen → skim transcript with click-to-play audio, fix errors → edit notes where the verifier flagged unsupported statements → accept or reject flashcards → Publish. Students are notified.

**J7 — Student revision.** Course page → Lecture 3 → tabs: Notes, Summary, Transcript, Flashcards → click a timestamp in the notes to jump to that transcript passage → study flashcards with again/good/easy ratings → download a watermarked PDF.

**J8 — Admin.** Invite teacher → create course → assign teacher → watch the system status page during the first pilot lectures → review weekly analytics.

## 3. Functional requirements (Deliverable 2)

The first pilot needs 32 of the 48 features below (P0); the rest are P1 (pilot hardening) or P2 (after the pilot). P0 is what a teacher and 30 students need to run one real course end to end.

| ID | Area | Feature | Priority |
| --- | --- | --- | --- |
| A1 | Auth | Student registration, email verification, login, logout, password reset | P0 |
| A2 | Auth | Admin invites teacher by email; teacher sets password via single-use link (72 h expiry) | P0 |
| A3 | Auth | Admin creates admin; first admin via seed script only | P0 |
| A4 | Auth | Multi-role users; role changes admin-only and audited | P0 |
| A5 | Auth | Restrict student sign-up to allowed email domains (setting) | P1 |
| A6 | Auth | University SSO (SAML/CAS via Renater) | P2 |
| C1 | Courses | Admin creates, edits, archives courses | P0 |
| C2 | Courses | Admin assigns teachers to courses | P0 |
| C3 | Courses | Course join code (regenerable, can be disabled) and invite link | P0 |
| C4 | Courses | Teacher or admin removes a student | P0 |
| C5 | Courses | Bulk enrollment by CSV | P2 |
| L1 | Lectures | Create and edit lecture (title, date, time, language, description) | P0 |
| L2 | Lectures | Lecture link and code (only valid for enrolled students) | P0 |
| L3 | Lectures | Upcoming / live / past lecture lists per course | P0 |
| L4 | Lectures | Upload slides/PDF to a lecture | P1 |
| L5 | Lectures | Slide text extraction + glossary proposal | P1 |
| L6 | Lectures | OCR for scanned PDFs | P2 |
| R1 | Recording | Mobile recorder page: select lecture, consent confirmation, start, pause, resume, stop | P0 |
| R2 | Recording | Level meter, timer, connection state, screen wake lock, warnings on backgrounding | P0 |
| R3 | Recording | Local audio buffer and gap re-upload after network loss | P0 |
| R4 | Recording | Server-side archive of the full recording | P0 |
| R5 | Recording | Native iOS recorder (thin wrapper with background audio) | P1 |
| T1 | Live | Streaming ASR, partial vs final segments, live student view | P0 |
| T2 | Live | Reconnect and gap fill for students (resume from last event) | P0 |
| T3 | Live | Live translation EN, FR, AR, ZH; switch language anytime; original always visible | P0 |
| T4 | Live | Teacher sees live transcript and student count | P1 |
| T5 | Live | Slide vocabulary passed to ASR as context | P1 |
| PL1 | Post | High-accuracy batch re-transcription with word timestamps | P0 |
| PL2 | Post | Full-transcript translations | P0 |
| PL3 | Post | Teacher transcript correction with click-to-play audio | P0 |
| PL4 | Post | Corrected segments re-translated automatically | P0 |
| G1 | AI | Structured notes with transcript references | P0 |
| G2 | AI | Summary | P0 |
| G3 | AI | Flashcards with source reference | P0 |
| G4 | AI | Grounding verifier flags unsupported statements | P0 |
| G5 | AI | Notes, summary and flashcards translated into student languages on demand (cached) | P1 |
| G6 | AI | Regenerate one section with teacher instructions | P2 |
| V1 | Review | Draft / in review / published states; AI-draft vs teacher-approved badges | P0 |
| V2 | Review | Edit notes and summary (rich text), approve/reject flashcards, publish, unpublish | P0 |
| S1 | Study | Student lecture page: notes, summary, transcript (original + translation), flashcards | P0 |
| S2 | Study | Flashcard study mode with ratings and spaced repetition | P1 |
| S3 | Study | Download transcript and notes as watermarked PDF / Markdown | P1 |
| S4 | Study | Search across a course's transcripts and notes | P2 |
| N1 | Analytics | Server- and client-side event tracking, session tracking | P0 |
| N2 | Analytics | Admin analytics dashboard | P0 |
| N3 | Analytics | Student "my activity" page | P1 |
| X1 | Admin | Users, courses, lectures management; system status and failed jobs with retry | P0 |
| X2 | Admin | Data retention settings and deletion jobs | P1 |

Explicitly out of scope for the first version: speaker diarization, speech-to-speech audio translation, mobile native student app, LMS integration (Moodle), and AI chat with the lecture.

## 4. Non-functional requirements (Deliverable 3)

The targets below are pilot targets: measurable, and sized for one university with up to 300 concurrent live viewers.

| Category | Requirement | Target |
| --- | --- | --- |
| Latency | Speech to final original text on student screen | p50 ≤ 2 s, p95 ≤ 4 s |
| Latency | Speech to translated text on student screen | p50 ≤ 3.5 s, p95 ≤ 6 s |
| Latency | Lecture end to drafts ready for teacher | ≤ 30 min for a 2 h lecture |
| Reliability | Audio loss during a recording with network drops < 60 s | 0 s lost (local buffer re-upload) |
| Reliability | Student stream reconnect | Automatic, gap filled, no duplicate lines |
| Reliability | Failed AI jobs | Retried 3× with backoff, then visible to admins with a manual retry |
| Scalability | Concurrent viewers per lecture | 300 on one API instance; horizontal scale via Redis fan-out |
| Scalability | Concurrent live lectures | 10 in pilot; provider concurrency limits checked |
| Security | Passwords | Handled by the auth provider (bcrypt/argon2); never stored by our code |
| Security | Authorization | Every endpoint checks role and course membership server-side; deny by default |
| Security | Transport and storage | TLS everywhere; storage encrypted at rest; private buckets, signed URLs ≤ 5 min |
| Privacy | GDPR | EU hosting for database and files; DPA with every processor; record of processing; data export and deletion per user |
| Privacy | AI providers | No student personal data sent; no training on our data (contractual); EU processing preferred |
| Accessibility | WCAG 2.2 AA | Keyboard navigation, 4.5:1 contrast, font-size control up to 200%, RTL layout for Arabic, screen-reader live region throttled |
| Usability | Live view readable for 3 h | Dark mode, adjustable font size and line spacing, no layout jumps |
| Maintainability | Code | Typed end to end (TypeScript + Python type hints), OpenAPI-generated client, ≥ 70% backend test coverage on domain logic |
| Maintainability | AI providers | Each AI capability behind an adapter interface; switching provider = config + adapter, no schema change |
| Observability | Errors and traces | Error tracking on frontend and backend; structured logs with lecture\_id and job\_id; per-lecture AI cost recorded |
| Cost | AI variable cost | ≤ 2 EUR per lecture hour in the pilot |
| Browser support | Students and teachers | Last 2 versions of Chrome, Edge, Firefox, Safari |
| Browser support | Recorder | iOS Safari 17+ on iPhone; Android Chrome as a fallback |

## 5. Technology stack (Deliverable 4)

Keep the proposed stack, with three changes: Server-Sent Events instead of WebSockets for students, Redis as the only extra infrastructure piece, and every AI service behind an adapter so models can be swapped after the bake-off.

| Layer | Choice | Why | Alternatives considered |
| --- | --- | --- | --- |
| Frontend | Next.js (App Router) + React + TypeScript | One app for all roles, SSR for fast first load, strong ecosystem | Vite SPA (simpler, no SSR; fine too) |
| UI | Tailwind CSS + shadcn/ui + Radix | Accessible primitives, owned components, consistent design tokens | MUI (heavier, generic look) |
| Rich text | TipTap (ProseMirror) | Notes editing with custom nodes for transcript-reference chips | Lexical |
| Data fetching | TanStack Query + OpenAPI-generated TS client | Typed calls, caching, retries | tRPC (needs TS backend) |
| Backend | Python 3.12 + FastAPI + Pydantic v2 | AI and audio libraries are Python-first; async I/O for streams; OpenAPI for free | Node/NestJS (weaker audio/ML tooling) |
| ORM / migrations | SQLAlchemy 2 (async) + Alembic | Mature, explicit migrations | SQLModel, raw SQL |
| Database | PostgreSQL 16 (Supabase, Paris region) | Relational integrity, JSONB for AI outputs, partitioning for events, pgvector later | Neon, self-hosted Postgres |
| Auth | Supabase Auth (email+password, verification, reset, invite) | Saves weeks; secure defaults; admin invite API; JWT verifiable by FastAPI | Keycloak (best for future SAML/CAS, more ops), Clerk (US-hosted), custom (not recommended) |
| File storage | Supabase Storage (S3-compatible, private buckets) | Same vendor, signed URLs, EU | Scaleway Object Storage |
| Student live channel | Server-Sent Events | One-way server→browser is all students need; Last-Event-ID resume gives gap fill; read with a fetch-based client so the bearer token goes in a header; works through proxies | WebSockets (two-way, more state), Supabase Realtime |
| Recorder channel | WebSocket (binary audio frames) | Needs two-way: audio up, acks and warnings down | WebRTC (overkill for one-way audio) |
| Fan-out + job queue | Redis (Valkey) + arq | One component covers the replayable per-lecture event log (Redis Streams), fan-out across API instances and background jobs | Celery (heavier), Postgres-only queue (LISTEN/NOTIFY breaks with poolers) |
| PDF / OCR | PyMuPDF for text; OCR via a hosted OCR model when a page has no text layer | Fast, local, handles slides | Tesseract (weaker on slides) |
| Email | Transactional email provider with EU sending (e.g. Brevo, Resend) | Verification, invites, review-ready notices | Supabase built-in SMTP (rate limited, dev only) |
| Observability | Sentry (EU data region) + structured JSON logs + uptime checks | Small-team friendly | Grafana Cloud, Better Stack |
| Testing | pytest, Vitest, Playwright (incl. WebKit), k6 | Covers unit to load | Cypress |
| Mobile recorder | Responsive web page first; Capacitor-wrapped iOS app if needed | Same code; native wrapper adds background audio mode | Full Swift app (more work, best control) |

### Authentication decision

Use Supabase Auth rather than building auth. Our backend never trusts roles from the token's user-editable metadata. Roles live in the `user_roles` table, are read by FastAPI on each request (cached 60 s), and can only be written by admin endpoints. Teacher invites use the provider's invite flow, so the teacher sets the password on a single-use link. If a university later requires SSO through Renater/eduGAIN, put Keycloak in front as the identity broker; the `users` table and role model do not change.

### One deployable backend, three processes

The backend is a modular monolith: one Python codebase with modules `auth`, `courses`, `lectures`, `live`, `transcripts`, `materials`, `analytics`, `admin`. It runs as three process types from the same image: `api` (REST + SSE), `ingest` (recorder WebSocket and ASR streams) and `worker` (arq jobs). No microservices. Splitting `ingest` out keeps a stuck ASR stream from slowing down the REST API.

## 6. System architecture (Deliverable 5)

Audio enters once through the ingest process, becomes final segments in Postgres, and is fanned out through Redis to every student; everything expensive happens in workers.

```mermaid
flowchart LR
  subgraph Clients
    REC["iPhone recorder<br/>(Safari page or Capacitor app)"]
    STU["Student browser"]
    TEA["Teacher / Admin browser"]
  end

  subgraph Front["Frontend hosting - EU"]
    WEB["Next.js app"]
  end

  subgraph Back["Backend - one FastAPI codebase, EU"]
    API["api process<br/>REST /api/v1 + SSE live stream"]
    ING["ingest process<br/>recorder WebSocket + ASR session"]
    WRK["worker process<br/>arq jobs"]
  end

  subgraph Data["Data - EU"]
    PG[("PostgreSQL<br/>app data + analytics events")]
    OBJ[("Object storage<br/>audio, slides, exports")]
    RD[("Redis<br/>pub/sub + job queue")]
    AUTH["Supabase Auth"]
  end

  subgraph AI["AI providers behind adapters"]
    SASR["Streaming ASR"]
    BASR["Batch ASR"]
    LLM["LLM: translation, notes,<br/>summary, flashcards, verifier"]
    OCR["OCR for scanned PDFs"]
  end

  OBS["Sentry + logs + uptime"]

  REC -- "PCM frames + seq" --> ING
  ING -- "audio stream" --> SASR
  SASR -- "partial / final text" --> ING
  ING -- "audio chunks" --> OBJ
  ING -- "final segments" --> PG
  ING -- "segment events + translate jobs" --> RD
  RD -- "jobs" --> WRK
  WRK -- "translate, generate, verify" --> LLM
  WRK -- "full audio" --> BASR
  WRK -- "slides" --> OCR
  WRK -- "results" --> PG
  WRK -- "translation events" --> RD
  RD -- "fan-out per lecture" --> API
  API -- "SSE events" --> STU
  STU --> WEB
  TEA --> WEB
  WEB -- "REST + JWT" --> API
  API --> PG
  API -- "signed URLs" --> OBJ
  API -- "verify JWT (JWKS)" --> AUTH
  WEB -- "sign-up, login" --> AUTH
  API -. "errors, traces" .-> OBS
  WRK -. "errors, cost" .-> OBS
```

| Component | Responsibility | Scales by |
| --- | --- | --- |
| Next.js app | All screens for all roles; talks only to the API and the auth provider | CDN / edge, stateless |
| api | REST, authorization, SSE streams, signed URLs, analytics intake | More instances; Redis fans out events to all of them |
| ingest | One ASR session per live recording; seq/ack protocol; archives audio | One instance handles \~20 live lectures; add instances, sticky by session id |
| worker | Translation, batch ASR, notes/summary/flashcards, verifier, PDF extraction, retention deletion, analytics rollups | More workers; queues split into `live` (high priority) and `batch` |
| PostgreSQL | System of record | Vertical first; read replica for analytics later |
| Redis | Live fan-out channels and job queue; no durable data | Managed single node is enough for the pilot |
| Object storage | Original audio, documents, exports | Unlimited |

Analytics is not a separate system in v1: events land in a partitioned Postgres table and nightly jobs build rollup tables that the admin dashboard reads (Section 11).

## 7. AI architecture (Deliverable 6)

Use hosted APIs for the pilot, two different ASR passes (fast live, accurate batch), an LLM for translation instead of a translation model, and a separate verifier pass so every generated statement points to a transcript segment. Self-hosting is a sovereignty option for later, not a cost saving at pilot scale.

### 7.1 Speech recognition: candidates

| Model / service | Type | Languages relevant to us | Streaming | License / price | Verdict |
| --- | --- | --- | --- | --- | --- |
| [NVIDIA Nemotron 3.5 ASR Streaming 0.6B](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b) | Open weights, self-host | EN, FR, AR transcription-ready; ZH broad-coverage only | Native, 80 ms–1.12 s chunks | OpenMDW-1.1, commercial use allowed | Best self-host live option later. FLEURS WER EN 7.91%, FR 9.03%. No documented vocabulary biasing. |
| [Nemotron Speech Streaming EN 0.6B](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b) | Open weights | English only | Native | NVIDIA Open Model License | Too narrow: French lectures are out. |
| [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) | Open weights | 25 European languages incl. EN, FR; no AR/ZH | No (batch) | CC-BY-4.0 | Strong self-hosted batch pass for EN/FR lectures; up to 3 h audio with local attention. |
| Whisper large-v3 / turbo | Open weights | \~100 languages | Only via chunking wrappers | MIT | Batch baseline for the bake-off. Wrapper streaming adds delay and can hallucinate on silence. |
| [Voxtral Realtime](https://huggingface.co/mistralai/Voxtral-Mini-4B-Realtime-2602) (Mistral) | Open weights + API | Multilingual (40+ on API) | Native, 240 ms–2.4 s delay | Weights Apache 2.0; API [Realtime 3](https://docs.mistral.ai/models/voxtral-mini-transcribe-realtime-3-0.md) $0.008/min | Default live candidate: EU vendor, same model family self-hostable later. |
| [Voxtral Mini Transcribe V2](https://mistral.ai/news/voxtral-transcribe-2) | API, batch | Multilingual, diarization | No | $0.003/min | Default batch candidate. |
| [Deepgram Nova-3 Multilingual](https://deepgram.com/pricing) | API | Code-switching across 10 languages incl. EN, FR | Yes | about $0.0092/min streaming list price | Bake-off candidate; keyterm prompting for slide vocabulary. |
| [Soniox](https://soniox.com/pricing) | API | 60+ languages | Yes, plus built-in translation | $0.12/h real-time | Cheapest; bake-off candidate; confirm EU data handling. |
| [Gladia](https://www.gladia.io/pricing.md) (Paris) | API | 100+ languages, code-switching | Yes | 0.68 EUR/h real-time; 0.16 EUR/h async | EU residency by default; safe fallback if the DPO insists on EU. |
| [SeamlessM4T v2](https://huggingface.co/facebook/seamless-m4t-v2-large) | Open weights | \~100 | SeamlessStreaming variant | CC-BY-NC-4.0 | Excluded: non-commercial license blocks a real product. |

**Recommendation.** Do not pick from benchmarks. In Phase 0, record 3 real lectures with consent and run them through Voxtral Realtime, Soniox, Gladia and Deepgram (live mode) and Voxtral V2, Parakeet v3 and Whisper large-v3 (batch mode). Score WER, glossary-term recall and latency (Section 14). Default if results are close: Voxtral Realtime for live, Voxtral Mini Transcribe V2 for batch, because both are EU-vendor services with an open-weight path. Confirm the realtime model is served from Mistral's EU endpoint before signing.

**Speed versus accuracy.** Set the live model to about 1 s of internal delay, not the minimum. Students read rather than talk back, so 2–3 s total lag is acceptable, and Voxtral's own results show error rate falls as delay rises from 240 ms toward 2.4 s. Show partial text immediately in a muted style so the view still feels live.

**Two models, live and batch: yes.** The batch pass sees the whole recording, can use slide vocabulary as context, returns word timestamps, and costs about $0.18 per hour of audio on Voxtral V2. It also repairs anything lost during network gaps.

### 7.2 Translation

| Option | Quality and fit | Cost for a 90-min lecture into 3 languages (\~240k characters) | Verdict |
| --- | --- | --- | --- |
| LLM translation (Claude Haiku 5.5) | Uses previous sentences and the lecture glossary as context; keeps technical terms; good AR and ZH | about $0.30 (est. at $0.10 / $0.50 per million input / output tokens, with context) | Recommended |
| [DeepL API Pro](https://www.g2.com/products/deepl-api/pricing) | Very good; glossary support; sentence-level | about $6 ($25 per million characters) | Fallback and quality reference in the bake-off |
| Soniox built-in translation | Translation streamed with ASR in one connection | Included in ASR price per their FAQ | Attractive if Soniox wins ASR; one target language per stream to confirm |
| SeamlessM4T, NLLB-200 | Good research models | GPU hosting | Excluded: non-commercial licenses |
| MADLAD-400 (self-host) | Weaker on technical text | GPU hosting | Not worth it at this scale |

Translate only **final** segments, grouped into whole sentences (flush on sentence-ending punctuation or after 8 s). Each sentence is translated once per language that at least one connected student has selected, stored in `translation_units`, and broadcast to all students on that language. 300 students on 4 languages cost the same as 4 students.

### 7.3 LLM for study materials

| Option | Strengths | Concerns | Verdict |
| --- | --- | --- | --- |
| Claude Sonnet 5.5 ($2 / $10 per million tokens) | Long-context faithfulness, structured outputs, multilingual | US vendor: confirm EU-region processing via a cloud provider if required | Recommended for notes, summary, flashcards |
| Claude Haiku 5.5 ($0.10 / $0.50 under 100k-token prompts) | Very cheap, fast | Less depth for long notes | Recommended for translation and the verifier |
| Mistral Large / Medium (EU endpoint) | EU processing by default, DPA under French law | Evaluate quality on AR/ZH notes | Plan B if EU-only processing is mandatory |
| Qwen 3.x 27B (Apache 2.0, self-host) | Open, strong multilingual | Needs a 48–80 GB GPU and ops work | Sovereign option for a later on-prem university deployment |
| Llama family | Open weights | Custom license; weaker AR/ZH | Not recommended |

Prices from [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing) and launch coverage of Haiku 5.5 and Sonnet 5.5. Every LLM call is wrapped in an internal `LLMClient` interface with JSON-schema outputs, so changing provider is configuration plus one adapter.

### 7.4 Speaker diarization

Skip it for v1. A lavalier mic on the teacher makes the teacher the only clear voice. Later, batch providers that include diarization (Gladia, Voxtral V2) can tag "audience question" segments at no extra architecture cost: the `speaker` column already exists.

### 7.5 Live pipeline

```mermaid
sequenceDiagram
  participant R as iPhone recorder
  participant I as ingest
  participant A as Streaming ASR
  participant DB as Postgres
  participant Q as Redis
  participant W as worker
  participant S as api (SSE)
  participant B as Student browser
  R->>I: hello (session, last_acked_seq, codec)
  loop every 100 ms
    R->>I: audio frame (seq n, PCM 16 kHz)
    I->>A: audio
    I-->>R: ack (highest contiguous seq), every 1 s
  end
  A-->>I: partial (utterance u, rev k)
  I->>Q: publish segment.partial
  Q->>S: fan-out
  S-->>B: event segment.partial (replaces previous partial)
  A-->>I: final (utterance u)
  I->>DB: insert segment (transcript, seq)
  I->>Q: publish segment.final + enqueue translate(sentence, langs)
  S-->>B: event segment.final (id = seq)
  Q->>W: translate job
  W->>W: LLM translate with context + glossary
  W->>DB: insert translation_units
  W->>Q: publish translation (seq, lang)
  S-->>B: event translation (only to students on that lang)
```

**Rules that prevent duplicates and inconsistency**

1. Partials are never stored. The browser keeps one partial line per stream and replaces it on every partial event.
2. A final segment gets a monotonically increasing `seq` per recording. It is written with `INSERT … ON CONFLICT (transcript_id, seq) DO NOTHING`, and the browser keys lines by `seq`. A repeated event changes nothing.
3. Each live lecture has one event log in Redis Streams (`live:{lecture_id}`, capped at about 20,000 entries). Every final, translation and status event is appended once, and its stream id is the SSE event id. On reconnect the browser sends `Last-Event-ID` and the server replays from that cursor, so a translation of an earlier sentence that arrived during the outage is not lost. If the cursor has been trimmed, the server sends a fresh snapshot from Postgres instead.
4. Translations are stored per translation unit: one sentence (a run of segments `seq_from..seq_to`) in one language. The browser attaches each unit to its lines by seq range.
5. Live translations are immutable. Teacher corrections create a new transcript version, and only translation units that overlap a changed segment are re-translated.

**Failure handling**

| Failure | Behaviour |
| --- | --- |
| Phone loses network | Recorder keeps capturing into IndexedDB (up to 30 min). On reconnect it resends from last ack + 1. Students see "Connection to the lecture hall lost — catching up". Gap audio is archived; the batch pass fills the text. |
| Safari backgrounded or screen locked | Track `visibilitychange` and the audio track's `ended`/`mute` events; vibrate and show a full-screen warning on return; record the gap in `recording_sessions`. See Section 13 for the native wrapper. |
| ASR provider stream errors | ingest reconnects within 2 s and replays the buffered audio; after 30 s of failure, switch to the fallback provider (config). Recording and archiving never depend on ASR. |
| Translation job fails | Retry 3× within 10 s; if still failing, students on that language see the original line with "translation unavailable"; the batch pass translates later. |
| ASR emits text during silence or noise | Drop finals under a confidence threshold with no detected speech; the teacher's Pause button stops sending audio entirely. |

### 7.6 Post-lecture pipeline

```mermaid
flowchart TD
  STOP["Recording stopped"] --> ASM["Assemble master audio<br/>check seq gaps"]
  ASM --> BASR["Batch ASR with glossary context<br/>word timestamps"]
  BASR --> FT["Transcript v'final'<br/>live version kept for audit"]
  FT --> TR["Batch translations<br/>all enabled languages"]
  FT --> OUT["Outline pass<br/>sections with segment ranges"]
  SL["Slide text + glossary"] --> OUT
  OUT --> NOTES["Section notes in parallel<br/>JSON schema, cited segments"]
  NOTES --> SUM["Summary from notes"]
  NOTES --> FC["Flashcards from notes + transcript"]
  NOTES --> VER["Verifier: is each block supported<br/>by its cited segments?"]
  FC --> VER
  SUM --> VER
  VER --> READY["Drafts ready - notify teacher"]
  READY --> REV["Teacher review and edits"]
  REV --> PUB["Publish to students"]
  REV -- "transcript corrected" --> RETR["Re-translate changed segments"]
```

**Grounding design.** The transcript is passed to the model as numbered segments (`[S0142 12:31] ...`). The notes schema forces each block to carry `source_segments`, a `kind` (definition, explanation, example, formula, key point, relationship), a `confidence` and a flag `slides_only` for content that appears on a slide but was never said. Prompts forbid adding outside knowledge; where the lecture is unclear, the model must write the block and mark it `uncertain`. The verifier (Haiku) checks each block against its cited segments and labels it supported, partial or unsupported. Unsupported blocks are highlighted for the teacher, not silently deleted. Flashcards use the same citation and verification. Formulas are stored as LaTeX and rendered with KaTeX.

**Why outline-then-sections.** A 2-hour lecture is about 25k tokens, which fits in one call, but one-shot notes tend to compress. Generating each section separately keeps detail and runs in parallel; the summary is written from the finished notes so it cannot contradict them.

**Course materials (slides).** PyMuPDF extracts text per page; pages without a text layer go to OCR. The worker builds a glossary (technical terms, names, formulas) that the teacher can edit. Uses: ASR context biasing (live and batch, where the provider supports it), translation glossary, LLM context for spelling and structure, and the `slides_only` flag. The prompt tells the model the professor's oral explanation is the primary source; slides only fix spelling and structure. Store text per page in `document_pages`; add pgvector embeddings only when retrieval over a whole course is needed (P2).

## 8. Database design (Deliverable 7)

Transcripts are stored as versioned headers with immutable segment rows, so the live, machine-final and teacher-corrected versions coexist and translations attach to one exact segment. Everything else is a conventional normalized schema with UUID keys, `created_at`/`updated_at` on every table and soft deletes where history matters.

```mermaid
erDiagram
  INSTITUTIONS ||--o{ COURSES : owns
  USERS ||--o{ USER_ROLES : has
  USERS ||--o{ COURSE_TEACHERS : teaches
  USERS ||--o{ COURSE_ENROLLMENTS : enrolls
  COURSES ||--o{ COURSE_TEACHERS : has
  COURSES ||--o{ COURSE_ENROLLMENTS : has
  COURSES ||--o{ LECTURES : contains
  LECTURES ||--o{ LECTURE_DOCUMENTS : has
  LECTURE_DOCUMENTS ||--o{ DOCUMENT_PAGES : split_into
  LECTURES ||--o{ GLOSSARY_TERMS : has
  LECTURES ||--o{ RECORDING_SESSIONS : recorded_in
  RECORDING_SESSIONS ||--o{ AUDIO_CHUNKS : stores
  LECTURES ||--o| RECORDINGS : has_master
  LECTURES ||--o{ TRANSCRIPTS : has_versions
  TRANSCRIPTS ||--o{ TRANSCRIPT_SEGMENTS : contains
  TRANSCRIPTS ||--o{ TRANSLATION_UNITS : translated_as
  LECTURES ||--o{ MATERIALS : has
  MATERIALS ||--o{ MATERIAL_VERSIONS : versioned_as
  MATERIALS ||--o{ FLASHCARDS : deck_of
  MATERIALS ||--o{ REVIEW_DECISIONS : reviewed_by
  GENERATION_RUNS ||--o{ MATERIAL_VERSIONS : produced
  USERS ||--o{ FLASHCARD_REVIEWS : studies
  FLASHCARDS ||--o{ FLASHCARD_REVIEWS : reviewed_in
  USERS ||--o{ LECTURE_ATTENDANCE : attends
  LECTURES ||--o{ LECTURE_ATTENDANCE : attended_by
  USERS ||--o{ USER_SESSIONS : opens
  USERS ||--o{ ANALYTICS_EVENTS : emits
  USERS ||--o{ AUDIT_LOG : acts
  LECTURES ||--o{ PROCESSING_JOBS : triggers

  USERS {
    uuid id PK "= auth provider user id"
    text email UK
    text full_name
    text preferred_language FK
    text status "active|disabled"
  }
  USER_ROLES {
    uuid user_id PK, FK
    text role PK "student|teacher|admin"
    uuid granted_by FK
  }
  COURSES {
    uuid id PK
    uuid institution_id FK
    text title
    text join_code UK
    text status "active|archived"
    jsonb settings "retention, auto-publish"
  }
  LECTURES {
    uuid id PK
    uuid course_id FK
    text title
    timestamptz scheduled_start
    text source_language FK
    text status
    text invite_token UK
  }
  RECORDING_SESSIONS {
    uuid id PK
    uuid lecture_id FK
    uuid started_by FK
    text asr_provider
    int last_seq
    jsonb gaps
  }
  TRANSCRIPTS {
    uuid id PK
    uuid lecture_id FK
    text kind "live|final|corrected"
    int version
    uuid based_on_id FK
    bool is_current
  }
  TRANSCRIPT_SEGMENTS {
    bigint id PK
    uuid transcript_id FK
    int seq
    int start_ms
    int end_ms
    text text
    real confidence
    jsonb words
  }
  TRANSLATION_UNITS {
    bigint id PK
    uuid transcript_id FK
    int seq_from
    int seq_to
    text language FK
    text text
    text model
  }
  MATERIALS {
    uuid id PK
    uuid lecture_id FK
    text kind "notes|summary|flashcards"
    text language
    text status
    uuid published_version_id FK
  }
  MATERIAL_VERSIONS {
    uuid id PK
    uuid material_id FK
    int version
    jsonb content
    text author_type "ai|teacher"
    uuid generation_run_id FK
  }
  FLASHCARDS {
    uuid id PK
    uuid deck_id FK
    text question
    text answer
    bigint_array source_segment_ids
    text status
  }
  ANALYTICS_EVENTS {
    bigint id PK
    timestamptz occurred_at
    text event_name
    uuid user_id FK
    uuid course_id
    uuid lecture_id
    jsonb properties
  }
```

### Main tables

| Table | Purpose | Key fields | Keys and relations | Indexes |
| --- | --- | --- | --- | --- |
| `users` | Profile mirror of the auth user | email, full\_name, preferred\_language, status, last\_login\_at | PK id = auth user id | unique(email) |
| `user_roles` | Roles; many per user | role, granted\_by, granted\_at | PK (user\_id, role) | (role) |
| `invitations` | Teacher/admin invites | email, role, token\_hash, expires\_at, accepted\_at | FK invited\_by → users | unique(token\_hash) |
| `institutions` | Tenant boundary for multi-university later | name, domain\_allowlist | PK id | — |
| `courses` | A course | title, code, join\_code, status, settings | FK institution\_id | unique(join\_code), (institution\_id, status) |
| `course_teachers` | Teacher assignment | role owner/assistant | PK (course\_id, user\_id) | (user\_id) |
| `course_enrollments` | Student membership | status, joined\_via, enrolled\_at | PK (course\_id, user\_id) | (user\_id, status) |
| `languages` | Supported languages, extensible | code, name, rtl, enabled\_for\_live | PK code | — |
| `lectures` | A lecture | title, scheduled\_start/end, source\_language, status, invite\_token, consent\_confirmed\_at/by | FK course\_id | (course\_id, scheduled\_start), unique(invite\_token) |
| `lecture_documents` | Uploaded slides/PDF | storage\_path, mime, sha256, extraction\_status | FK lecture\_id, uploaded\_by | (lecture\_id) |
| `document_pages` | Extracted text per page | page\_no, text, ocr\_used | FK document\_id | (document\_id, page\_no) |
| `glossary_terms` | Terms for ASR and translation | term, translations jsonb, source, approved | FK lecture\_id | (lecture\_id) |
| `recording_sessions` | One continuous recording attempt (a lecture can have several after a crash) | started\_at, ended\_at, status, asr\_provider, device\_info, last\_seq, gaps | FK lecture\_id, started\_by | (lecture\_id) |
| `audio_chunks` | Archived 30 s audio pieces | seq\_from, seq\_to, start\_ms, storage\_path, checksum | FK session\_id | unique(session\_id, seq\_from) |
| `recordings` | Assembled master audio | storage\_path, duration\_ms, codec, retention\_until, deleted\_at | FK lecture\_id | (retention\_until) |
| `transcripts` | Version header | kind live/final/corrected, version, based\_on\_id, model, is\_current | FK lecture\_id | unique(lecture\_id, kind, version); partial unique (lecture\_id) where is\_current |
| `transcript_segments` | Immutable text rows | seq, start\_ms, end\_ms, text, confidence, speaker, words | FK transcript\_id | unique(transcript\_id, seq), (transcript\_id, start\_ms) |
| `translation_units` | One translated sentence (a run of segments) per language | seq\_from, seq\_to, language, text, model, prompt\_version | FK transcript\_id, language | unique(transcript\_id, seq\_from, language) |
| `generation_runs` | One LLM job, for cost and reproducibility | kind, model, prompt\_version, input/output tokens, cost\_usd, status, error | FK lecture\_id, transcript\_id | (lecture\_id, kind) |
| `materials` | Notes, summary or flashcard deck per lecture and language | kind, language, status, current\_version\_id, published\_version\_id | FK lecture\_id | unique(lecture\_id, kind, language) |
| `material_versions` | Every saved version, AI or teacher | version, content jsonb, content\_md, author\_type, author\_id, change\_note | FK material\_id, generation\_run\_id | unique(material\_id, version) |
| `flashcards` | Cards with stable ids so study history survives edits | question, answer, card\_type, source\_segment\_ids, status, ai\_generated, position | FK deck\_id → materials | (deck\_id, status) |
| `review_decisions` | Approve/reject/publish history | decision, comment, version\_id | FK material\_id, reviewer\_id | (material\_id) |
| `flashcard_reviews` | Student study events with spaced-repetition state | rating, reviewed\_at, next\_due\_at, stability, difficulty | FK user\_id, flashcard\_id | (user\_id, next\_due\_at) |
| `lecture_attendance` | Live attendance summary | first\_joined\_at, last\_seen\_at, live\_seconds, last\_language | PK (lecture\_id, user\_id) | (user\_id) |
| `user_sessions` | App sessions for duration metrics | started\_at, last\_seen\_at, ended\_at, end\_reason, ua\_family | FK user\_id | (user\_id, started\_at) |
| `analytics_events` | Event stream, monthly partitions | occurred\_at, event\_name, category, user\_id, session\_id, course\_id, lecture\_id, properties | FK user\_id (nullable for anonymous) | BRIN(occurred\_at), (event\_name, occurred\_at), (course\_id, occurred\_at) |
| `daily_metrics_*` | Nightly rollups for dashboards | day, dimension ids, counts | — | PK (day, dims) |
| `audit_log` | Append-only record of privileged actions | action, target\_type, target\_id, before, after, ip\_hash | FK actor\_id | (target\_type, target\_id), (actor\_id, created\_at) |
| `processing_jobs` | Visible mirror of queue jobs and system processing log | type, status, attempts, last\_error, payload, timings | FK lecture\_id | (status, created\_at) |
| `system_settings` | Admin-configurable settings | key, value jsonb, updated\_by | PK key | — |

### Transcript storage rules

- **Original, final and corrected are separate versions.** The live transcript is never overwritten. The batch pass creates `kind = final`. The teacher's first edit copies the final version into `kind = corrected` (about 1,000 rows for 2 hours, cheap) and edits apply there. `is_current` points students to the right one.
- **Segments are immutable within a version.** An edit updates the corrected version's row and writes the old text to `audit_log`; translation units that overlap it are regenerated.
- **Timestamps everywhere.** `start_ms`/`end_ms` relative to recording start, plus word timestamps in `words` from the batch pass. Notes and flashcards reference `transcript_segments.id`, so links survive re-ordering.
- **Growth.** A 2-hour lecture produces about 1,000 segments and 3,000 translation rows. 10,000 lectures is about 40 million rows: fine for Postgres with these indexes. Partition `analytics_events` by month from day one; partition segment tables later only if needed.

### Authorization in the data layer

The browser never talks to Postgres directly. FastAPI enforces access with one policy module (`can(user, action, resource)`) backed by `user_roles`, `course_teachers` and `course_enrollments`. Row Level Security is enabled with deny-all for the public client roles as defense in depth, so a leaked anon key exposes nothing.

## 9. API design (Deliverable 8)

All endpoints live under `/api/v1`, require a valid access token unless marked public, and pass through one authorization policy. Course-scoped endpoints return 404 (not 403) to users outside the course, so course and lecture ids cannot be probed.

Access codes used below: **P** public, **U** any signed-in verified user, **S** enrolled student, **T** teacher assigned to the course, **A** admin.

### REST endpoints

| Method | Path | Purpose | Access |
| --- | --- | --- | --- |
| GET | `/me` | Profile, roles, preferred language | U |
| PATCH | `/me` | Update name, preferred language | U |
| GET | `/me/activity` | Own study activity | U |
| POST | `/me/export`, `DELETE /me` | GDPR export and deletion request | U |
| POST | `/invitations/accept` | Mark invite accepted after password set | P (valid token) |
| GET | `/courses` | Courses I teach or am enrolled in (all for admin) | U |
| POST | `/courses` | Create course | A |
| GET / PATCH | `/courses/{id}` | Read / update course | S, T / T, A |
| POST | `/courses/join` | Join by `join_code` | U (student role) |
| POST | `/courses/{id}/join-code/rotate` | New join code | T, A |
| GET | `/courses/{id}/students` | Roster | T, A |
| DELETE | `/courses/{id}/students/{userId}` | Remove student | T, A |
| PUT / DELETE | `/courses/{id}/teachers/{userId}` | Assign / unassign teacher | A |
| GET | `/courses/{id}/lectures` | Lectures (students see published materials only) | S, T, A |
| POST | `/courses/{id}/lectures` | Create lecture | T, A |
| GET / PATCH / DELETE | `/lectures/{id}` | Read / edit / archive | S, T, A / T, A / T, A |
| GET | `/lectures/by-token/{token}` | Resolve invite link; redirects to join flow if not enrolled | U |
| POST | `/lectures/{id}/documents` | Request signed upload URL for slides | T, A |
| GET | `/lectures/{id}/glossary`, `PUT ...` | Read / edit glossary | T, A |
| POST | `/lectures/{id}/recording-sessions` | Create session, returns recorder ticket; requires consent flag | T, A |
| POST | `/recording-sessions/{id}/pause`, `/resume`, `/stop` | Control recording | T, A |
| POST | `/lectures/{id}/live/state` | Live status, viewer count and enabled languages (for page load) | S, T, A |
| GET | `/lectures/{id}/transcript?version=current&lang=fr&from_seq=` | Paged transcript with optional translation | S (after publish), T, A |
| PATCH | `/transcripts/{id}/segments/{seq}` | Correct a segment (creates corrected version on first edit) | T, A |
| GET | `/lectures/{id}/audio?start_ms=` | Signed URL for playback during review | T, A |
| GET | `/lectures/{id}/materials` | List materials and status | S (published only), T, A |
| GET | `/materials/{id}?version=published` | Material content | S (published), T, A |
| PUT | `/materials/{id}/draft` | Save teacher edit as new version | T, A |
| POST | `/materials/{id}/approve`, `/reject`, `/publish`, `/unpublish` | Review workflow | T, A |
| POST | `/lectures/{id}/materials/regenerate` | Re-run generation (optionally one kind) | T, A |
| PATCH | `/flashcards/{id}` | Edit / approve / reject a card | T, A |
| GET | `/decks/{id}/study?due=true` | Cards due for me | S |
| POST | `/flashcards/{id}/reviews` | Submit rating (again/hard/good/easy) | S |
| POST | `/lectures/{id}/exports` | Generate watermarked PDF/Markdown, returns signed URL | S (published), T, A |
| POST | `/events` | Batched client analytics events (max 50 per call, schema-validated) | U |
| GET / POST | `/admin/users`, `/admin/invitations` | List users; invite teacher or admin | A |
| PUT / DELETE | `/admin/users/{id}/roles/{role}` | Grant / revoke role (audited; cannot revoke own last admin role) | A |
| PATCH | `/admin/users/{id}` | Disable / enable account | A |
| GET | `/admin/analytics/{report}` | Dashboard data from rollups | A |
| GET | `/admin/jobs`, `POST /admin/jobs/{id}/retry` | Processing status and retry | A |
| GET | `/admin/status` | Provider health, queue depth, live sessions, AI spend | A |
| GET / PUT | `/admin/settings` | System settings | A |
| GET | `/admin/audit-log` | Audit trail | A |

### Real-time channels

**Student and teacher live stream (SSE):** `GET /api/v1/lectures/{id}/live?lang=fr`. The browser reads it with a fetch-based SSE client (`@microsoft/fetch-event-source`) rather than the native `EventSource`, so the normal bearer token goes in the `Authorization` header and survives automatic reconnects; a single-use ticket in the URL would break the second connection. Event ids are Redis Stream cursors. Changing language reopens the stream with the same `Last-Event-ID`, which takes under a second.

| Event | Payload | Notes |
| --- | --- | --- |
| `snapshot` | lecture status, last 200 final segments (+ translations), viewer count | Sent on connect |
| `segment.partial` | `{pid, text, start_ms}` | Replaces previous partial; never stored |
| `segment.final` | `{seq, text, start_ms, end_ms}` | Lines keyed by seq; event id = stream cursor |
| `translation` | `{seq_from, seq_to, lang, text}` | Only to streams on that language |
| `status` | `live` / `paused` / `reconnecting_source` / `ended` | Drives the status bar |
| `gap` | `{from_ms, to_ms}` | Audio lost; filled after the lecture |
| `heartbeat` | `{t}` every 15 s | Keeps proxies open; clients report watch time separately |

**Recorder (WebSocket):** `wss://…/ws/v1/record/{sessionId}?ticket=…`

| Direction | Message | Purpose |
| --- | --- | --- |
| client → server | `hello {codec: pcm16, rate: 16000, resume_from_seq}` | Start or resume |
| client → server | binary frame: 4-byte seq + 100 ms PCM | Audio |
| client → server | `pause`, `resume`, `stop` | Control |
| server → client | `ack {seq}` every 1 s | Lets the phone free its buffer |
| server → client | `asr_status`, `warning {code}` | e.g. low audio level, provider reconnecting |
| server → client | `stopped {duration_ms, gaps}` | Safe-to-close confirmation |

### Security notes for the API

- Access tokens are verified with the auth provider's public keys; roles come from the database, never from the token.
- Rate limits: auth-adjacent endpoints 10/min per IP, `/events` 60/min per user, exports 20/day per user.
- Every write by a teacher or admin on users, roles, courses, publication and transcripts writes an `audit_log` row in the same transaction.
- File uploads go straight to storage through signed upload URLs; the worker checks MIME type and size and rejects anything that is not PDF or PPTX.

## 10. UI/UX specification (Deliverable 9)

One app shell with a role-aware sidebar; the live lecture view is a calm, single-column reading surface built for three hours of use, and the default live layout is interlinear: translation in large text with the original in smaller muted text directly underneath.

### Design system

- **Type:** Inter (UI) and a reading face with full Arabic and CJK coverage (Noto Sans / Noto Sans Arabic / Noto Sans SC). Live text 18–22 px, user-adjustable up to 32 px; line height 1.6; reading width capped at about 70 characters.
- **Color:** neutral grey scale plus one accent; semantic colors only for status (live = red dot, AI draft = amber badge, teacher-approved = green badge). Light and dark themes from day one; all pairs checked at 4.5:1.
- **Components:** shadcn/ui primitives, owned in the repo. One `StatusBadge`, one `EmptyState`, one `ErrorState`, skeleton loaders for every list.
- **Direction:** `dir="rtl"` per line for Arabic text, so a French interface can still show Arabic lines correctly.
- **Interface languages:** EN and FR at launch (next-intl); content languages are separate from interface language.

### Navigation

| Role | Sidebar |
| --- | --- |
| Student | Home · My courses · Flashcards (due today) · My activity · Settings |
| Teacher | Home · My courses · Review queue · Recorder · Settings |
| Admin | Everything above + Users · Courses · Analytics · System status · Settings |

### Main screens

| Screen | Key content and behaviour |
| --- | --- |
| Student home | "Live now" banner when a course lecture is live; upcoming lectures; recently published materials; flashcards due; continue-where-you-left-off |
| Course page | Lecture list grouped by week with status chips (upcoming, live, processing, published); join code hidden from students |
| Live lecture | See below |
| Lecture study page | Tabs: Notes · Summary · Transcript · Flashcards. Notes show timestamp chips that open the transcript at that point. Badge at top: "Reviewed by Prof. X on …" or "AI draft — not yet reviewed". Language switcher for transcript and (P1) notes. |
| Flashcard study | One card, flip on space, rate with 1–4 keys; progress bar; source link "from 23:14 in the lecture" |
| Teacher course page | Lectures with pipeline status; Create lecture; roster; join code with copy and rotate |
| Lecture editor | Details form, slide upload with extraction status, editable glossary |
| Recorder (mobile) | Lecture picker → consent checklist → big Start button. Live: timer, level meter, connection dot, Pause, Stop (hold to confirm). Warnings full-screen: "Keep this screen open", "Microphone muted", "Offline — buffering 2:13". |
| Review workspace | Left: transcript with click-to-play audio, inline correction, low-confidence words underlined. Right: tabs for Notes (TipTap editor; unsupported blocks highlighted with the verifier's reason), Summary, Flashcards (accept/edit/reject table). Top bar: status, "Publish" with a checklist (transcript reviewed, flagged items resolved). |
| Admin users | Table with filters, invite teacher/admin dialog, role chips, disable account |
| Admin analytics | KPI row (active users 7d/30d, live hours, materials published, AI success rate), charts by week, top courses/lectures/materials tables, date range filter |
| System status | Live sessions now, queue depth, failed jobs with retry, provider health, AI spend this month |

### Live lecture interface

```
+---------------------------------------------------------------+
| ML · Lecture 4: Neural networks   ● LIVE 00:42:13   124 here |
| [Language: Français v] [Original: under | hidden] [A- A+] [☾]  |
+---------------------------------------------------------------+
|                                                               |
|  Un perceptron multicouche empile plusieurs couches ...       |
|  A multilayer perceptron stacks several layers ...   (muted)  |
|                                                               |
|  La rétropropagation calcule le gradient ...                  |
|  Backpropagation computes the gradient ...           (muted)  |
|                                                               |
|  … and the learning rate controls|   (partial, italic, grey)  |
|                                                               |
|                     [ ↓ Jump to live ]                        |
+---------------------------------------------------------------+
```

- **Default:** selected language large, original underneath in small muted text, aligned per sentence. Toggle hides the original. Side-by-side columns only on screens ≥ 1280 px, as an option; it misaligns because translations differ in length.
- **Partial text** appears in grey italic in the original language, and is replaced in place by the final sentence; its translation fades in 1–2 s later.
- **Auto-scroll** follows live only while the reader is at the bottom; scrolling up pauses it and shows "Jump to live".
- **Status bar** states: Live, Paused by teacher, Reconnecting (yours), Source reconnecting (the hall), Ended — notes coming soon.
- **Glossary terms** in the transcript get a subtle underline; hover shows the term in the original language.
- **Accessibility:** screen-reader announcements only for final sentences, at most one every 5 s; all controls keyboard reachable; no flashing.

## 11. Analytics architecture (Deliverable 10)

Store first-party events in Postgres with a strict schema per event, emit the important ones from the server, and report from nightly rollups. No third-party trackers, no transcript text in events.

### Three layers, three questions

| Layer | Question | Source of truth | Examples |
| --- | --- | --- | --- |
| General activity | Who uses the platform and when? | Server-side auth and session events | registrations, logins, failed logins, session start/end, session duration |
| Product usage | Which features are used? | Client events, validated server-side | course opened, notes opened, language changed, download |
| Educational engagement | Did learning actually happen? | Domain tables, not page views | live seconds actually watched (tab visible), notes read ≥ 30 s with scroll depth, flashcards **rated** (a `flashcard_reviews` row), cards mastered |

Opening the flashcards page emits `flashcards.opened`; only a submitted rating emits `flashcard.reviewed`. Live watch time counts only while the tab is visible (Page Visibility API), reported by a heartbeat every 60 s.

### Event envelope

```json
{
  "event_id": "01J9Z… (ULID, client-generated for idempotency)",
  "event_name": "transcript.language_changed",
  "category": "usage",
  "occurred_at": "2026-12-02T14:31:05.120Z",
  "user_id": "uuid (set by server from token)",
  "session_id": "uuid",
  "course_id": "uuid",
  "lecture_id": "uuid",
  "properties": { "from": "en", "to": "ar", "context": "live" },
  "client": { "surface": "web", "app_version": "0.4.1", "ua_family": "Safari" }
}
```

Each `event_name` has a Pydantic schema listing allowed property keys and types. Unknown keys are dropped. Free text is never accepted, so transcript content cannot leak into analytics.

### Event catalogue (v1)

| Category | Events | Emitted by |
| --- | --- | --- |
| auth | `auth.registered`, `auth.email_verified`, `auth.login_succeeded`, `auth.login_failed` (email hash, reason), `auth.logout`, `session.started`, `session.ended` | Server (auth webhook + API) |
| usage | `course.opened`, `course.joined`, `lecture.opened`, `live.joined`, `live.left`, `live.heartbeat`, `transcript.language_changed`, `transcript.viewed`, `transcript.downloaded`, `notes.opened`, `notes.downloaded`, `summary.viewed`, `flashcards.opened` | Client (batched) except downloads (server) |
| engagement | `notes.read` (seconds, scroll %), `flashcard.reviewed` (rating), `deck.completed` | Client for reading, server for reviews |
| teacher | `lecture.created`, `recording.started`, `recording.stopped`, `document.uploaded`, `transcript.reviewed`, `transcript.segment_corrected`, `material.edited`, `material.approved`, `material.published` | Server |
| ai | `asr.live.started/failed`, `transcription.requested/completed/failed`, `translation.requested/completed/failed`, `notes.generated`, `summary.generated`, `flashcards.generated`, `verifier.completed` (counts of flagged blocks) | Worker, with duration, model and cost |

### Pipeline

1. Client SDK (a 2 kB wrapper) queues events and flushes every 10 s or on page hide via `navigator.sendBeacon` to `POST /api/v1/events`.
2. The API validates, attaches `user_id` from the token, drops duplicates by `event_id`, and inserts in batches into `analytics_events` (monthly partitions).
3. App sessions: a session starts on first authenticated request and ends after 30 min of inactivity or logout; `user_sessions` stores start, last seen and end, giving session duration without client cooperation.
4. Nightly worker job builds `daily_metrics_platform`, `daily_metrics_course`, `daily_metrics_lecture`, `daily_metrics_ai`. The admin dashboard reads only rollups, so it stays fast.
5. Raw events are kept 13 months, then deleted; rollups are kept indefinitely because they contain no personal data.

### Admin dashboard metrics

| Group | Metrics |
| --- | --- |
| Users | Total registered, new registrations per week, DAU / WAU / MAU, average session duration, failed-login rate |
| Courses and lectures | Most active courses, most viewed lectures, live attendance per lecture (peak and average), share of enrolled students who attended live |
| Materials | Most accessed materials, transcript and notes downloads, notes read rate (read ≥ 30 s / opened) |
| Learning | Flashcards reviewed per active student, decks completed, 7-day return rate of students after a lecture |
| Languages | Live viewers per language, language switches per lecture |
| Teachers | Lectures recorded, median time from lecture end to publish, transcript correction rate (% of words changed) |
| AI | Job success and failure rates by type, median processing time, AI cost per lecture hour, live latency p50/p95, recording gaps per lecture |

The transcript correction rate doubles as a free, continuous ASR quality metric per course and accent.

### Privacy guardrails

- Teachers see course-level aggregates only, with a minimum group size of 5; no per-student surveillance view.
- Admins see per-user auth and session events for security purposes only.
- Students see their own activity and can download it.
- IP addresses are not stored in analytics; failed-login tracking stores a salted hash of the email.
- Because analytics is first-party, limited to service operation and statistics, and not shared, document it in the privacy notice and the record of processing; confirm with the university DPO whether CNIL's audience-measurement exemption applies or consent is required for client-side usage events.

## 12. Infrastructure and cost estimation (Deliverable 11)

The pilot costs roughly 220–250 USD a month, of which AI is only about 55 USD; at pilot scale fixed hosting dominates and AI APIs are far cheaper than renting GPUs.

### Deployment architecture

| Concern | Recommended (pilot) | Alternatives | Notes |
| --- | --- | --- | --- |
| Local development | Docker Compose: Supabase CLI stack (Postgres, Auth, Storage), Redis, api, ingest, worker; Next.js dev server | — | A `ReplayASR` adapter streams a WAV file with a reference transcript, so live features work offline and in tests |
| Frontend hosting | Vercel, functions pinned to an EU region | Netlify; serve Next.js from the backend platform | Only static assets and SSR; no student data stored there |
| Backend hosting | Container platform in Frankfurt or Paris (Render, Fly.io) running 3 services from one image | Scaleway Paris (VM or Serverless Containers) for full French sovereignty | Needs long-lived WebSocket and SSE connections: avoid pure function platforms |
| Database + auth + files | Supabase Pro, Paris region | Neon + Keycloak + Scaleway Object Storage | One vendor, one DPA |
| Redis | Managed Redis in the same region | Upstash EU | Non-durable data only |
| AI | Hosted APIs (ASR, LLM) behind adapters | Scaleway L4 GPU at 0.75 EUR/h for self-hosted Nemotron or Parakeet | Self-host later, for sovereignty or very high volume |
| Workers | Same container image, `worker` command, autoscale on queue depth | — | Separate `live` and `batch` queues |
| Monitoring | Sentry (EU), uptime checks on `/healthz` and the SSE endpoint | Grafana Cloud | Alert on: ingest errors, queue age > 2 min, job failure rate > 5% |
| Logging | JSON logs to the platform log drain, 14-day retention | Better Stack | Never log audio or transcript text |
| CI/CD | GitHub Actions: lint, type-check, tests, build image, deploy to staging on merge, production on tag | — | Database migrations run as a release step |

### Unit cost: one lecture hour (API path, assumptions in the notes)

| Step | Service | Cost per lecture hour (USD) |
| --- | --- | --- |
| Live ASR | Voxtral Realtime API, $0.008/min | 0.48 |
| Batch ASR | Voxtral Mini Transcribe V2, $0.003/min | 0.18 |
| Live translation, 3 languages | Claude Haiku 5.5 with context and glossary (\~1,350 calls) | 0.20 |
| Final-transcript translation | Haiku 5.5, Batch API | 0.05 |
| Notes, summary, flashcards, verifier | Sonnet 5.5 with prompt caching + Haiku verifier | 0.25 |
| **Total** |  | **about 1.16** |

Assumptions: 150 spoken words per minute, about 9,000 words and 12,000 tokens per hour; 3 target languages; one regeneration per lecture. Choosing Soniox for live ASR would cut the total to about 0.80. Storage is negligible: Opus speech audio at 32 kbit/s is about 14 MB per hour.

### Monthly scenarios

| Scenario | Assumptions | Fixed costs (USD/month) | AI + storage (USD/month) | Total (USD/month) |
| --- | --- | --- | --- | --- |
| 1. Prototype | 20 users, 10 lecture hours of testing | 0–60 (free tiers; Supabase Pro 25 once data matters) | about 12 | 15–75 |
| 2. University pilot | 3 courses, 150 students, 4 languages, 40 lecture hours | 160–190: Supabase Pro 25, Vercel Pro \~20, 3 backend services \~60–90, Redis \~10, Sentry \~26, email \~15 | about 55 | 220–250 |
| 3. Larger deployment | 10 universities, 5,000 students, 2,000 lecture hours | 900–1,300: bigger database tier, autoscaled backend, observability, email | about 2,400 at list prices | 3,300–3,700 (about 0.70 per student) |

One-off pilot hardware: a wireless lavalier mic per recording kit (about 150–250 EUR) and a phone stand and charger. Fixed hosting prices marked \~ are approximate list prices and should be checked when accounts are created.

### Self-hosted models versus APIs

| Factor | Hosted APIs | Self-hosted open weights |
| --- | --- | --- |
| Cost at pilot scale | About 1 USD per lecture hour, zero when idle | One L4 GPU 24/7 is about 548 EUR/month on Scaleway, even with no lectures |
| Break-even | — | Live ASR only beats APIs at roughly 1,000+ lecture hours a month, and lectures cluster in daytime peaks |
| Data control | DPA and provider region; vendor sees audio | Audio never leaves your infrastructure |
| Quality and features | Newest models, vocabulary biasing, diarization included | Strong open models exist (Nemotron 3.5, Parakeet v3, Voxtral Realtime, Qwen) but you own tuning and updates |
| Operations | None | GPU drivers, scaling, monitoring, on-call during lectures |

Recommendation: APIs for the prototype and pilot; keep the adapters so a university that demands on-premise processing can get a self-hosted ASR profile (Nemotron 3.5 or Voxtral Realtime on an L4/L40S in Paris) without code changes elsewhere.

## 13. Development roadmap (Deliverable 12)

Nine phases over about 22 weeks for 2–3 developers, reordered from the brief in three ways: a 2-week risk spike comes first, event tracking is built into the foundation rather than bolted on in Phase 6, and the corrected transcript ships before translation and AI notes, so the first working prototype exists by week 12.

```mermaid
gantt
  title Lecture assistant roadmap (start date is a placeholder)
  dateFormat YYYY-MM-DD
  axisFormat %d %b
  section Discovery
  P0 Spikes - iOS recording, ASR bake-off, DPO     :p0, 2027-01-04, 14d
  section Platform
  P1 Foundation - auth, roles, DB, events          :p1, 2027-01-11, 21d
  P2 Courses and lectures                          :p2, after p1, 14d
  section Live
  P3 Recording and live transcription              :p3, after p2, 28d
  P4 Final transcript and teacher correction       :p4, after p3, 14d
  First working prototype                          :milestone, m1, after p4, 0d
  P5 Live translation                              :p5, after p4, 14d
  section Study materials
  P6 AI notes, summary, flashcards, publish        :p6, after p5, 21d
  P7 Analytics dashboard                           :p7, after p6, 10d
  section Pilot
  P8 Hardening, native recorder if needed, pilot   :p8, after p7, 21d
```

| Phase | Objectives and features | Main technical tasks | Depends on | Deliverables | Testing | Main risks |
| --- | --- | --- | --- | --- | --- | --- |
| P0 Discovery (2 wk) | Remove the two biggest unknowns before building | iPhone Safari 2-hour recording test (screen on, locked, backgrounded, phone call); record 3 lectures with lav mic and consent; ASR bake-off script; DPO meeting | Teacher consent | Bake-off report, chosen ASR + LLM, recording verdict (web OK or native needed), signed data-processing plan | WER, term recall, latency measured | No consenting teacher; DPO delay |
| P1 Foundation (3 wk) | Accounts and the skeleton everything sits on | Repo, CI, Docker Compose; Supabase Auth flows; `users`, `user_roles`, invitations; policy module; app shell, design tokens; analytics SDK + `/events` + `user_sessions`; audit log | — | Register, verify, login, reset, admin invites teacher, role-aware dashboards | Permission matrix tests, auth E2E | Role leakage through token metadata |
| P2 Courses and lectures (2 wk) | Course structure and access | Courses CRUD, teacher assignment, join codes, enrollments, lectures CRUD, invite links, lists | P1 | Admin builds a course; students join; lectures listed | API tests for every access path | Code/link edge cases |
| P3 Recording and live transcription (4 wk) | Core live loop | Recorder page (AudioWorklet, IndexedDB buffer, Wake Lock); ingest WS seq/ack; ASR adapter (+ ReplayASR); segment model; Redis fan-out; SSE endpoint with replay; live view UI; audio archive | P2, P0 verdict | A real lecture streamed live to 30 browsers and archived | Fault injection (drop network, kill ingest), 2-hour soak on a real iPhone, 300-client SSE load | iOS backgrounding; provider limits |
| P4 Final transcript (2 wk) | **First working prototype** | Batch ASR job, transcript versions, review workspace transcript pane with audio playback and correction, publish transcript | P3 | Teacher publishes a corrected transcript; students read it | Version integrity tests; E2E review flow | Alignment of live vs final segments |
| P5 Live translation (2 wk) | Students follow in EN/FR/AR/ZH | Sentence assembler, translate jobs, `translation_units`, per-language SSE filtering, interlinear UI, RTL, batch translation of final transcript | P3, P4 | Live and post-lecture translations in 4 languages | Native-speaker spot checks; latency p95 | Arabic/Chinese quality on jargon |
| P6 Study materials (3 wk) | Notes, summary, flashcards with review and publish | Outline + section prompts, JSON schemas, verifier, `materials` and versions, TipTap editor with source chips, flashcard review table, publish flow, student study pages, flashcard study mode | P4 | Teacher-approved materials published for a real lecture | Golden-set evaluation (Section 14) | Hallucinated or shallow notes |
| P7 Analytics (1.5 wk) | Module requirement: meaningful reporting | Rollup jobs, admin analytics pages, my-activity page | P1 events, P6 | Admin dashboard with all Section 11 metrics | Rollup correctness tests against seeded events | Metric definitions disputed |
| P8 Hardening and pilot (3 wk) | Run a real course safely | Security review, retention jobs, export/delete, accessibility audit, Capacitor recorder if P0 required it, runbook, pilot onboarding | All | Pilot live with 1–3 courses; feedback loop | Pen-test checklist, WCAG audit, full E2E | Teacher adoption; lecture-day incidents |

### Essential for the first working prototype (end of P4)

Auth with three roles, courses, enrollments, lectures, mobile recorder, live transcript to students, archived audio, final transcript with teacher correction, publication, event tracking. Translation and AI notes follow immediately after, so the pilot gets the full value.

### Postponed until after the pilot

University SSO, OCR for scanned PDFs, cross-course search, notes regeneration with instructions, bulk CSV enrollment, LMS integration, diarization, AI chat with lectures, self-hosted models, native student app.

## 14. Testing strategy

Test the software like any web app, and test the AI with a fixed, authorized golden set of real lectures that every model or prompt change must pass before release.

### Software tests

| Type | Scope | Tools | Gate |
| --- | --- | --- | --- |
| Unit | Domain logic: policy module, segment assembler, seq/ack buffer, retention rules, rollups | pytest, Vitest | Every PR |
| Backend API | Every endpoint, happy path + validation errors; OpenAPI contract fuzzing | pytest + httpx, Schemathesis | Every PR |
| Authorization matrix | Generated test for every (role × membership × endpoint) combination; asserts 200/404 as specified; students can never reach role or admin endpoints | pytest parametrize | Every PR, must be 100% |
| Frontend | Components, forms, live-view reducer (partial/final/translation ordering, dedupe by seq) | Vitest + Testing Library | Every PR |
| WebSocket / SSE | Recorder protocol with simulated phone; reconnect with Last-Event-ID replays exactly the missing events, no duplicates | pytest-asyncio, ReplayASR | Every PR |
| Audio streaming fault injection | Drop, delay and reorder frames; kill ingest mid-lecture; provider timeouts | Toxiproxy in Docker Compose | Nightly |
| Mobile recording | Real iPhones (2 iOS versions): 2-hour run, screen lock, app switch, incoming call, Control Center, low battery, Wi-Fi ↔ 4G handover; record battery drain and heat | Manual test script + device log | Each recorder release |
| Concurrency / load | 300 SSE clients on one lecture; 10 simultaneous lectures; translation queue under burst | k6 (SSE), Locust | Before pilot, then monthly |
| End-to-end | Full journeys J1–J8 in Chromium and WebKit with ReplayASR | Playwright | On merge to main |
| Security | Dependency scan, secrets scan, OWASP ZAP baseline, manual review of auth and uploads | GitHub Dependabot, gitleaks, ZAP | Before pilot |
| Accessibility | Automated axe checks + keyboard and screen-reader pass on live view and study pages | axe-core, VoiceOver, NVDA | Before pilot |

### AI quality evaluation

**Golden set.** With written consent from teachers (and a notice to students), collect 10–15 hours across at least 5 teachers: English and French, native and non-native accents, 2 noisy rooms, 2 lectures over 2 hours, and at least 3 technical subjects (e.g. maths with formulas, ML, law). Paid student annotators produce reference transcripts for 30-minute excerpts (about 6 hours total), a term list per lecture, and a teacher-written list of the 10 key points each lecture must cover. Store it encrypted, access-restricted, and never use it to train third-party models.

| Component | Metrics | Pass bar for the pilot |
| --- | --- | --- |
| Live ASR | WER and CER (jiwer, normalized text); glossary-term recall; final-segment latency p50/p95; stratified by accent, noise, language | WER ≤ 12% on clean lav-mic audio; term recall ≥ 90% with glossary; p95 ≤ 4 s |
| Batch ASR | Same, plus timestamp accuracy on 50 spot checks | WER at least 20% lower than live on the same audio |
| Translation | chrF / COMET against 200 reference sentences per language translated by native students; blind 1–5 adequacy and terminology ratings by 2 native speakers per language | Mean adequacy ≥ 4.0; no term errors on glossary items in > 5% of sentences |
| Notes | Coverage of the teacher's key points; unsupported-claim rate (human check of verifier output on 3 lectures); structure and usefulness rated by 5 students | ≥ 9 of 10 key points; unsupported claims < 2% of blocks after verifier flags |
| Summary | Key-point coverage; zero contradictions with the notes | ≥ 7 of 10 key points |
| Flashcards | Answerable from transcript (human check); correctness; duplicates; teacher acceptance rate | ≥ 95% answerable and correct; teacher accepts ≥ 70% unedited |

**How to run it.** A CLI `eval run --component asr --provider X` processes the golden set and writes a scored report to the repo. Use an LLM-as-judge only for coverage and support checks, and calibrate it against human labels on 3 lectures first. Re-run the full suite before changing any model, prompt version or provider; track results per `prompt_version` in `generation_runs`.

## 15. Risks and mitigations (Deliverable 13)

The biggest risks are not the AI models; they are audio capture in the room, legal approval, and whether teachers have time to review.

| # | Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| 1 | iOS Safari stops or mutes the microphone when backgrounded or locked; behaviour differs between Safari tabs and home-screen web apps | High | High | P0 spike on real devices; record in a Safari tab, not a home-screen app; Wake Lock + warnings; local buffer; Capacitor wrapper with the iOS background audio mode as the planned fallback |
| 2 | Poor audio (room echo, teacher walks away, student chatter) | High | High | Wireless lavalier mic in the kit; live level meter and "low audio" warning; measure WER by room in the golden set |
| 3 | University DPO or ethics board delays or blocks recording | Medium | High | Engage in P0; supply a data-processing record, retention policy, EU hosting, teacher consent form and student notice; offer an EU-only provider profile |
| 4 | Teachers do not review materials, so nothing gets published | Medium | High | Fast review UI that only asks for attention on flagged items; course setting to auto-publish transcripts; weekly review digest; measure time-to-publish |
| 5 | AI notes include invented or shallow content | Medium | High | Citation-required schema, verifier pass, teacher review, golden-set gate before any prompt or model change |
| 6 | Translation errors on technical terms, especially AR and ZH | Medium | Medium | Glossary from slides fed to translation; original text always visible; native-speaker evaluation; per-term feedback button for students (P1) |
| 7 | Students treat unreviewed live text as authoritative | Medium | Medium | Clear "Live — unreviewed" label; published version replaces it after review |
| 8 | ASR or LLM provider outage during a lecture | Low | High | Audio archive independent of ASR; fallback provider in config; batch pass repairs the transcript afterwards |
| 9 | Provider price or terms change, or a model is retired | Medium | Medium | Adapters, eval harness, at least two qualified providers per capability |
| 10 | Students in class recorded without consent | Medium | High | Teacher-only mic, Pause button for discussions, notice in room and app, no diarization of students, short audio retention |
| 11 | Copyright and ownership of lecture content | Medium | Medium | Teacher agreement stating who owns recordings and generated materials; materials visible only to enrolled students; watermark downloads |
| 12 | Scope creep for a student team | High | Medium | Strict P0/P1/P2 list; demo the walking skeleton at week 12 before adding features |
| 13 | Real-time infrastructure bugs (duplicates, ordering, reconnect) | Medium | Medium | Seq-based protocol, idempotent inserts, replay tests and fault injection in CI |
| 14 | Cost surprises | Low | Low | Per-run cost recorded in `generation_runs`; monthly budget alert; provider spend caps |

## 16. Final recommended prototype architecture (Deliverable 14)

Build one Next.js app and one FastAPI modular monolith on Supabase (Paris), with Redis for fan-out and jobs, hosted streaming and batch ASR plus Claude behind adapters, SSE to students, and a lav-mic iPhone recorder in Safari with a native wrapper ready as the fallback.

| Decision | Choice |
| --- | --- |
| Frontend | Next.js + TypeScript + Tailwind + shadcn/ui, one app, role-aware |
| Backend | FastAPI modular monolith; processes `api`, `ingest`, `worker` from one image |
| Data | PostgreSQL on Supabase Paris; Supabase Auth and Storage; Redis for pub/sub and arq jobs |
| Live delivery | WebSocket from recorder (seq/ack); SSE to students with Last-Event-ID replay |
| Live ASR | Hosted streaming API chosen in the P0 bake-off; default Voxtral Realtime (EU vendor) |
| Batch ASR | Voxtral Mini Transcribe V2 (or bake-off winner) with slide glossary context |
| Translation | Claude Haiku 5.5 per final sentence, cached per language; DeepL as fallback |
| Study materials | Claude Sonnet 5.5, outline-then-sections, JSON schemas with segment citations, Haiku verifier |
| Recording device | iPhone in Safari + wireless lavalier mic; Capacitor iOS wrapper if the P0 spike fails |
| Hosting | Vercel (EU) + container platform in Frankfurt/Paris + Supabase Paris; Sentry EU |
| Pilot cost | About 220–250 USD/month all-in; AI about 1.2 USD per lecture hour |

**Why this is the best balance.**

- **Complexity:** two codebases, one database, one extra service (Redis). No Kafka, no Kubernetes, no microservices, no GPUs to operate.
- **Performance:** the expensive steps (ASR, translation) run once per lecture and per language, never per student, so 300 viewers cost the same as 3. SSE scales across API instances through Redis.
- **Cost:** pay-per-use AI means an idle month costs almost nothing; at pilot volume APIs are 5–10× cheaper than a dedicated GPU.
- **Future scale:** institutions table, versioned transcripts, partitioned analytics and provider adapters let the same design grow to multiple universities, add SSO through Keycloak, or switch to self-hosted Nemotron/Voxtral/Qwen for a university that requires on-premise processing, without a rewrite.
- **Trust:** grounded generation with citations, a verifier, visible AI-draft versus teacher-approved status, EU data handling and short audio retention address the main reasons a university would say no.

## 17. Decisions that need your input

These seven choices change the build or the budget; each has a recommended default so work can start before they are settled.

- [ ] **EU-only processing.** Must all AI processing stay in the EU (decided with the DPO)? Default: EU vendor for ASR, Claude for LLM with an EU-region check; switch the LLM to Mistral if EU-only is mandatory.
- [ ] **Audio retention.** Default: keep original audio 90 days after publication for re-processing, then delete; teacher can delete earlier. Alternative: delete right after the batch pass (cheaper in privacy terms, but no re-processing).
- [ ] **Transcript publication.** Should corrected transcripts auto-publish 24 h after the lecture unless the teacher objects, or always wait for approval? Default: per-course setting, "wait for approval".
- [ ] **Student sign-up restriction.** Limit registration to university email domains? Default: yes, with an admin-managed allowlist.
- [ ] **Pilot size.** Confirm courses, students and lecture hours per week; the cost model assumes 3 courses, 150 students and 40 hours a month.
- [ ] **Recording logistics.** Who holds the iPhone and lav mic in each lecture (teacher or a student assistant), and can the project buy 2–3 mic kits (about 150–250 EUR each)?
- [ ] **Launch languages.** Confirm English, French, Arabic (Modern Standard) and Chinese (Simplified) for live translation, and EN/FR for the interface.

## Sources

Pages opened or searched for this blueprint (December 2026). Fixed hosting prices for Vercel, Render, Sentry and email providers are approximate and were not checked.

- [NVIDIA Nemotron 3.5 ASR Streaming 0.6B — model card](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b)
- [NVIDIA Nemotron Speech Streaming EN 0.6B — model card](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b)
- [NVIDIA Parakeet TDT 0.6B v3 — model card](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3)
- [Parakeet TDT 0.6B v3 — NGC container page](https://catalog.ngc.nvidia.com/orgs/nim/nvidia/containers/parakeet-0.6b-tdt/1.3.0)
- [Voxtral Realtime — technical report](https://arxiv.org/abs/2602.11298)
- [Voxtral Mini 4B Realtime — model card](https://huggingface.co/mistralai/Voxtral-Mini-4B-Realtime-2602)
- [Mistral — Voxtral Transcribe 2 announcement and pricing](https://mistral.ai/news/voxtral-transcribe-2)
- [Mistral — Voxtral Mini Transcribe Realtime 3 model page](https://docs.mistral.ai/models/voxtral-mini-transcribe-realtime-3-0.md)
- [Mistral — Regional inference endpoints](https://docs.mistral.ai/inference/regional-inference)
- [Deepgram — pricing](https://deepgram.com/pricing)
- [Deepgram streaming list prices (Smallest.ai summary)](https://smallest.ai/blog/deepgram-pricing-plans-cost-what-you-get-in-2026)
- [Soniox — pricing](https://soniox.com/pricing)
- [Soniox — real-time speech translation](https://soniox.com/speech-translation/english/arabic)
- [Gladia — pricing](https://www.gladia.io/pricing.md)
- [SeamlessM4T v2 — model card (CC-BY-NC-4.0)](https://huggingface.co/facebook/seamless-m4t-v2-large/blob/main/README.md?code=true)
- [whisper\_streaming (UFAL)](https://github.com/ufal/whisper_streaming)
- [DeepL API pricing (G2 summary)](https://www.g2.com/products/deepl-api/pricing)
- [Anthropic — Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- [Claude Haiku 5.5 pricing coverage](https://www.digitalapplied.com/blog/claude-haiku-5-5-price-long-context-upgrade)
- [Claude Sonnet 5.5 pricing coverage](https://apidog.com/blog/claude-sonnet-5-5-pricing/)
- [Qwen3.8-27B Apache 2.0 release coverage](https://www.eweek.com/news/alibaba-qwen3-8-27b-license-apac-china/)
- [Supabase — pricing](https://supabase.com/pricing.md)
- [Scaleway — GPU pricing (L4)](https://scaleway.com/fr/tarifs/gpu)
- [WebKit bug 239602 — microphone lost in background for installed web apps](https://bugs.webkit.org/show_bug.cgi?id=239602)
- [WebKit bug 236509 — PWA microphone stops when minimized](https://bugs.webkit.org/show_bug.cgi?id=236509)
- [Apple Developer Forums — WKWebView background microphone with UIBackgroundModes audio](https://developer.apple.com/forums/thread/689182)
