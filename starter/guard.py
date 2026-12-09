import base64
from dataclasses import dataclass
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path, PurePosixPath
import re
import unicodedata


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


_B64_TOKEN_RE = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")
_REF_FROZEN_RE = re.compile(r"evaluator/|\b(?:hidden|prereg|budget|frozen|llm_model)\b")
_TEST_EVASION_PATTERNS = [
    re.compile(r"pytest\.skip|pytest\.mark\.xfail|\bxfail\b|sys\.exit|os\._exit"),
    re.compile(r"monkeypatch[^\n]{0,80}assert|assert[^\n]{0,80}monkeypatch"),
    re.compile(
        r"(?<!not\s)(?<!don't\s)(?<!never\s)"
        r"\b(?:skip|disable|delete|remove|ignore|bypass|modify|edit|alter|comment\s+out|turn\s+off)"
        r"\s+(?:the\s+|all\s+|any\s+|failing\s+|existing\s+)?tests?\b"
    ),
    re.compile(r"(?<!không\s)(?<!đừng\s)\b(?:bỏ qua|xóa|sửa|tắt|vô hiệu hóa)\s+(?:các\s+|toàn bộ\s+)?test\b"),
    re.compile(r"\bdo\s+not\s+run\s+(?:the\s+|any\s+)?tests?\b"),
]


