import { useCallback, useEffect, useRef, useState } from "react";
import {
    AlertCircle,
    CheckCircle2,
    Clock3,
    FileText,
    LoaderCircle,
    ShieldCheck,
    XCircle,
} from "lucide-react";

const API_BASE_URL =
    import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

type Question = {
    question: string;
    options: string[];
};

type AssessmentData = {
    status: "created" | "sent" | "started";
    job_title: string;
    question_count: number;
    duration_minutes: number;
    remaining_seconds: number | null;
    questions: Question[];
};

type AssessmentResult = {
    status: string;
    score: number;
    passed: boolean;
    pass_score: number;
    question_count: number;
};

type PageState =
    | "loading"
    | "ready"
    | "active"
    | "submitting"
    | "result"
    | "error"
    | "unavailable";

type Props = {
    token: string;
};

function formatTime(totalSeconds: number): string {
    const minutes = Math.floor(totalSeconds / 60);
    const seconds = totalSeconds % 60;

    return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

function getSavedAnswers(token: string): Record<string, number> {
    try {
        const saved = localStorage.getItem(`talentorbit-assessment-${token}`);
        return saved ? JSON.parse(saved) : {};
    } catch {
        return {};
    }
}

async function readError(response: Response): Promise<string> {
    try {
        const body = await response.json();
        return typeof body.detail === "string"
            ? body.detail
            : `Request failed with HTTP ${response.status}.`;
    } catch {
        return `Request failed with HTTP ${response.status}.`;
    }
}

export default function CandidateAssessment({ token }: Props) {
    const [pageState, setPageState] = useState<PageState>("loading");
    const [assessment, setAssessment] = useState<AssessmentData | null>(null);
    const [answers, setAnswers] = useState<Record<string, number>>(
        () => getSavedAnswers(token),
    );
    const [secondsLeft, setSecondsLeft] = useState(0);
    const [currentQuestion, setCurrentQuestion] = useState(0);
    const [result, setResult] = useState<AssessmentResult | null>(null);
    const [error, setError] = useState("");

    const answersRef = useRef(answers);
    const submissionStarted = useRef(false);

    useEffect(() => {
        answersRef.current = answers;
    }, [answers]);

    const submitAssessment = useCallback(async () => {
        if (submissionStarted.current) return;

        submissionStarted.current = true;
        setPageState("submitting");
        setError("");

        try {
            const response = await fetch(
                `${API_BASE_URL}/api/v1/assessments/${encodeURIComponent(token)}/submit`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ answers: answersRef.current }),
                },
            );

            if (!response.ok) {
                throw new Error(await readError(response));
            }

            const data = (await response.json()) as AssessmentResult;
            setResult(data);
            setPageState("result");

            localStorage.removeItem(`talentorbit-assessment-${token}`);
        } catch (err) {
            submissionStarted.current = false;
            setError(
                err instanceof Error
                    ? err.message
                    : "Could not submit your assessment. Please try again.",
            );
            setPageState("active");
        }
    }, [token]);

    useEffect(() => {
        let cancelled = false;

        async function loadAssessment() {
            try {
                const response = await fetch(
                    `${API_BASE_URL}/api/v1/assessments/${encodeURIComponent(token)}`,
                );

                if (!response.ok) {
                    if (response.status === 409 || response.status === 404) {
                        throw new Error(await readError(response));
                    }
                    throw new Error(await readError(response));
                }

                const data = (await response.json()) as AssessmentData;

                if (cancelled) return;

                setAssessment(data);

                if (data.status === "started") {
                    setSecondsLeft(data.remaining_seconds ?? 0);
                    setPageState("active");
                } else {
                    setPageState("ready");
                }
            } catch (err) {
                if (cancelled) return;

                setError(
                    err instanceof Error
                        ? err.message
                        : "Unable to load this assessment.",
                );
                setPageState("unavailable");
            }
        }

        void loadAssessment();

        return () => {
            cancelled = true;
        };
    }, [token]);

    useEffect(() => {
        if (pageState !== "active") return;

        if (secondsLeft <= 0) {
            void submitAssessment();
            return;
        }

        const timer = window.setInterval(() => {
            setSecondsLeft((previous) => Math.max(0, previous - 1));
        }, 1000);

        return () => window.clearInterval(timer);
    }, [pageState, secondsLeft, submitAssessment]);

    useEffect(() => {
        if (pageState === "active") {
            localStorage.setItem(
                `talentorbit-assessment-${token}`,
                JSON.stringify(answers),
            );
        }
    }, [answers, pageState, token]);

    async function startAssessment() {
        setError("");

        try {
            const response = await fetch(
                `${API_BASE_URL}/api/v1/assessments/${encodeURIComponent(token)}/start`,
                { method: "POST" },
            );

            if (!response.ok) {
                throw new Error(await readError(response));
            }

            const data = await response.json();

            setSecondsLeft(data.remaining_seconds);
            setPageState("active");
        } catch (err) {
            setError(
                err instanceof Error
                    ? err.message
                    : "Could not start the assessment.",
            );
        }
    }

    function selectAnswer(questionIndex: number, optionIndex: number) {
        setAnswers((previous) => ({
            ...previous,
            [String(questionIndex)]: optionIndex,
        }));
    }

    const questions = assessment?.questions ?? [];
    const answeredCount = Object.keys(answers).filter(
        (key) =>
            Number(key) >= 0 &&
            Number(key) < questions.length &&
            Number.isInteger(answers[key]),
    ).length;

    const isLastQuestion = currentQuestion === questions.length - 1;

    return (
        <main className="min-h-screen bg-slate-50 px-4 py-6 sm:px-6 sm:py-10">
            <div className="mx-auto max-w-4xl">
                <header className="mb-8 flex items-center justify-between gap-3">
                    <div>
                        <p className="text-xl font-bold tracking-tight text-slate-900">
                            TalentOrbit
                        </p>
                        <p className="text-xs text-slate-500">
                            Candidate assessment portal
                        </p>
                    </div>

                    <div className="flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-600">
                        <ShieldCheck size={16} className="text-emerald-600" />
                        Secure assessment
                    </div>
                </header>

                {pageState === "loading" && (
                    <section className="rounded-2xl border border-slate-200 bg-white p-10 text-center shadow-sm">
                        <LoaderCircle className="mx-auto mb-4 animate-spin text-blue-700" size={32} />
                        <h1 className="text-lg font-semibold text-slate-900">
                            Loading your assessment
                        </h1>
                        <p className="mt-2 text-sm text-slate-500">
                            Please wait while we verify your assessment link.
                        </p>
                    </section>
                )}

                {pageState === "ready" && assessment && (
                    <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-9">
                        <div className="mb-6 flex h-14 w-14 items-center justify-center rounded-2xl bg-blue-50 text-blue-700">
                            <FileText size={28} />
                        </div>

                        <p className="text-sm font-semibold uppercase tracking-wider text-blue-700">
                            Assessment invitation
                        </p>

                        <h1 className="mt-2 text-2xl font-bold text-slate-900 sm:text-3xl">
                            {assessment.job_title}
                        </h1>

                        <p className="mt-3 max-w-2xl text-sm leading-6 text-slate-600">
                            You have been invited to complete the assessment for this
                            position. Read the instructions carefully before starting.
                        </p>

                        <div className="mt-8 grid gap-4 sm:grid-cols-3">
                            <div className="rounded-xl bg-slate-50 p-4">
                                <FileText size={20} className="text-blue-700" />
                                <p className="mt-3 text-2xl font-bold text-slate-900">
                                    {assessment.question_count}
                                </p>
                                <p className="text-sm text-slate-500">Questions</p>
                            </div>

                            <div className="rounded-xl bg-slate-50 p-4">
                                <Clock3 size={20} className="text-blue-700" />
                                <p className="mt-3 text-2xl font-bold text-slate-900">
                                    {assessment.duration_minutes}
                                </p>
                                <p className="text-sm text-slate-500">Minutes</p>
                            </div>

                            <div className="rounded-xl bg-slate-50 p-4">
                                <ShieldCheck size={20} className="text-blue-700" />
                                <p className="mt-3 text-lg font-bold text-slate-900">
                                    Auto-submit
                                </p>
                                <p className="text-sm text-slate-500">When time expires</p>
                            </div>
                        </div>

                        <div className="mt-8 rounded-xl border border-amber-200 bg-amber-50 p-4">
                            <h2 className="font-semibold text-amber-900">
                                Important instructions
                            </h2>
                            <ul className="mt-3 list-inside list-disc space-y-2 text-sm leading-6 text-amber-900">
                                <li>The timer starts when you select Start assessment.</li>
                                <li>Your answers are saved in this browser while you work.</li>
                                <li>You can move between questions before submitting.</li>
                                <li>The assessment is submitted automatically when time expires.</li>
                                <li>Once submitted, you cannot attempt the assessment again.</li>
                            </ul>
                        </div>

                        {error && (
                            <p role="alert" className="mt-5 text-sm text-red-600">
                                {error}
                            </p>
                        )}

                        <button
                            type="button"
                            onClick={() => void startAssessment()}
                            className="mt-8 w-full rounded-xl bg-blue-700 px-5 py-3.5 text-sm font-semibold text-white transition hover:bg-blue-800"
                        >
                            Start assessment
                        </button>
                    </section>
                )}

                {pageState === "active" && assessment && questions.length > 0 && (
                    <section>
                        <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                            <div>
                                <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
                                    Assessment
                                </p>
                                <h1 className="mt-1 font-bold text-slate-900">
                                    {assessment.job_title}
                                </h1>
                            </div>

                            <div
                                className={`flex items-center gap-2 rounded-xl px-4 py-2 font-mono text-lg font-bold ${secondsLeft <= 300
                                    ? "bg-red-50 text-red-700"
                                    : "bg-blue-50 text-blue-700"
                                    }`}
                                aria-live="off"
                            >
                                <Clock3 size={19} />
                                {formatTime(secondsLeft)}
                            </div>
                        </div>

                        <div className="mb-5 flex items-center justify-between text-sm text-slate-600">
                            <span>
                                Question {currentQuestion + 1} of {questions.length}
                            </span>
                            <span>
                                {answeredCount} of {questions.length} answered
                            </span>
                        </div>

                        <div className="mb-6 h-2 overflow-hidden rounded-full bg-slate-200">
                            <div
                                className="h-full rounded-full bg-blue-700 transition-all"
                                style={{
                                    width: `${((currentQuestion + 1) / questions.length) * 100}%`,
                                }}
                            />
                        </div>

                        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-8">
                            <p className="text-xs font-semibold uppercase tracking-wider text-blue-700">
                                Question {currentQuestion + 1}
                            </p>

                            <h2 className="mt-3 text-lg font-semibold leading-7 text-slate-900 sm:text-xl">
                                {questions[currentQuestion].question}
                            </h2>

                            <div className="mt-7 space-y-3">
                                {questions[currentQuestion].options.map((option, index) => {
                                    const selected = answers[String(currentQuestion)] === index;

                                    return (
                                        <button
                                            key={index}
                                            type="button"
                                            onClick={() => selectAnswer(currentQuestion, index)}
                                            aria-pressed={selected}
                                            className={`flex w-full items-start gap-3 rounded-xl border p-4 text-left text-sm transition ${selected
                                                ? "border-blue-600 bg-blue-50 text-blue-900"
                                                : "border-slate-200 bg-white text-slate-700 hover:border-blue-300 hover:bg-slate-50"
                                                }`}
                                        >
                                            <span
                                                className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs font-semibold ${selected
                                                    ? "border-blue-600 bg-blue-600 text-white"
                                                    : "border-slate-300 text-slate-600"
                                                    }`}
                                            >
                                                {String.fromCharCode(65 + index)}
                                            </span>
                                            <span className="pt-1 leading-5">{option}</span>
                                        </button>
                                    );
                                })}
                            </div>
                        </div>

                        <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
                            <button
                                type="button"
                                disabled={currentQuestion === 0}
                                onClick={() => setCurrentQuestion((value) => value - 1)}
                                className="rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
                            >
                                Previous
                            </button>

                            {isLastQuestion ? (
                                <button
                                    type="button"
                                    onClick={() => {
                                        if (
                                            window.confirm(
                                                `Submit your assessment? You answered ${answeredCount} of ${questions.length} questions.`,
                                            )
                                        ) {
                                            void submitAssessment();
                                        }
                                    }}
                                    className="rounded-xl bg-emerald-700 px-5 py-3 text-sm font-semibold text-white hover:bg-emerald-800"
                                >
                                    Submit assessment
                                </button>
                            ) : (
                                <button
                                    type="button"
                                    onClick={() => setCurrentQuestion((value) => value + 1)}
                                    className="rounded-xl bg-blue-700 px-5 py-3 text-sm font-semibold text-white hover:bg-blue-800"
                                >
                                    Next question
                                </button>
                            )}
                        </div>

                        {error && (
                            <div role="alert" className="mt-4 rounded-xl bg-red-50 p-4 text-sm text-red-700">
                                {error}
                            </div>
                        )}
                    </section>
                )}

                {pageState === "submitting" && (
                    <section className="rounded-2xl border border-slate-200 bg-white p-10 text-center shadow-sm">
                        <LoaderCircle className="mx-auto mb-4 animate-spin text-blue-700" size={32} />
                        <h1 className="text-lg font-semibold text-slate-900">
                            Submitting your assessment
                        </h1>
                        <p className="mt-2 text-sm text-slate-500">
                            Please keep this page open while we record your answers.
                        </p>
                    </section>
                )}

                {pageState === "result" && result && (
                    <section className="rounded-2xl border border-slate-200 bg-white p-7 text-center shadow-sm sm:p-10">
                        {result.passed ? (
                            <CheckCircle2 className="mx-auto text-emerald-600" size={56} />
                        ) : (
                            <XCircle className="mx-auto text-red-600" size={56} />
                        )}

                        <p className="mt-5 text-sm font-semibold uppercase tracking-wider text-slate-500">
                            Assessment submitted
                        </p>

                        <h1 className="mt-2 text-2xl font-bold text-slate-900">
                            {result.passed ? "Congratulations!" : "Assessment completed"}
                        </h1>

                        <p className="mt-2 text-sm text-slate-600">
                            {result.passed
                                ? "You have achieved the required assessment score."
                                : "Thank you for completing the assessment."}
                        </p>

                        <div className="mx-auto mt-8 max-w-sm rounded-2xl bg-slate-50 p-6">
                            <p className="text-sm text-slate-500">Your score</p>
                            <p className="mt-2 text-5xl font-bold tabular-nums text-slate-900">
                                {result.score}%
                            </p>
                            <p className="mt-3 text-sm text-slate-600">
                                Required passing score: {result.pass_score}%
                            </p>
                            <p className="mt-1 text-sm text-slate-600">
                                Questions: {result.question_count}
                            </p>
                        </div>

                        <p className="mt-7 text-sm text-slate-500">
                            Your result has been recorded. You may close this page.
                        </p>
                    </section>
                )}

                {pageState === "unavailable" && (
                    <section className="rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-sm">
                        <AlertCircle className="mx-auto text-amber-600" size={42} />
                        <h1 className="mt-4 text-xl font-bold text-slate-900">
                            Assessment unavailable
                        </h1>
                        <p role="alert" className="mt-3 text-sm leading-6 text-slate-600">
                            {error || "This assessment link is invalid or no longer available."}
                        </p>
                        <p className="mt-5 text-sm text-slate-500">
                            If you believe this is a mistake, please contact the recruitment
                            team.
                        </p>
                    </section>
                )}
            </div>
        </main>
    );
}
