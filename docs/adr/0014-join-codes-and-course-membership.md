# 0014. Join codes and course membership

- Status: accepted
- Date: 2026-12-05

## Context

Blueprint decision 4: a course join code enrolls a student; a lecture link is only a
shortcut for students already enrolled. Milestone D (P2) implements courses, teacher
assignments, enrollments and lectures (features C1–C4, L1–L3). Some details were open:
what codes look like, what happens when a removed student uses the code again, and who
may change what.

## Decision

- **Join codes** are 8 characters from `ABCDEFGHJKMNPQRSTUVWXYZ23456789` (no 0/O, 1/I/L),
  about 8.5 × 10¹¹ values, unique per course. They are shown as `ABCD-EFGH`; input is
  normalised (case, spaces and dashes ignored). `POST /courses/join` is rate limited to
  10 attempts per user per minute, so guessing a code is impractical.
- **Teachers control the code:** copy it or the join link (`/join/{code}`), turn joining
  off, or rotate it. Rotation invalidates the old code immediately.
- **Removal is soft** (`course_enrollments.status = removed`, with who and when). A removed
  student loses access at once. **They can rejoin with a valid code**, which reactivates
  the same row and is audited with `rejoin: true`. Teachers rotate the code to stop that;
  the interface says so next to the roster. Chosen by the product owner over a hard block.
- **Joining is idempotent:** joining a course you are already in returns the course and
  writes nothing.
- **Roles still gate relations.** An assignment counts only while the user holds the
  teacher role, an enrollment only while they hold the student role. Revoking a role
  therefore removes course access everywhere without touching course rows.
- **Who may do what** (all in `policy/`):
  - admins: everything, including creating courses, archiving, assigning teachers;
  - assigned teachers (owner or assistant): edit title, code and description, toggle and
    rotate the join code, read and edit the roster, create, edit and archive lectures;
  - enrolled students: read the course and its scheduled lectures.
    Users who may not know the course exists get 404 (including archived courses for
    students); members without the permission get 403.
- **Lecture links** use a random `invite_token` (`/l/{token}`). Resolving it requires
  course membership like any lecture read; the link never enrolls. Non-members see the
  same "not found" page with a pointer to the join-by-code form. The login page now
  accepts a same-site `?next=` path so a link opened while signed out survives sign-in.
- **`course.joined` is a server event** (property `via`), not a client one as the
  blueprint's catalogue lists it: the server knows for certain that the enrollment
  happened, and the client may never send it. `lecture.created` is a server event as the
  blueprint says. Both carry `course_id` / `lecture_id` columns.
- **Archived courses are read-only:** writes other than restoring answer 409
  `course-archived`; teacher assignment stays possible so admins can tidy up.

- **End-to-end runs** raise the per-IP auth limit (`AUTH_RATE_LIMIT_PER_MINUTE`, default
  10 as the blueprint says): five journeys now sign in from one address within a minute.

## Consequences

- A leaked code lets anyone with a student account join until a teacher rotates it or
  turns joining off; the roster shows who joined and how.
- The authorization matrix test now checks every course-scoped endpoint against eleven
  relations (outsider, enrolled, removed, enrolled without the student role, assigned
  teacher, assistant, unassigned teacher, assigned without the teacher role, admin,
  disabled admin, anonymous) on a fresh course per request.
