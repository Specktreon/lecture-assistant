import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createMemoryStore } from "@/lib/auth/token-store";
import { COURSE_ID, course, lecture, LECTURE_ID, STAFF_VIEW } from "@/test/course-fixtures";
import { fakeApi, ME_STUDENT, problem } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";

import { CoursePage } from "./course-page";
import { LectureLink, LecturePage } from "./lecture-page";
import { NewLecture } from "./lecture-form";
import { MyCourses } from "./my-courses";

const router = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/" }));

beforeEach(() => {
  router.replace.mockReset();
  router.push.mockReset();
});

const session = () => ({ accessToken: "a", refreshToken: "r", expiresAt: Date.now() + 3_600_000 });
const STUDENT_ROW = {
  id: "00000000-0000-4000-8000-0000000000aa",
  full_name: "Sam Student",
  email: "sam@example.com",
  status: "active",
  joined_via: "code",
  enrolled_at: "2026-12-02T10:00:00Z",
};

function setup(ui: React.ReactElement, routes: Parameters<typeof fakeApi>[0] = {}) {
  const api = fakeApi({
    "GET /api/v1/me": () => ({ body: ME_STUDENT }),
    "GET /api/v1/languages": () => ({
      body: {
        items: [
          {
            code: "fr",
            name: "French",
            native_name: "Français",
            rtl: false,
            enabled_for_live: true,
          },
        ],
      },
    }),
    ...routes,
  });
  renderWithProviders(ui, { auth: { store: createMemoryStore(session()), client: api.client } });
  return api;
}

