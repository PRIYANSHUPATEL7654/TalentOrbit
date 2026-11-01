
import { useEffect, useState } from "react";
import {
  onAuthStateChanged,
  signInWithEmailAndPassword,
  createUserWithEmailAndPassword,
  signInWithPopup,
  signOut,
  updateProfile,
  type User as FirebaseUser,
} from "firebase/auth";
import { LogOut, RefreshCw } from "lucide-react";

import { auth, googleProvider } from "./lib/firebase";
import AuthPage, { type AuthFormData } from "./AuthPage";
import Dashboard from "./Dashboard";

type Profile = {
  id: number;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
};

type ProfileResponse = {
  authenticated: boolean;
  approved: boolean;
  message?: string;
  user: Profile;
};

type AuthStatus =
  | "checking"
  | "signed-out"
  | "loading-profile"
  | "approved"
  | "pending"
  | "error";

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

function getAuthErrorMessage(error: unknown): string {
  const code =
    typeof error === "object" &&
      error !== null &&
      "code" in error &&
      typeof error.code === "string"
      ? error.code
      : "";

  const messages: Record<string, string> = {
    "auth/email-already-in-use":
      "An account already exists for this email. Try signing in instead.",
    "auth/invalid-credential":
      "The email or password is incorrect.",
    "auth/invalid-email":
      "Enter a valid email address.",
    "auth/weak-password":
      "Choose a stronger password with at least 6 characters.",
    "auth/popup-closed-by-user":
      "The Google sign-in window was closed before completing sign-in.",
    "auth/popup-blocked":
      "Your browser blocked the Google sign-in window. Allow pop-ups and try again.",
    "auth/unauthorized-domain":
      "This domain is not authorized in Firebase Authentication. Add localhost in Firebase Console.",
    "auth/operation-not-allowed":
      "This sign-in method is not enabled in Firebase Authentication.",
    "auth/network-request-failed":
      "A network error occurred. Check your internet connection and try again.",
    "auth/too-many-requests":
      "Too many attempts were made. Wait a while before trying again.",
  };

  if (messages[code]) {
    return messages[code];
  }

  if (error instanceof Error && error.message) {
    return error.message;
  }

  return "Authentication failed. Please try again.";
}

