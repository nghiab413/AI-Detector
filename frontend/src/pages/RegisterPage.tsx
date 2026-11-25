/** Registration page with password policy checklist and uniform anti-enumeration notice. */

import { CheckCircle2, Circle, Lock, Mail, UserPlus } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { ApiError, registerUser } from "../lib/apiClient";
import { useAuth } from "../lib/useAuth";

const COMMON_PASSWORDS = new Set([
  "password1234",
  "123456789012",
  "qwertyuiop12",
  "administrator",
  "iloveyou1234",
]);

function checkPasswordRules(password: string, confirm: string): {
  minLen: boolean;
  notCommon: boolean;
  hasVariety: boolean;
  matches: boolean;
} {
  const lower = password.toLowerCase();
  return {
    minLen: password.length >= 12 && password.length <= 128,
    notCommon: password.length > 0 && !COMMON_PASSWORDS.has(lower) && new Set(lower).size > 2,
    hasVariety: /[A-Za-z]/.test(password) && /\d/.test(password),
    matches: password.length > 0 && password === confirm,
  };
}

export function RegisterPage(): ReactNode {
  const { isAuthenticated } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [acceptedMessage, setAcceptedMessage] = useState<string | null>(null);

  if (isAuthenticated) {
    return <Navigate to="/dashboard" replace />;
  }

  const rules = checkPasswordRules(password, confirmPassword);

  const handleSubmit = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    const trimmedEmail = email.trim();
    if (!trimmedEmail || !trimmedEmail.includes("@")) {
      setErrorMessage("Vui lòng nhập địa chỉ email hợp lệ.");
      return;
    }
    if (!rules.minLen) {
      setErrorMessage("Mật khẩu phải dài từ 12 đến 128 ký tự.");
      return;
    }
    if (!rules.notCommon) {
      setErrorMessage("Mật khẩu quá đơn giản hoặc quá phổ biến, vui lòng chọn mật khẩu mạnh hơn.");
      return;
    }
    if (!rules.matches) {
      setErrorMessage("Mật khẩu xác nhận không khớp.");
      return;
    }

    setErrorMessage(null);
    setSubmitting(true);
    try {
      const resp = await registerUser(trimmedEmail, password);
      setAcceptedMessage(resp.message);
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        const detailMsg = err.details[0]?.message;
        setErrorMessage(detailMsg || err.message);
      } else {
        setErrorMessage("Không thể kết nối tới máy chủ. Vui lòng thử lại.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const ruleItems = [
    { ok: rules.minLen, label: "Độ dài từ 12 đến 128 ký tự" },
    { ok: rules.notCommon, label: "Không trùng mật khẩu phổ biến hoặc lặp một vài ký tự" },
    { ok: rules.hasVariety, label: "Khuyến nghị kết hợp chữ cái, chữ số và ký tự đặc biệt" },
    { ok: rules.matches, label: "Mật khẩu xác nhận trùng khớp" },
  ];

  return (
    <div className="mx-auto flex max-w-md flex-col justify-center py-8">
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8 dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-6 text-center">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Tạo tài khoản mới
          </h1>
          <p className="mt-1.5 text-sm text-slate-600 dark:text-slate-400">
            Mỗi người dùng có không gian lưu trữ và kết quả phân tích riêng biệt.
          </p>
        </div>

        {acceptedMessage ? (
          <div
            role="status"
            className="space-y-4 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-950 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-100"
          >
            <p className="font-medium">{acceptedMessage}</p>
            <Link
              to="/login"
              className="inline-flex w-full items-center justify-center rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
            >
              Chuyển đến trang đăng nhập
            </Link>
          </div>
        ) : (
          <>
            {errorMessage && (
              <div
                role="alert"
                className="mb-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
              >
                {errorMessage}
              </div>
            )}

            <form onSubmit={(e) => void handleSubmit(e)} noValidate className="space-y-4">
              <div>
                <label
                  htmlFor="register-email"
                  className="mb-1.5 block text-sm font-medium text-slate-800 dark:text-slate-200"
                >
                  Email
                </label>
                <div className="relative">
                  <Mail
                    className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
                    aria-hidden="true"
                  />
                  <input
                    id="register-email"
                    name="email"
                    type="email"
                    autoComplete="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="ban@example.com"
                    className="w-full rounded-xl border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                  />
                </div>
              </div>

              <div>
                <label
                  htmlFor="register-password"
                  className="mb-1.5 block text-sm font-medium text-slate-800 dark:text-slate-200"
                >
                  Mật khẩu (tối thiểu 12 ký tự)
                </label>
                <div className="relative">
                  <Lock
                    className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
                    aria-hidden="true"
                  />
                  <input
                    id="register-password"
                    name="password"
                    type="password"
                    autoComplete="new-password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Nhập mật khẩu mạnh..."
                    className="w-full rounded-xl border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                  />
                </div>
              </div>

              <div>
                <label
                  htmlFor="register-confirm"
                  className="mb-1.5 block text-sm font-medium text-slate-800 dark:text-slate-200"
                >
                  Xác nhận mật khẩu
                </label>
                <div className="relative">
                  <Lock
                    className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
                    aria-hidden="true"
                  />
                  <input
                    id="register-confirm"
                    name="confirmPassword"
                    type="password"
                    autoComplete="new-password"
                    required
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="Nhập lại mật khẩu..."
                    className="w-full rounded-xl border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                  />
                </div>
              </div>

              <ul
                aria-label="Yêu cầu mật khẩu"
                className="space-y-1.5 rounded-xl bg-slate-50 p-3 text-xs dark:bg-slate-950"
              >
                {ruleItems.map((item) => (
                  <li
                    key={item.label}
                    className={`flex items-center gap-2 ${
                      item.ok
                        ? "text-emerald-700 dark:text-emerald-300"
                        : "text-slate-600 dark:text-slate-400"
                    }`}
                  >
                    {item.ok ? (
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    ) : (
                      <Circle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    )}
                    <span>{item.label}</span>
                  </li>
                ))}
              </ul>

              <button
                type="submit"
                disabled={submitting}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60"
              >
                <UserPlus className="h-4 w-4" aria-hidden="true" />
                <span>{submitting ? "Đang đăng ký..." : "Đăng ký tài khoản"}</span>
              </button>
            </form>
          </>
        )}

        <p className="mt-5 text-center text-sm text-slate-600 dark:text-slate-400">
          Đã có tài khoản?{" "}
          <Link
            to="/login"
            className="font-semibold text-indigo-700 hover:underline dark:text-indigo-400"
          >
            Đăng nhập
          </Link>
        </p>
      </div>
    </div>
  );
}
