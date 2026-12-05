"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { useAuth } from "@/lib/auth/session";
import { safeReturnPath } from "@/lib/return-to";
import { useEmailLink } from "@/lib/auth/use-email-link";

import { useSubmit } from "./use-submit";

const MIN_PASSWORD = 10; // same as the API and Supabase Auth

function value(form: FormData, name: string): string {
  const v = form.get(name);
  return typeof v === "string" ? v : "";
}

function bearer(token: string) {
  return { Authorization: `Bearer ${token}` };
}

export function LoginForm() {
  const t = useTranslations("auth.login");
  const te = useTranslations("errors");
  const router = useRouter();
  const { plain, signIn } = useAuth();
  const { pending, error, run } = useSubmit();

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    await run(async () => {
      const { data, error: failure } = await plain.POST("/api/v1/auth/login", {
        body: { email: value(form, "email"), password: value(form, "password") },
      });
      if (!data) return failure ?? {};
      signIn(data);
      router.replace(safeReturnPath(new URLSearchParams(window.location.search).get("next")));
      return undefined;
    });
  }

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
      {error && <Alert tone="error">{te(error)}</Alert>}
      <Field label={t("email")} name="email" type="email" autoComplete="email" required />
      <Field
        label={t("password")}
        name="password"
        type="password"
        autoComplete="current-password"
        required
      />
      <Button type="submit" disabled={pending}>
        {pending ? t("submitting") : t("submit")}
      </Button>
      <div className="flex justify-between text-sm">
        <Link className="underline" href="/forgot-password">
          {t("forgot")}
        </Link>
        <Link className="underline" href="/signup">
          {t("signUp")}
        </Link>
      </div>
    </form>
  );
}

export function SignUpForm() {
  const t = useTranslations("auth.signup");
  const te = useTranslations("errors");
  const router = useRouter();
  const { plain } = useAuth();
  const { pending, error, run } = useSubmit();
  const [passwordError, setPasswordError] = useState<string | null>(null);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = value(form, "password");
    if (password.length < MIN_PASSWORD) {
      setPasswordError(t("passwordTooShort", { min: MIN_PASSWORD }));
      return;
    }
    setPasswordError(null);
    const ok = await run(async () => {
      const { error: failure, response } = await plain.POST("/api/v1/auth/signup", {
        body: { full_name: value(form, "full_name"), email: value(form, "email"), password },
      });
      return response.ok ? undefined : (failure ?? {});
    });
    if (ok) router.push("/verify-email");
  }

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
      {error && <Alert tone="error">{te(error)}</Alert>}
      <Field label={t("fullName")} name="full_name" autoComplete="name" required maxLength={120} />
      <Field label={t("email")} name="email" type="email" autoComplete="email" required />
      <Field
        label={t("password")}
        name="password"
        type="password"
        autoComplete="new-password"
        required
        minLength={MIN_PASSWORD}
        hint={t("passwordHint", { min: MIN_PASSWORD })}
        error={passwordError}
      />
      <Button type="submit" disabled={pending}>
        {pending ? t("submitting") : t("submit")}
      </Button>
      <p className="text-sm">
        {t("haveAccount")}{" "}
        <Link className="underline" href="/login">
          {t("logIn")}
        </Link>
      </p>
    </form>
  );
}

export function ForgotPasswordForm() {
  const t = useTranslations("auth.forgot");
  const te = useTranslations("errors");
  const { plain } = useAuth();
  const { pending, error, run } = useSubmit();
  const [sent, setSent] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const ok = await run(async () => {
      const { error: failure, response } = await plain.POST("/api/v1/auth/password/forgot", {
        body: { email: value(form, "email") },
      });
      return response.ok ? undefined : (failure ?? {});
    });
    setSent(ok);
  }

  if (sent) return <Alert tone="success">{t("sent")}</Alert>;

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
      {error && <Alert tone="error">{te(error)}</Alert>}
      <p className="text-sm text-muted-foreground">{t("intro")}</p>
      <Field label={t("email")} name="email" type="email" autoComplete="email" required />
      <Button type="submit" disabled={pending}>
        {t("submit")}
      </Button>
      <Link className="text-sm underline" href="/login">
        {t("back")}
      </Link>
    </form>
  );
}

