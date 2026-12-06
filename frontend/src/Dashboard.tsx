
import {
  Activity,
  ArrowUpRight,
  BriefcaseBusiness,
  CalendarDays,
  CheckCircle2,
  CircleUserRound,
  Clock3,
  Orbit,
  Users,
} from "lucide-react";

import type { User as FirebaseUser } from "firebase/auth";
import AdminUsers from "./components/AdminUsers";
import RecruitmentWorkspace from "./components/RecruitmentWorkspace";

type DashboardProfile = {
  id: number;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
};

type DashboardProps = {
  profile: DashboardProfile | null;
  firebaseUser: FirebaseUser | null;
};

const metrics = [
  {
    label: "Active job openings",
    value: "12",
    note: "Illustrative development data",
    icon: BriefcaseBusiness,
  },
  {
    label: "Candidates in pipeline",
    value: "248",
    note: "Illustrative development data",
    icon: Users,
  },
  {
    label: "Interviews scheduled",
    value: "18",
    note: "Illustrative development data",
    icon: CalendarDays,
  },
  {
    label: "Pending HR actions",
    value: "07",
    note: "Illustrative development data",
    icon: Clock3,
  },
];

const stages = [
  { label: "Resume review", count: 86, width: "78%" },
  { label: "Assessment", count: 54, width: "55%" },
  { label: "Interview", count: 32, width: "36%" },
  { label: "Offer", count: 14, width: "20%" },
];

