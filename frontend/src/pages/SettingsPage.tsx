/** Account settings page: session overview, logout-all, and permanent account deletion. */

import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, KeyRound, LogOut, Trash2, User as UserIcon } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useNavigate } from "react-router-dom";
import { formatDateTime } from "../i18n/vi";
import {
  ApiError,
  changePassword,
  deleteAccount,
  logoutAllSessions,
} from "../lib/apiClient";
import { useAuth } from "../lib/useAuth";

export function SettingsPage(): ReactNode {
  const { user } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [password, setPassword] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [busyAction, setBusyAction] = useState<
    "logoutAll" | "changePassword" | "delete" | null
  >(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const handleLogoutAll = async (): Promise<void> => {
    setErrorMessage(null);
    setBusyAction("logoutAll");
    try {
      await logoutAllSessions();
      queryClient.clear();
      navigate("/login", { replace: true });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : "Không thể đăng xuất các thiết bị.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeleteAccount = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    if (!password) {
      setErrorMessage("Vui lòng nhập mật khẩu hiện tại để xác nhận xóa tài khoản.");
      return;
    }
    setErrorMessage(null);
    setBusyAction("delete");
    try {
      await deleteAccount(password);
      queryClient.clear();
      navigate("/login", { replace: true });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : "Không thể xóa tài khoản.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleChangePassword = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    if (newPassword !== confirmPassword) {
      setErrorMessage("Mật khẩu xác nhận không khớp.");
      return;
    }
    if (newPassword.length < 12) {
      setErrorMessage("Mật khẩu mới phải có ít nhất 12 ký tự.");
      return;
    }
    setErrorMessage(null);
    setBusyAction("changePassword");
    try {
      await changePassword(currentPassword, newPassword);
      queryClient.clear();
      navigate("/login", { replace: true });
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof ApiError ? err.message : "Không thể đổi mật khẩu.",
      );
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          Cài đặt tài khoản & quyền riêng tư
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Quản lý phiên đăng nhập và quyền xóa dữ liệu vĩnh viễn của bạn.
        </p>
      </div>

      {errorMessage && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
        >
          {errorMessage}
        </div>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <UserIcon className="h-5 w-5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
          <h2 className="text-base font-semibold text-slate-900 dark:text-white">
            Thông tin tài khoản
          </h2>
        </div>

        <dl className="mt-4 space-y-2 text-sm">
          <div className="flex justify-between border-b border-slate-100 pb-2 dark:border-slate-800">
            <dt className="text-slate-600 dark:text-slate-400">Email</dt>
            <dd className="font-semibold text-slate-900 dark:text-white">{user?.email ?? "—"}</dd>
          </div>
          <div className="flex justify-between border-b border-slate-100 pb-2 dark:border-slate-800">
            <dt className="text-slate-600 dark:text-slate-400">Ngày tạo</dt>
            <dd className="font-medium text-slate-900 dark:text-white">
              {formatDateTime(user?.created_at)}
            </dd>
          </div>
        </dl>

        <div className="mt-5">
          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() => void handleLogoutAll()}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" />
            <span>
              {busyAction === "logoutAll"
                ? "Đang thu hồi phiên..."
                : "Đăng xuất trên tất cả thiết bị"}
            </span>
          </button>
        </div>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <KeyRound className="h-5 w-5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
          <h2 className="text-base font-semibold text-slate-900 dark:text-white">
            Đổi mật khẩu
          </h2>
        </div>
        <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
          Sau khi đổi mật khẩu, tất cả phiên đăng nhập hiện có sẽ bị thu hồi.
        </p>

        <form onSubmit={(e) => void handleChangePassword(e)} className="mt-4 space-y-3">
          <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
            Mật khẩu hiện tại
            <input
              type="password"
              autoComplete="current-password"
              required
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
            Mật khẩu mới
            <input
              type="password"
              autoComplete="new-password"
              required
              minLength={12}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
            Xác nhận mật khẩu mới
            <input
              type="password"
              autoComplete="new-password"
              required
              minLength={12}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <button
            type="submit"
            disabled={busyAction !== null}
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <KeyRound className="h-4 w-4" aria-hidden="true" />
            <span>
              {busyAction === "changePassword" ? "Đang đổi mật khẩu..." : "Đổi mật khẩu"}
            </span>
          </button>
        </form>
      </section>

      <section className="rounded-2xl border border-rose-200 bg-white p-6 shadow-xs dark:border-rose-900 dark:bg-slate-900">
        <div className="flex items-center gap-2 text-rose-700 dark:text-rose-400">
          <AlertTriangle className="h-5 w-5" aria-hidden="true" />
          <h2 className="text-base font-semibold">Xóa tài khoản vĩnh viễn</h2>
        </div>
        <p className="mt-2 text-sm text-slate-700 dark:text-slate-300">
          Thao tác này sẽ xóa toàn bộ tệp đã tải lên, báo cáo phân tích, phiên hỏi đáp và không thể
          khôi phục.
        </p>

        <form onSubmit={(e) => void handleDeleteAccount(e)} className="mt-4 space-y-3">
          <div>
            <label
              htmlFor="delete-account-password"
              className="mb-1 block text-xs font-semibold text-slate-700 dark:text-slate-300"
            >
              Nhập mật khẩu hiện tại để xác nhận
            </label>
            <input
              id="delete-account-password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Mật khẩu hiện tại"
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
            />
          </div>

          <button
            type="submit"
            disabled={busyAction !== null}
            className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
          >
            <Trash2 className="h-4 w-4" aria-hidden="true" />
            <span>{busyAction === "delete" ? "Đang xóa tài khoản..." : "Xóa tài khoản"}</span>
          </button>
        </form>
      </section>
    </div>
  );
}