function LinkProblem({ messageKey }: { messageKey: "linkInvalid" | "linkExpired" }) {
  const t = useTranslations("auth.link");
  return (
    <div className="flex flex-col gap-4">
      <Alert tone="error">{t(messageKey)}</Alert>
      <Link className="text-sm underline" href="/login">
        {t("toLogin")}
      </Link>
    </div>
  );
}

function Waiting() {
  const t = useTranslations("auth.link");
  return <p role="status">{t("checking")}</p>;
}

/** Landing page of the verification email: start the session and open the dashboard. */
export function EmailCallback() {
  const router = useRouter();
  const { signIn } = useAuth();
  const link = useEmailLink();
  const tokens = link?.hash.kind === "session" ? link.hash.tokens : null;
  const started = useRef(false);

  useEffect(() => {
    if (tokens && !started.current) {
      started.current = true; // signIn changes the session, which re-runs this effect
      signIn(tokens);
      router.replace("/");
    }
  }, [tokens, signIn, router]);

  if (!link || tokens) return <Waiting />;
  return <LinkProblem messageKey={link.hash.kind === "error" ? "linkExpired" : "linkInvalid"} />;
}

export function ResetPasswordForm() {
  const t = useTranslations("auth.reset");
  const te = useTranslations("errors");
  const router = useRouter();
  const { plain, signIn } = useAuth();
  const link = useEmailLink();
  const { pending, error, run } = useSubmit();
  const [passwordError, setPasswordError] = useState<string | null>(null);

  if (!link) return <Waiting />;
  if (link.hash.kind !== "session") {
    return <LinkProblem messageKey={link.hash.kind === "error" ? "linkExpired" : "linkInvalid"} />;
  }
  const tokens = link.hash.tokens;

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const password = value(new FormData(event.currentTarget), "password");
    if (password.length < MIN_PASSWORD) {
      setPasswordError(t("passwordTooShort", { min: MIN_PASSWORD }));
      return;
    }
    setPasswordError(null);
    const ok = await run(async () => {
      const { error: failure, response } = await plain.POST("/api/v1/auth/password/reset", {
        body: { password },
        headers: bearer(tokens.access_token),
      });
      return response.ok ? undefined : (failure ?? {});
    });
    if (ok) {
      signIn(tokens);
      router.replace("/");
    }
  }

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
      {error && <Alert tone="error">{te(error)}</Alert>}
      <Field
        label={t("password")}
        name="password"
        type="password"
        autoComplete="new-password"
        required
        minLength={MIN_PASSWORD}
        hint={t("passwordHint", { min: MIN_PASSWORD })}
        error={passwordError}
      />
      <Button type="submit" disabled={pending}>
        {t("submit")}
      </Button>
    </form>
  );
}

export function AcceptInviteForm() {
  const t = useTranslations("auth.invite");
  const te = useTranslations("errors");
  const router = useRouter();
  const { plain, signIn } = useAuth();
  const link = useEmailLink();
  const { pending, error, run } = useSubmit();
  const [passwordError, setPasswordError] = useState<string | null>(null);

  if (!link) return <Waiting />;
  const invitation = link.query.get("token");
  if (link.hash.kind !== "session" || !invitation) {
    return <LinkProblem messageKey={link.hash.kind === "error" ? "linkExpired" : "linkInvalid"} />;
  }
  const tokens = link.hash.tokens;

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = value(form, "password");
    if (password.length < MIN_PASSWORD) {
      setPasswordError(t("passwordTooShort", { min: MIN_PASSWORD }));
      return;
    }
    setPasswordError(null);
    const ok = await run(async () => {
      const { error: failure, response } = await plain.POST("/api/v1/invitations/accept", {
        body: { token: invitation ?? "", full_name: value(form, "full_name"), password },
        headers: bearer(tokens.access_token),
      });
      return response.ok ? undefined : (failure ?? {});
    });
    if (ok) {
      signIn(tokens);
      router.replace("/");
    }
  }

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
      <p className="text-sm text-muted-foreground">{t("intro")}</p>
      {error && <Alert tone="error">{te(error)}</Alert>}
      <Field label={t("fullName")} name="full_name" autoComplete="name" required maxLength={120} />
      <Field
        label={t("password")}
        name="password"
        type="password"
        autoComplete="new-password"
        required
        minLength={MIN_PASSWORD}
        hint={t("passwordHint", { min: MIN_PASSWORD })}
        error={passwordError}
      />
      <Button type="submit" disabled={pending}>
        {t("submit")}
      </Button>
    </form>
  );
}