function Dashboard({ profile, firebaseUser }: DashboardProps) {
  if (profile?.role === "hr" && firebaseUser) {
    return <RecruitmentWorkspace firebaseUser={firebaseUser} />;
  }

  if (profile?.role === "admin") {
    return (
      <div className="min-h-screen bg-slate-50 text-slate-800">
        <header className="border-b border-slate-200 bg-white px-5 py-6 sm:px-8">
          <div className="mx-auto flex max-w-7xl items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-orbit-600 text-white">
              <Orbit size={25} />
            </div>
            <div>
              <h1 className="text-xl font-bold text-slate-900">
                TalentOrbit Admin
              </h1>
              <p className="text-sm text-slate-500">
                HR account administration
              </p>
            </div>
          </div>
        </header>

        <main className="mx-auto max-w-7xl space-y-7 px-5 py-8 sm:px-8">
          <section>
            <p className="text-sm font-medium text-orbit-700">
              ADMINISTRATION
            </p>
            <h2 className="mt-2 text-2xl font-bold text-slate-900 sm:text-3xl">
              HR account management
            </h2>
            <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">
              Review HR registrations and control access to the TalentOrbit
              recruitment workspace.
            </p>
          </section>

          {firebaseUser ? (
            <AdminUsers firebaseUser={firebaseUser} />
          ) : (
            <p className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
              Unable to verify the administrator session.
            </p>
          )}

          <footer className="border-t border-slate-200 pt-5 text-xs text-slate-400">
            TalentOrbit · Administrator workspace
          </footer>
        </main>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-800">
      <aside className="fixed inset-y-0 left-0 hidden w-64 border-r border-slate-200 bg-white lg:flex lg:flex-col">
        <div className="flex h-20 items-center gap-3 border-b border-slate-100 px-6">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-orbit-600 text-white">
            <Orbit size={24} />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900">
              TalentOrbit
            </h1>
            <p className="text-xs text-slate-500">
              Recruitment workspace
            </p>
          </div>
        </div>

        <nav className="flex-1 space-y-2 px-4 py-6">
          <p className="mb-3 px-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
            Workspace
          </p>
          <a
            href="#overview"
            className="flex items-center gap-3 rounded-xl bg-orbit-50 px-3 py-3 font-medium text-orbit-700"
          >
            <Activity size={19} />
            Dashboard
          </a>
          <div className="flex items-center gap-3 rounded-xl px-3 py-3 text-slate-500">
            <BriefcaseBusiness size={19} />
            Jobs
          </div>
          <div className="flex items-center gap-3 rounded-xl px-3 py-3 text-slate-500">
            <Users size={19} />
            Candidates
          </div>
          <div className="flex items-center gap-3 rounded-xl px-3 py-3 text-slate-500">
            <CalendarDays size={19} />
            Assessments
          </div>
          <div className="flex items-center gap-3 rounded-xl px-3 py-3 text-slate-500">
            <CheckCircle2 size={19} />
            Offers & joining
          </div>
        </nav>

        <div className="border-t border-slate-100 p-5">
          <div className="rounded-xl bg-slate-50 p-4">
            <p className="text-sm font-semibold text-slate-700">
              Talent Intelligence
            </p>
            <p className="mt-1 text-xs leading-5 text-slate-500">
              AI-assisted insights for informed recruitment decisions.
            </p>
          </div>
        </div>
      </aside>

      {/* Mobile navigation */}
      <nav className="fixed bottom-0 left-0 right-0 z-40 border-t border-slate-200 bg-white px-3 py-2 lg:hidden">
        <a
          href="#overview"
          className="flex flex-col items-center justify-center gap-1 rounded-lg bg-orbit-50 px-4 py-2 text-orbit-700"
        >
          <Activity size={21} />
          <span className="text-xs font-semibold">Dashboard</span>
        </a>
      </nav>


      <main className="pb-20 lg:pb-0 lg:pl-64" id="overview">
        <header className="flex min-h-20 items-center justify-between border-b border-slate-200 bg-white px-5 sm:px-8">
          <div>
            <p className="text-sm text-slate-500">Recruitment workspace</p>
            <h2 className="text-lg font-semibold text-slate-900">
              Overview
            </h2>
          </div>
          <div className="flex items-center gap-3">
            <div className="hidden text-right sm:block">
              <p className="text-sm font-semibold">HR Administrator</p>
              <p className="text-xs text-slate-500">Development preview</p>
            </div>
            <div className="flex h-10 w-10 items-center justify-center rounded-full bg-orbit-50 text-orbit-700">
              <CircleUserRound size={23} />
            </div>
          </div>
        </header>

        <div className="mx-auto max-w-7xl space-y-8 p-5 sm:p-8">
          {profile?.role === "admin" && firebaseUser && (
            <AdminUsers firebaseUser={firebaseUser} />
          )}
          <section className="overflow-hidden rounded-2xl bg-gradient-to-r from-slate-950 via-blue-950 to-orbit-700 p-7 text-white sm:p-10">
            <div className="max-w-2xl">
              <p className="text-sm font-medium text-blue-200">
                RECRUIT SMARTER. HIRE BETTER.
              </p>
              <h3 className="mt-3 text-3xl font-bold tracking-tight sm:text-4xl">
                Your recruitment journey, in one place.
              </h3>
              <p className="mt-4 max-w-xl text-sm leading-6 text-blue-100 sm:text-base">
                Manage openings, track candidates and bring structure
                to every stage of recruitment with TalentOrbit.
              </p>
              <div className="mt-6 inline-flex items-center gap-2 rounded-lg bg-white/10 px-4 py-2 text-sm">
                <Activity size={17} />
                Foundation setup in progress
              </div>
            </div>
          </section>

          <section>
            <div className="mb-4">
              <h3 className="text-lg font-semibold text-slate-900">
                Recruitment snapshot
              </h3>
              <p className="mt-1 text-sm text-slate-500">
                Illustrative figures for the initial UI preview.
              </p>
            </div>

            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {metrics.map((metric) => {
                const Icon = metric.icon;

                return (
                  <article
                    key={metric.label}
                    className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"
                  >
                    <div className="flex items-center justify-between">
                      <div className="rounded-xl bg-orbit-50 p-3 text-orbit-600">
                        <Icon size={21} />
                      </div>
                      <ArrowUpRight
                        size={18}
                        className="text-slate-400"
                      />
                    </div>
                    <p className="mt-5 text-sm text-slate-500">
                      {metric.label}
                    </p>
                    <p className="mt-1 text-3xl font-bold tracking-tight text-slate-900">
                      {metric.value}
                    </p>
                    <p className="mt-2 text-xs text-slate-400">
                      {metric.note}
                    </p>
                  </article>
                );
              })}
            </div>
          </section>

          <section className="grid gap-6 xl:grid-cols-2">
            <article className="rounded-2xl border border-slate-200 bg-white p-6">
              <div className="mb-6">
                <h3 className="font-semibold text-slate-900">
                  Recruitment pipeline
                </h3>
                <p className="mt-1 text-sm text-slate-500">
                  Illustrative stage distribution.
                </p>
              </div>

              <div className="space-y-5">
                {stages.map((stage) => (
                  <div key={stage.label}>
                    <div className="mb-2 flex justify-between text-sm">
                      <span className="text-slate-600">{stage.label}</span>
                      <span className="font-semibold text-slate-900">
                        {stage.count}
                      </span>
                    </div>
                    <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full bg-orbit-500"
                        style={{ width: stage.width }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            </article>

            <article className="rounded-2xl border border-slate-200 bg-white p-6">
              <div className="mb-5">
                <h3 className="font-semibold text-slate-900">
                  System readiness
                </h3>
                <p className="mt-1 text-sm text-slate-500">
                  Initial development milestones.
                </p>
              </div>

              <div className="space-y-4">
                {[
                  ["Frontend foundation", "UI preview"],
                  ["Backend API", "Initial setup"],
                  ["Database", "Pending setup"],
                  ["Authentication", "Pending setup"],
                ].map(([name, status]) => (
                  <div
                    key={name}
                    className="flex items-center justify-between gap-3 rounded-xl border border-slate-100 p-4"
                  >
                    <span className="text-sm font-medium">{name}</span>
                    <span className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-600">
                      {status}
                    </span>
                  </div>
                ))}
              </div>
            </article>
          </section>

          <footer className="flex flex-col gap-2 border-t border-slate-200 py-5 text-xs text-slate-400 sm:flex-row sm:justify-between">
            <span>TalentOrbit · Recruitment workspace</span>
            <span>Development preview · Not production-ready</span>
          </footer>
        </div>
      </main>
    </div>
  );
}

export default Dashboard;
