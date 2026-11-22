export default function App() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-slate-950 px-6 text-slate-100">
      <div className="max-w-lg rounded-2xl border border-slate-800 bg-slate-900 p-8 text-center shadow-lg">
        <h1 className="text-3xl font-bold tracking-tight text-white">Hello — AIDetector</h1>
        <p className="mt-3 text-sm text-slate-300">
          Hệ thống phát hiện nội dung do AI tạo sinh &amp; nhận định chỉnh sửa trên ảnh và tài liệu.
        </p>
        <p className="mt-4 text-xs text-slate-400">
          Phase 1: Khung hạ tầng Docker Compose &amp; Nginx HTTPS đã sẵn sàng.
        </p>
      </div>
    </main>
  );
}
