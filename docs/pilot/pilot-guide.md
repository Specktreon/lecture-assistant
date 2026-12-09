# Pilot guide

A pilot runs the assistant with 1–3 real courses for a few weeks to learn whether
teachers and international students use it, and what breaks on lecture days.

## Roles and set-up (admin)

1. Create the first admin: `make seed-admin EMAIL=you@university.fr`.
2. Admin → Users → **Invite a teacher or admin** (they receive an email and set a
   password).
3. Admin → Courses → create each course and assign its teachers.
4. Settings → **Data retention**: confirm the periods agreed with the data protection
   officer (default: audio 90 days, raw activity 13 months).
5. Give each teacher the student notice (`privacy-notice.md`) to share with the class.

## Teachers

1. Open the course and share its **join code** with the students (or the lecture link).
2. Create a lecture (title, date, the language you will speak).
3. In the room: open the lecture's **Record** page on the phone, confirm the recording
   notice, and press **Start recording**. Pause during discussions you do not want recorded.
4. After the lecture, open **Transcript**: correct lines that are wrong, then
   **Publish**. Students only see published transcripts.
5. Open **Study materials**: check the notes, summary and flashcards (items the fact
   check flagged need a decision), then **Publish**.
6. **Course analytics** (link on the course page) shows how the class uses the course.
   Figures from fewer than 5 students are hidden.
7. You can delete a lecture's recording early from the transcript page; the transcript
   stays.

## Students

1. Create an account, verify your email, then **Join a course** with the code your
   teacher gives you.
2. During a lecture, open it and choose **Watch live**; pick your language to read a
   translation under each line.
3. After the lecture, read the transcript, notes and summary, and study the
   flashcards. **My activity** shows your progress.
4. Settings → **Your data** downloads everything stored about you; **Delete my
   account** removes it.

## What to measure

- Teachers: time from the end of a lecture to publication; how many lines they
  correct; whether they keep recording after week 2.
- Students: how many follow live, read notes and study flashcards (Analytics); a short
  survey in week 2 and at the end.
- Operations: incidents per lecture day (see `../runbook.md`).

## Feedback loop

Collect feedback weekly (a short form or a 15-minute call per teacher). Record issues
with the date, course and `request_id` when there was an error message.
