import { problemCode } from "./problem";

/** Problem codes that have their own message under `errors.*`; anything else is generic. */
const KNOWN = new Set([
  "invalid-credentials",
  "email-not-confirmed",
  "account-disabled",
  "rate-limited",
  "weak-password",
  "invalid-invitation",
  "validation-error",
  "user-exists",
  "already-invited",
  "self-lockout",
  "unknown-language",
  "invalid-join-code",
  "course-archived",
  "lecture-archived",
  "not-a-teacher",
  "invalid-schedule",
  "recording-in-progress",
  "recording-ended",
  "transcript-changed",
  "transcript-empty",
  "nothing-to-process",
  "materials-changed",
  "materials-empty",
  "materials-flagged",
  "nothing-to-generate",
  "wrong-password",
  "last-admin",
  "audio-deleted",
  "audio-in-use",
  "invalid-slides",
  "too-large",
  "upload-incomplete",
  "invalid-chunk",
  "unauthorized",
  "network",
]);

export type ErrorKey =
  | "invalidCredentials"
  | "emailNotConfirmed"
  | "accountDisabled"
  | "rateLimited"
  | "weakPassword"
  | "invalidInvitation"
  | "validationError"
  | "userExists"
  | "alreadyInvited"
  | "selfLockout"
  | "unknownLanguage"
  | "invalidJoinCode"
  | "courseArchived"
  | "lectureArchived"
  | "notATeacher"
  | "invalidSchedule"
  | "recordingInProgress"
  | "recordingEnded"
  | "transcriptChanged"
  | "transcriptEmpty"
  | "nothingToProcess"
  | "materialsChanged"
  | "materialsEmpty"
  | "materialsFlagged"
  | "nothingToGenerate"
  | "wrongPassword"
  | "lastAdmin"
  | "audioDeleted"
  | "audioInUse"
  | "invalidSlides"
  | "tooLarge"
  | "uploadIncomplete"
  | "invalidChunk"
  | "unauthorized"
  | "network"
  | "generic";

/** Message key under `errors` for an API error body (or a thrown fetch error). */
export function errorKey(error: unknown): ErrorKey {
  const code = error instanceof TypeError ? "network" : problemCode(error);
  if (!code || !KNOWN.has(code)) return "generic";
  return code.replace(/-([a-z])/g, (_, c: string) => c.toUpperCase()) as ErrorKey;
}
