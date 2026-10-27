
import { useState, type FormEvent } from "react";
import { Orbit, Mail, LockKeyhole, UserRound } from "lucide-react";

export type AuthFormData = {
    email: string;
    password: string;
    fullName?: string;
};

type AuthPageProps = {
    onEmailSubmit: (
        data: AuthFormData,
        mode: "login" | "register",
    ) => Promise<void>;
    onGoogleSignIn: () => Promise<void>;
    busy: boolean;
    error: string | null;
};

function AuthPage({
    onEmailSubmit,
    onGoogleSignIn,
    busy,
    error,
}: AuthPageProps) {
    const [mode, setMode] = useState<"login" | "register">("login");
    const [fullName, setFullName] = useState("");
    const [email, setEmail] = useState("");
    const [password, setPassword] = useState("");

    async function handleSubmit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();

        await onEmailSubmit(
            {
                email: email.trim(),
                password,
                ...(mode === "register" ? { fullName: fullName.trim() } : {}),
            },
            mode,
        );
    }

    return (
        <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4 py-10">
            <section className="w-full max-w-md rounded-3xl border border-slate-200 bg-white p-7 shadow-2xl sm:p-9">
                <div className="mb-7 flex items-center gap-3">
                    <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-blue-700 text-white">
                        <Orbit size={27} />
                    </div>
                    <div>
                        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
                            TalentOrbit
                        </h1>
                        <p className="text-sm text-slate-500">
                            Recruit smarter. Hire better.
                        </p>
                    </div>
                </div>

                <h2 className="text-xl font-semibold text-slate-900">
                    {mode === "login" ? "Welcome back" : "Create your HR account"}
                </h2>
                <p className="mt-2 text-sm leading-6 text-slate-500">
                    {mode === "login"
                        ? "Sign in to access your recruitment workspace."
                        : "Register with your work details. New accounts require approval."}
                </p>

                {error && (
                    <div
                        role="alert"
                        className="mt-5 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700"
                    >
                        {error}
                    </div>
                )}

                <form onSubmit={handleSubmit} className="mt-6 space-y-4">
                    {mode === "register" && (
                        <label className="block">
                            <span className="mb-2 block text-sm font-medium text-slate-700">
                                Full name
                            </span>
                            <span className="flex items-center gap-3 rounded-xl border border-slate-200 px-3">
                                <UserRound size={18} className="text-slate-400" />
                                <input
                                    autoComplete="name"
                                    className="w-full py-3 text-sm outline-none"
                                    value={fullName}
                                    onChange={(event) => setFullName(event.target.value)}
                                    placeholder="Your full name"
                                    required
                                    maxLength={150}
                                />
                            </span>
                        </label>
                    )}

                    <label className="block">
                        <span className="mb-2 block text-sm font-medium text-slate-700">
                            Email address
                        </span>
                        <span className="flex items-center gap-3 rounded-xl border border-slate-200 px-3">
                            <Mail size={18} className="text-slate-400" />
                            <input
                                autoComplete="email"
                                type="email"
                                className="w-full py-3 text-sm outline-none"
                                value={email}
                                onChange={(event) => setEmail(event.target.value)}
                                placeholder="you@company.com"
                                required
                            />
                        </span>
                    </label>

                    <label className="block">
                        <span className="mb-2 block text-sm font-medium text-slate-700">
                            Password
                        </span>
                        <span className="flex items-center gap-3 rounded-xl border border-slate-200 px-3">
                            <LockKeyhole size={18} className="text-slate-400" />
                            <input
                                autoComplete={
                                    mode === "login" ? "current-password" : "new-password"
                                }
                                type="password"
                                className="w-full py-3 text-sm outline-none"
                                value={password}
                                onChange={(event) => setPassword(event.target.value)}
                                placeholder="At least 6 characters"
                                minLength={6}
                                required
                            />
                        </span>
                    </label>

                    <button
                        type="submit"
                        disabled={busy}
                        className="w-full rounded-xl bg-blue-700 px-4 py-3 font-semibold text-white transition hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-60"
                    >
                        {busy
                            ? "Please wait..."
                            : mode === "login"
                                ? "Sign in"
                                : "Create account"}
                    </button>
                </form>

                <div className="my-5 flex items-center gap-3">
                    <div className="h-px flex-1 bg-slate-200" />
                    <span className="text-xs text-slate-400">OR</span>
                    <div className="h-px flex-1 bg-slate-200" />
                </div>

                <button
                    type="button"
                    disabled={busy}
                    onClick={() => void onGoogleSignIn()}
                    className="flex w-full items-center justify-center gap-3 rounded-xl border border-slate-200 px-4 py-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
                >
                    <span className="text-base font-bold">G</span>
                    Continue with Google
                </button>

                <p className="mt-6 text-center text-sm text-slate-500">
                    {mode === "login"
                        ? "Don't have an account?"
                        : "Already registered?"}{" "}
                    <button
                        type="button"
                        disabled={busy}
                        onClick={() => setMode(mode === "login" ? "register" : "login")}
                        className="font-semibold text-blue-700 hover:text-blue-900 disabled:opacity-60"
                    >
                        {mode === "login" ? "Create account" : "Sign in"}
                    </button>
                </p>

                <p className="mt-6 text-center text-xs leading-5 text-slate-400">
                    Access is restricted to authorized recruitment staff. Registration
                    does not automatically grant access to the workspace.
                </p>
            </section>
        </main>
    );
}

export default AuthPage;
