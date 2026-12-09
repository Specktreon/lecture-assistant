/**
 * Typed client for the Lecture Assistant API.
 *
 * `schema.d.ts` is generated from the FastAPI OpenAPI schema by `make gen-client`.
 * Never edit it by hand, and never call our API with a hand-written fetch.
 */
import createClient, { type ClientOptions } from "openapi-fetch";

import type { components, paths } from "./schema";

export type { components, paths };

type Schemas = components["schemas"];

export type HealthResponse = Schemas["HealthResponse"];
export type TokenResponse = Schemas["TokenResponse"];
export type MeResponse = Schemas["MeResponse"];
export type Role = Schemas["Role"];
export type LanguageResponse = Schemas["LanguageResponse"];
export type AdminUser = Schemas["AdminUser"];
export type InvitationOut = Schemas["InvitationOut"];
export type AuditEntry = Schemas["AuditEntry"];
export type EventIn = Schemas["EventIn"];
export type CourseOut = Schemas["CourseOut"];
export type CourseStatus = Schemas["CourseStatus"];
export type TeacherRole = Schemas["TeacherRole"];
export type StudentOut = Schemas["StudentOut"];
export type LectureOut = Schemas["LectureOut"];
export type LectureStatus = Schemas["LectureStatus"];
export type RecorderTicket = Schemas["RecorderTicket"];
export type RecordingSessionOut = Schemas["RecordingSessionOut"];
export type LiveState = Schemas["LiveState"];
export type LiveSnapshot = Schemas["LiveSnapshot"];
export type SegmentOut = Schemas["SegmentOut"];
export type TranscriptView = Schemas["TranscriptView"];
export type TranscriptSegmentOut = Schemas["TranscriptSegmentOut"];
export type TranscriptVersionOut = Schemas["TranscriptVersionOut"];
export type TranscriptPublication = Schemas["TranscriptPublication"];
export type ProcessingStatus = Schemas["ProcessingStatus"];
export type RecordingAudio = Schemas["RecordingAudio"];
export type WordOut = Schemas["WordOut"];
export type CorrectedSegment = Schemas["CorrectedSegment"];
export type TranslationOut = Schemas["TranslationOut"];
export type MaterialsView = Schemas["MaterialsView"];
export type NotesOut = Schemas["NotesOut"];
export type SummaryOut = Schemas["SummaryOut"];
export type NotesEdit = Schemas["NotesEdit"];
export type SummaryEdit = Schemas["SummaryEdit"];
export type Section = Schemas["Section"];
export type Block = Schemas["Block"];
export type Checked = Schemas["Checked"];
export type CardOut = Schemas["CardOut"];
export type GenerationStatus = Schemas["GenerationStatus"];
export type StudyDeck = Schemas["StudyDeck"];
export type StudyCard = Schemas["StudyCard"];
export type ReviewOut = Schemas["ReviewOut"];
export type AnalyticsDashboard = Schemas["AnalyticsDashboard"];
export type DashboardWeek = Schemas["Week"];
export type MyActivity = Schemas["MyActivity"];
export type ActivityDay = Schemas["ActivityDay"];
export type CourseAnalytics = Schemas["CourseAnalytics"];
export type CourseLectureRow = Schemas["CourseLectureRow"];
export type RetentionPolicy = Schemas["RetentionPolicy"];

export function createApiClient(baseUrl: string, options: Omit<ClientOptions, "baseUrl"> = {}) {
  return createClient<paths>({ ...options, baseUrl });
}

export type ApiClient = ReturnType<typeof createApiClient>;
