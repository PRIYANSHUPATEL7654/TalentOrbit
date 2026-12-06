
import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, RefreshCw, ShieldAlert, UserRoundX, Users } from "lucide-react";
import type { User as FirebaseUser } from "firebase/auth";

const API_BASE_URL =
    import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

type HRUser = {
    id: number;
    email: string;
    full_name: string;
    role: string;
    is_active: boolean;
    created_at: string;
};

type AdminUsersProps = {
    firebaseUser: FirebaseUser;
};

export default function AdminUsers({ firebaseUser }: AdminUsersProps) {
    const [users, setUsers] = useState<HRUser[]>([]);
    const [loading, setLoading] = useState(true);
    const [busyUserId, setBusyUserId] = useState<number | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [notice, setNotice] = useState<string | null>(null);

    const loadUsers = useCallback(async () => {
        try {
            const token = await firebaseUser.getIdToken();
            setLoading(true);
            setError(null);

            const response = await fetch(`${API_BASE_URL}/api/v1/admin/users`, {
                headers: { Authorization: `Bearer ${token}` },
            });

            const result: unknown = await response.json();

            if (!response.ok) {
                const detail =
                    typeof result === "object" &&
                        result !== null &&
                        "detail" in result &&
                        typeof result.detail === "string"
                        ? result.detail
                        : `Request failed with HTTP ${response.status}.`;

                throw new Error(detail);
            }

            if (!Array.isArray(result)) {
                throw new Error("The server returned an unexpected user-list format.");
            }

            setUsers(result as HRUser[]);
        } catch (err) {
            setError(
                err instanceof Error ? err.message : "Could not load HR accounts.",
            );
        } finally {
            setLoading(false);
        }
    }, [firebaseUser]);

    useEffect(() => {
        const timer = window.setTimeout(() => {
            void loadUsers();
        }, 0);

        return () => window.clearTimeout(timer);
    }, [loadUsers]);

    async function updateUser(userId: number, action: "approve" | "deactivate") {
        setBusyUserId(userId);
        setError(null);
        setNotice(null);

        try {
            const token = await firebaseUser.getIdToken();

            const response = await fetch(
                `${API_BASE_URL}/api/v1/admin/users/${userId}/${action}`,
                {
                    method: "PATCH",
                    headers: { Authorization: `Bearer ${token}` },
                },
            );

            const result: unknown = await response.json();

            if (!response.ok) {
                const detail =
                    typeof result === "object" &&
                        result !== null &&
                        "detail" in result &&
                        typeof result.detail === "string"
                        ? result.detail
                        : `Request failed with HTTP ${response.status}.`;

                throw new Error(detail);
            }

            const message =
                typeof result === "object" &&
                    result !== null &&
                    "message" in result &&
                    typeof result.message === "string"
                    ? result.message
                    : "Account updated.";

            setNotice(message);
            await loadUsers();
        } catch (err) {
            setError(
                err instanceof Error ? err.message : "Could not update the account.",
            );
        } finally {
            setBusyUserId(null);
        }
    }

    return (
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
            <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                    <div className="flex items-center gap-2">
                        <Users size={21} className="text-orbit-600" />
                        <h2 className="text-lg font-semibold text-slate-900">
                            HR account management
                        </h2>
                    </div>
                    <p className="mt-1 text-sm text-slate-500">
                        Review registrations and manage workspace access.
                    </p>
                </div>

                <button
                    type="button"
                    onClick={() => void loadUsers()}
                    disabled={loading}
                    className="inline-flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm font-medium hover:bg-slate-50 disabled:opacity-50"
                >
                    <RefreshCw size={15} className={loading ? "animate-spin" : ""} />
                    Refresh
                </button>
            </div>

            {error && (
                <div
                    role="alert"
                    className="mt-5 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700"
                >
                    <ShieldAlert size={18} className="mt-0.5 shrink-0" />
                    <div>
                        <p className="font-semibold">Could not complete the request</p>
                        <p className="mt-1">{error}</p>
                        {error.includes("403") || error.toLowerCase().includes("admin") ? (
                            <p className="mt-1">
                                Confirm that your signed-in account has the admin role.
                            </p>
                        ) : null}
                    </div>
                </div>
            )}

            {notice && (
                <p
                    role="status"
                    className="mt-5 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800"
                >
                    {notice}
                </p>
            )}

            {loading ? (
                <div className="flex items-center gap-2 py-10 text-sm text-slate-500">
                    <RefreshCw size={17} className="animate-spin" />
                    Loading HR accounts...
                </div>
            ) : users.length === 0 ? (
                <p className="py-10 text-center text-sm text-slate-500">
                    No HR accounts found.
                </p>
            ) : (
                <div className="mt-5 overflow-x-auto">
                    <table className="w-full min-w-[650px] text-left text-sm">
                        <thead>
                            <tr className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
                                <th className="px-3 py-3 font-semibold">HR account</th>
                                <th className="px-3 py-3 font-semibold">Registered</th>
                                <th className="px-3 py-3 font-semibold">Status</th>
                                <th className="px-3 py-3 text-right font-semibold">Action</th>
                            </tr>
                        </thead>
                        <tbody>
                            {users.map((user) => (
                                <tr key={user.id} className="border-b border-slate-100 last:border-0">
                                    <td className="px-3 py-4">
                                        <p className="font-medium text-slate-900">
                                            {user.full_name || "Unnamed user"}
                                        </p>
                                        <p className="mt-1 text-xs text-slate-500">{user.email}</p>
                                    </td>
                                    <td className="px-3 py-4 text-slate-600">
                                        {user.created_at
                                            ? new Date(user.created_at).toLocaleDateString()
                                            : "—"}
                                    </td>
                                    <td className="px-3 py-4">
                                        <span
                                            className={`inline-flex rounded-full px-2.5 py-1 text-xs font-medium ${user.is_active
                                                    ? "bg-emerald-50 text-emerald-700"
                                                    : "bg-amber-50 text-amber-700"
                                                }`}
                                        >
                                            {user.is_active ? "Active" : "Pending / inactive"}
                                        </span>
                                    </td>
                                    <td className="px-3 py-4 text-right">
                                        {user.is_active ? (
                                            <button
                                                type="button"
                                                onClick={() => {
                                                    if (
                                                        window.confirm(
                                                            `Deactivate ${user.email}? They will lose workspace access.`,
                                                        )
                                                    ) {
                                                        void updateUser(user.id, "deactivate");
                                                    }
                                                }}
                                                disabled={busyUserId !== null}
                                                className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 px-3 py-2 text-xs font-semibold text-red-700 hover:bg-red-50 disabled:opacity-50"
                                            >
                                                <UserRoundX size={14} />
                                                Deactivate
                                            </button>
                                        ) : (
                                            <button
                                                type="button"
                                                onClick={() => void updateUser(user.id, "approve")}
                                                disabled={busyUserId !== null}
                                                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                                            >
                                                <CheckCircle2 size={14} />
                                                {busyUserId === user.id ? "Updating..." : "Approve"}
                                            </button>
                                        )}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}

            <p className="mt-4 text-xs leading-5 text-slate-400">
                Only HR accounts are listed. Administrator accounts cannot be changed
                through these HR management actions.
            </p>
        </section>
    );
}