describe("MyCourses", () => {
  it("joins a course by code and opens it", async () => {
    const api = setup(<MyCourses />, {
      "GET /api/v1/courses": () => ({ body: { items: [] } }),
      "POST /api/v1/courses/join": () => ({ body: course() }),
    });
    expect(await screen.findByText("No courses yet")).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("Join code"), "abcd-2345");
    await userEvent.click(screen.getByRole("button", { name: "Join" }));

    await waitFor(() => expect(router.push).toHaveBeenCalledWith(`/courses/${COURSE_ID}`));
    expect(api.calls.find((c) => c.method === "POST")?.body).toEqual({ code: "abcd-2345" });
  });

  it("explains a wrong code", async () => {
    setup(<MyCourses />, {
      "GET /api/v1/courses": () => ({ body: { items: [] } }),
      "POST /api/v1/courses/join": () => problem("invalid-join-code", 404),
    });
    await userEvent.type(await screen.findByLabelText("Join code"), "ZZZZZZZZ");
    await userEvent.click(screen.getByRole("button", { name: "Join" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No open course has this code");
    expect(router.push).not.toHaveBeenCalled();
  });

  it("lists my courses with the next lecture", async () => {
    setup(<MyCourses />, {
      "GET /api/v1/courses": () => ({
        body: {
          items: [
            course({
              next_lecture: {
                id: LECTURE_ID,
                title: "Vector spaces",
                scheduled_start: "2030-01-07T09:00:00Z",
              },
            }),
          ],
        },
      }),
    });
    const card = await screen.findByRole("link", { name: /Algèbre linéaire/ });
    expect(card).toHaveAttribute("href", `/courses/${COURSE_ID}`);
    expect(card).toHaveTextContent("Next: Vector spaces");
    expect(card).toHaveTextContent("Taught by Tina Teacher");
  });
});

describe("CoursePage", () => {
  const lectures = { items: [lecture()] };

  it("shows students the lectures but no staff controls", async () => {
    setup(<CoursePage courseId={COURSE_ID} />, {
      [`GET /api/v1/courses/${COURSE_ID}`]: () => ({ body: course() }),
      [`GET /api/v1/courses/${COURSE_ID}/lectures`]: () => ({ body: lectures }),
    });
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Algèbre linéaire");
    expect(await screen.findByRole("link", { name: /Vector spaces/ })).toHaveAttribute(
      "href",
      `/lectures/${LECTURE_ID}`,
    );
    expect(screen.getByText("Upcoming")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Join code" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "New lecture" })).not.toBeInTheDocument();
  });

  it("gives staff the join code, roster and lecture creation", async () => {
    const api = setup(<CoursePage courseId={COURSE_ID} />, {
      [`GET /api/v1/courses/${COURSE_ID}`]: () => ({ body: course(STAFF_VIEW) }),
      [`GET /api/v1/courses/${COURSE_ID}/lectures`]: () => ({ body: lectures }),
      [`GET /api/v1/courses/${COURSE_ID}/students`]: () => ({ body: { items: [STUDENT_ROW] } }),
      [`DELETE /api/v1/courses/${COURSE_ID}/students/${STUDENT_ROW.id}`]: () => ({ status: 204 }),
      [`POST /api/v1/courses/${COURSE_ID}/join-code/rotate`]: () => ({
        body: course({ ...STAFF_VIEW, join_code: "WXYZ6789" }),
      }),
    });

    expect(await screen.findByText("ABCD-2345")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New lecture" })).toHaveAttribute(
      "href",
      `/courses/${COURSE_ID}/lectures/new`,
    );
    const table = await screen.findByRole("table", { name: "Enrolled students" });
    await userEvent.click(
      within(table).getByRole("button", { name: "Remove Sam Student from the course" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "New code" }));
    await waitFor(() =>
      expect(api.calls.map((c) => `${c.method} ${c.path}`)).toEqual(
        expect.arrayContaining([
          `DELETE /api/v1/courses/${COURSE_ID}/students/${STUDENT_ROW.id}`,
          `POST /api/v1/courses/${COURSE_ID}/join-code/rotate`,
        ]),
      ),
    );
  });

  it("answers not found without saying whether the course exists", async () => {
    setup(<CoursePage courseId={COURSE_ID} />);
    expect(await screen.findByRole("heading", { name: "Course not found" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Join the course/ })).toHaveAttribute(
      "href",
      "/courses#join",
    );
  });
});

describe("Lectures", () => {
  it("validates the schedule before sending", async () => {
    const api = setup(<NewLecture courseId={COURSE_ID} />, {
      [`GET /api/v1/courses/${COURSE_ID}`]: () => ({ body: course(STAFF_VIEW) }),
      [`POST /api/v1/courses/${COURSE_ID}/lectures`]: () => ({
        status: 201,
        body: lecture({ viewer: { can_manage: true } }),
      }),
    });
    await userEvent.type(await screen.findByLabelText("Title"), "Vector spaces");
    await userEvent.type(screen.getByLabelText("Starts"), "2030-01-07T09:00");
    await userEvent.type(screen.getByLabelText("Ends"), "2030-01-07T08:00");
    await userEvent.click(screen.getByRole("button", { name: "Create lecture" }));
    expect(await screen.findByText("The end must be after the start.")).toBeInTheDocument();
    expect(api.calls.some((c) => c.method === "POST")).toBe(false);

    await userEvent.clear(screen.getByLabelText("Ends"));
    await userEvent.click(screen.getByRole("button", { name: "Create lecture" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith(`/lectures/${LECTURE_ID}`));
    const sent = api.calls.find((c) => c.method === "POST")?.body as Record<string, unknown>;
    expect(sent.title).toBe("Vector spaces");
    expect(sent.scheduled_end).toBeNull();
    expect(sent.scheduled_start).toBe(new Date(2030, 0, 7, 9, 0).toISOString());
  });

  it("shows staff the lecture link and archive control", async () => {
    setup(<LecturePage lectureId={LECTURE_ID} />, {
      [`GET /api/v1/lectures/${LECTURE_ID}`]: () => ({
        body: lecture({ viewer: { can_manage: true }, invite_token: "tok123" }),
      }),
    });
    expect(await screen.findByText("http://localhost:3000/l/tok123")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Archive" })).toBeInTheDocument();
    expect(await screen.findByText("Français")).toBeInTheDocument();
  });

  it("opens a lecture link for members and refuses others", async () => {
    setup(<LectureLink token="tok123" />, {
      "GET /api/v1/lectures/by-token/tok123": () => ({ body: lecture() }),
    });
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith(`/lectures/${LECTURE_ID}`));
  });

  it("shows not found for a link outside my courses", async () => {
    setup(<LectureLink token="other" />);
    expect(await screen.findByRole("heading", { name: "Course not found" })).toBeInTheDocument();
    expect(router.replace).not.toHaveBeenCalled();
  });
});