function App() {
  const [status, setStatus] = useState<AuthStatus>("checking");
  const [profile, setProfile] = useState<Profile | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [firebaseUser, setFirebaseUser] = useState<FirebaseUser | null>(null);

  async function loadBackendProfile(user: FirebaseUser) {
    setStatus("loading-profile");
    setAuthError(null);

    try {
      const token = await user.getIdToken();

      const response = await fetch(`${API_BASE_URL}/api/v1/auth/me`, {
        method: "GET",
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });

      const result = (await response.json()) as
        | ProfileResponse
        | { detail?: string };

      if (!response.ok) {
        const detail =
          "detail" in result && typeof result.detail === "string"
            ? result.detail
            : `The backend returned HTTP ${response.status}.`;

        throw new Error(detail);
      }

      const data = result as ProfileResponse;
      setProfile(data.user);
      setStatus(data.approved ? "approved" : "pending");
    } catch (error) {
      setAuthError(
        error instanceof Error
          ? `Could not verify your TalentOrbit profile: ${error.message}`
          : "Could not contact the TalentOrbit backend.",
      );
      setStatus("error");
    }
  }

  useEffect(() => {
    const unsubscribe = onAuthStateChanged(auth, async (user) => {
      setFirebaseUser(user);
      setProfile(null);
      setAuthError(null);

      if (!user) {
        setStatus("signed-out");
        return;
      }

      await loadBackendProfile(user);
    });

    return unsubscribe;
  }, []);

  async function handleEmailSubmit(
    data: AuthFormData,
    mode: "login" | "register",
  ) {
    setBusy(true);
    setAuthError(null);

    try {
      if (mode === "login") {
        await signInWithEmailAndPassword(auth, data.email, data.password);
      } else {
        const credential = await createUserWithEmailAndPassword(
          auth,
          data.email,
          data.password,
        );

        if (data.fullName) {
          await updateProfile(credential.user, {
            displayName: data.fullName,
          });
          await credential.user.getIdToken(true);
        }
      }
    } catch (error) {
      setAuthError(getAuthErrorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function handleGoogleSignIn() {
    setBusy(true);
    setAuthError(null);

    try {
      await signInWithPopup(auth, googleProvider);
    } catch (error) {
      setAuthError(getAuthErrorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function handleSignOut() {
    setBusy(true);

    try {
      await signOut(auth);
      setProfile(null);
      setAuthError(null);
      setStatus("signed-out");
    } catch (error) {
      setAuthError(getAuthErrorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  if (status === "checking" || status === "loading-profile") {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4 text-white">
        <div className="text-center">
          <div className="mx-auto mb-4 h-10 w-10 animate-spin rounded-full border-4 border-white/20 border-t-white" />
          <p className="text-sm text-slate-200">
            {status === "checking"
              ? "Checking your session..."
              : "Verifying your TalentOrbit access..."}
          </p>
        </div>
      </main>
    );
  }

  if (status === "signed-out") {
    return (
      <AuthPage
        onEmailSubmit={handleEmailSubmit}
        onGoogleSignIn={handleGoogleSignIn}
        busy={busy}
        error={authError}
      />
    );
  }

  if (status === "error") {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
        <section className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-7 shadow-sm">
          <h1 className="text-xl font-bold text-slate-900">
            Could not verify access
          </h1>
          <p className="mt-3 text-sm leading-6 text-slate-600">
            Firebase sign-in may have succeeded, but the backend profile could
            not be verified. Make sure the TalentOrbit backend is running and
            try again.
          </p>

          {authError && (
            <p role="alert" className="mt-4 rounded-xl bg-red-50 p-3 text-sm text-red-700">
              {authError}
            </p>
          )}

          <div className="mt-6 flex flex-wrap gap-3">
            <button
              type="button"
              onClick={() => {
                if (firebaseUser) {
                  void loadBackendProfile(firebaseUser);
                }
              }}
              disabled={!firebaseUser}
              className="flex items-center gap-2 rounded-xl bg-blue-700 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50"
            >
              <RefreshCw size={16} />
              Retry verification
            </button>

            <button
              type="button"
              onClick={() => void handleSignOut()}
              disabled={busy}
              className="rounded-xl border border-slate-200 px-4 py-3 text-sm font-semibold text-slate-700"
            >
              Sign out
            </button>
          </div>
        </section>
      </main>
    );
  }

  if (status === "pending") {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4 py-10">
        <section className="w-full max-w-lg rounded-3xl bg-white p-8 shadow-2xl">
          <div className="mb-5 flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-100 text-amber-700">
            <RefreshCw size={24} />
          </div>

          <h1 className="text-2xl font-bold text-slate-900">
            Account awaiting approval
          </h1>

          <p className="mt-3 text-sm leading-6 text-slate-600">
            Your identity was authenticated, but your TalentOrbit account has
            not been approved for workspace access yet. An authorized
            administrator must activate your account.
          </p>

          {profile && (
            <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm">
              <p>
                <span className="font-medium">Name:</span> {profile.full_name}
              </p>
              <p className="mt-1">
                <span className="font-medium">Email:</span> {profile.email}
              </p>
              <p className="mt-1">
                <span className="font-medium">Account role:</span> {profile.role}
              </p>
            </div>
          )}

          <button
            type="button"
            onClick={() => void handleSignOut()}
            disabled={busy}
            className="mt-6 flex w-full items-center justify-center gap-2 rounded-xl bg-slate-900 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50"
          >
            <LogOut size={17} />
            Sign out
          </button>
        </section>
      </main>
    );
  }

  return (
    <div>

      <div
        className={`flex items-center justify-between gap-2 border-b border-slate-200 bg-white px-3 py-3 sm:px-8 ${profile?.role === "hr" ? "lg:ml-64" : ""}`}>
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-600 sm:text-sm">
          <span>Signed in as</span>

          <span className="break-all font-semibold text-slate-900">
            {profile?.full_name || profile?.email}
          </span>

          <span className="rounded-full bg-blue-50 px-2 py-1 text-xs font-medium text-blue-700">
            {profile?.role}
          </span>
        </div>

        <button
          type="button"
          onClick={() => void handleSignOut()}
          disabled={busy}
          className="flex shrink-0 items-center gap-2 rounded-lg border border-slate-200 px-2.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50 sm:px-3 sm:text-sm"
        >
          <LogOut size={16} />
          Sign out
        </button>
      </div>


      <Dashboard
        profile={profile}
        firebaseUser={firebaseUser}
      />
    </div>
  );
}

export default App;