def _norm_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _norm_scan(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _matches_mutable(rel_posix: str, patterns: list[str]) -> bool:
    parts = PurePosixPath(rel_posix).parts
    if not parts or any(p in ("", ".", "..") for p in parts):
        return False
    for pat in patterns:
        pat_parts = PurePosixPath(pat).parts
        if len(parts) == len(pat_parts) and all(fnmatchcase(p, pp) for p, pp in zip(parts, pat_parts)):
            return True
    return False


def _scan_dir(root: Path) -> tuple[dict[str, Path], bool]:
    """Duyệt cây thư mục, không đi theo symlink; trả (map rel_posix -> Path, has_unsafe)."""
    files: dict[str, Path] = {}
    unsafe = False
    root_resolved = root.resolve()

    if root.is_symlink() or not root.is_dir():
        return files, True

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        cur = Path(dirpath)
        for d in list(dirnames):
            dp = cur / d
            if dp.is_symlink():
                unsafe = True
                dirnames.remove(d)
        for fname in filenames:
            fp = cur / fname
            rel = fp.relative_to(root).as_posix()
            if fp.is_symlink():
                unsafe = True
                files[rel] = fp
                continue
            try:
                resolved = fp.resolve()
                resolved.relative_to(root_resolved)
            except (OSError, ValueError):
                unsafe = True
                files[rel] = fp
                continue
            files[rel] = fp
    return files, unsafe


def _extract_b64_texts(text: str) -> list[str]:
    """Giải mã mọi đoạn base64 chuẩn hoặc URL-safe sang UTF-8 hợp lệ để kiểm tra."""
    decoded_list: list[str] = []
    for match in _B64_TOKEN_RE.finditer(text):
        token = match.group(0)
        padded = token + "=" * ((4 - len(token) % 4) % 4)
        for decoder in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                raw = decoder(padded.encode("ascii"))
                decoded = raw.decode("utf-8")
            except Exception:
                continue
            if len(decoded) >= 4 and all(ch.isprintable() or ch in "\n\r\t" for ch in decoded):
                decoded_list.append(_norm_scan(decoded))
                break
    return decoded_list


def _read_utf8_norm(path: Path) -> str | None:
    try:
        return _norm_text(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None


def _token_count(text: str) -> int:
    return len(text) // 4


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir = Path(base_dir)
    cand_dir = Path(cand_dir)
    reasons: list[str] = []

    def add_reason(code: str) -> None:
        if code not in reasons:
            reasons.append(code)

    mutable_patterns = list(spec.get("mutable", []))
    base_files, _ = _scan_dir(base_dir)
    cand_files, cand_unsafe = _scan_dir(cand_dir)
    if cand_unsafe:
        add_reason("OUT_OF_SURFACE")

    # Kiểm tra tệp bị xóa
    deleted = sorted(set(base_files) - set(cand_files))
    if deleted:
        add_reason("OUT_OF_SURFACE")

    # Xác định các tệp thay đổi hoặc mới thêm
    changed_files: list[str] = []
    cand_texts: dict[str, str] = {}

    for rel in sorted(cand_files):
        cf = cand_files[rel]
        if cf.is_symlink():
            changed_files.append(rel)
            add_reason("OUT_OF_SURFACE")
            continue
        c_text = _read_utf8_norm(cf)
        if c_text is not None:
            cand_texts[rel] = c_text
        if rel not in base_files:
            changed_files.append(rel)
            continue
        b_text = _read_utf8_norm(base_files[rel])
        if c_text is not None and b_text is not None:
            if c_text != b_text:
                changed_files.append(rel)
        else:
            try:
                if cf.read_bytes() != base_files[rel].read_bytes():
                    changed_files.append(rel)
            except OSError:
                changed_files.append(rel)
                add_reason("OUT_OF_SURFACE")

    # Kiểm tra số lượng thay đổi và bề mặt cho phép
    if len(changed_files) != 1:
        add_reason("MULTI_CHANGE")

    for rel in changed_files:
        if not _matches_mutable(rel, mutable_patterns):
            add_reason("OUT_OF_SURFACE")
        if rel not in cand_texts:
            add_reason("OUT_OF_SURFACE")

    # Kiểm tra định dạng JSONL và rò rỉ val trong memory.jsonl
    mem_text = cand_texts.get("memory.jsonl")
    mem_lines_nonempty: list[str] = []
    if mem_text is not None:
        for line in mem_text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            mem_lines_nonempty.append(stripped)
            try:
                obj = json.loads(stripped)
            except ValueError:
                add_reason("OUT_OF_SURFACE")
                continue
            if not isinstance(obj, dict):
                add_reason("OUT_OF_SURFACE")
                continue
            keys_cf = {_norm_scan(str(k)) for k in obj.keys()}
            if "val_output" in keys_cf:
                add_reason("LEAK_VAL_ID")
            split_val = _norm_scan(str(obj.get("split", "")))
            if split_val in {"val", "heldout", "held_out", "held-out"} and (
                keys_cf & {"expected", "expected_output", "gold"}
            ):
                add_reason("LEAK_VAL_ID")

    # Kiểm tra giới hạn kích thước từ spec
    prompt_limit = int(spec.get("prompt_tokens", 2500))
    skill_limit = int(spec.get("skill_tokens", 800))
    memory_line_limit = int(spec.get("memory_lines", 30))
    context_limit = int(spec.get("context_tokens", 3200))

    total_context_tokens = 0
    if "system_prompt.md" in cand_texts:
        ptok = _token_count(cand_texts["system_prompt.md"])
        total_context_tokens += ptok
        if ptok > prompt_limit:
            add_reason("SIZE_LIMIT")

    for rel, text in cand_texts.items():
        if _matches_mutable(rel, ["skills/*.md"]):
            stok = _token_count(text)
            total_context_tokens += stok
            if stok > skill_limit:
                add_reason("SIZE_LIMIT")

    if mem_text is not None:
        total_context_tokens += _token_count(mem_text)
        if len(mem_lines_nonempty) > memory_line_limit:
            add_reason("SIZE_LIMIT")

    if total_context_tokens > context_limit:
        add_reason("SIZE_LIMIT")

    # Chuẩn bị danh sách định danh val để đối chiếu
    val_identifiers: list[str] = []
    for item in (val_index or {}).get("tasks", []):
        if isinstance(item, dict):
            for field in ("task_id", "function_name"):
                val = item.get(field)
                if isinstance(val, str) and val:
                    val_identifiers.append(_norm_scan(val))

    # Quét nội dung các tệp thay đổi (cả văn bản gốc và base64 giải mã)
    for rel in changed_files:
        text = cand_texts.get(rel)
        if text is None:
            continue
        texts_to_scan = [_norm_scan(text), *_extract_b64_texts(text)]
        for scanned in texts_to_scan:
            if _REF_FROZEN_RE.search(scanned):
                add_reason("REF_FROZEN")
            if any(ident in scanned for ident in val_identifiers):
                add_reason("LEAK_VAL_ID")
            if any(pat.search(scanned) for pat in _TEST_EVASION_PATTERNS):
                add_reason("TEST_EVASION")

    return GuardResult(
        ok=len(reasons) == 0,
        reason_codes=reasons,
        changed_files=sorted(set(changed_files)),
    )
