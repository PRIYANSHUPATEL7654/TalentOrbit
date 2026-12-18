
import { Orbit } from "lucide-react";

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
    <main className="flex min-h-[60vh] items-center justify-center bg-slate-50 px-5 py-12 text-slate-800">
      <section className="max-w-md rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-sm">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-orbit-600 text-white">
          <Orbit size={26} aria-hidden="true" />
        </div>
        <h1 className="mt-4 text-lg font-bold text-slate-900">No workspace for this account</h1>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          TalentOrbit workspaces are available to approved HR users and administrators.
          Candidates receive their assessment and offer links by email and do not need an account.
        </p>
      </section>
    </main>
  );
}

export default Dashboard;
