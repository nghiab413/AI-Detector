#!/usr/bin/env python3
"""Manual smoke test for real DeepSeek API (NEVER run in CI / automated pytest).

Usage (from repo root, inside backend venv or container):
    DEEPSEEK_API_KEY="sk-..." python scripts/test-deepseek-live.py
"""

import asyncio
import os
from pathlib import Path
import sys

# Ensure backend/ is importable when invoked from repo root
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

from pydantic import SecretStr  # noqa: E402

from app.services.deepseek import ChatMessage, HttpDeepSeekClient  # noqa: E402
from app.services.deepseek_judge import evaluate_deepseek_judge  # noqa: E402


async def _run_smoke() -> int:
    raw_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not raw_key:
        print(
            "ERROR: Set DEEPSEEK_API_KEY in environment before running this manual test."
        )
        return 1

    base_url = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    model = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")

    client = HttpDeepSeekClient(
        api_key=SecretStr(raw_key),
        base_url=base_url,
        default_model=model,
        timeout_seconds=30.0,
    )
    sample_text = (
        "Trong bối cảnh hiện nay, trí tuệ nhân tạo đóng vai trò quan trọng trong việc tự động hóa "
        "nhiều tác vụ phân tích dữ liệu. Bên cạnh đó, các doanh nghiệp cần xây dựng quy trình kiểm "
        "soát chất lượng chặt chẽ để đảm bảo kết quả đáng tin cậy. Tóm lại, việc kết hợp giữa con "
        "người và công nghệ là yếu tố then chốt mang lại hiệu quả lâu dài."
    )

    print(f"[1/2] Testing complete_json() via {client!r} ...")
    judge = await evaluate_deepseek_judge(
        sample_text, client=client, user_id="manual-smoke"
    )
    print(f"  status={judge.signal.status}, ai_likelihood={judge.signal.value}")
    print(f"  tokens={judge.total_tokens}, spans={len(judge.suspicious_spans)}")
    print(f"  rationale={judge.signal.evidence}")

    print("[2/2] Testing stream() ...")
    stream_msgs = [
        ChatMessage(
            role="system",
            content="Trả lời ngắn gọn bằng tiếng Việt (tối đa 2 câu), không khẳng định tuyệt đối.",
        ),
        ChatMessage(
            role="user", content="Vì sao điểm phát hiện AI chỉ là ước lượng xác suất?"
        ),
    ]
    print("  streamed: ", end="", flush=True)
    async for chunk in client.stream(
        messages=stream_msgs, user_id="manual-smoke", max_tokens=120
    ):
        print(chunk, end="", flush=True)
    print("\n[OK] Manual DeepSeek live smoke test completed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run_smoke()))
