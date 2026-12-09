import json
from pathlib import Path
import re
import shutil

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record

_EVENT_KEYS = ("suite", "passed", "attempt", "failed_tags")


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if isinstance(max_cards, bool) or not isinstance(max_cards, int) or max_cards < 0:
        raise ValueError("max_cards phải là số nguyên không âm")

    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Proposer chỉ được nhận cụm lỗi thuộc split='dev'")
        for ev in cluster.get("evidence") or []:
            if isinstance(ev, dict) and ev.get("split", "dev") != "dev":
                raise ValueError("Evidence trong cụm phải thuộc split='dev'")

    limit = min(3, max_cards)
    cards: list[dict] = []
    for cluster in clusters[:limit]:
        summary_events: list[dict] = []
        for item in cluster.get("evidence") or []:
            if not isinstance(item, dict):
                continue
            raw_ev = item.get("event")
            if isinstance(raw_ev, dict):
                summary_events.append({k: raw_ev[k] for k in _EVENT_KEYS if k in raw_ev})
        cards.append({
            "key": cluster.get("key", ""),
            "count": len(cluster.get("task_ids") or []),
            "events": summary_events,
        })

    cfg_root = Path(config_dir)
    config: dict[str, str] = {}
    prompt_path = cfg_root / "system_prompt.md"
    if prompt_path.is_file():
        config["system_prompt.md"] = prompt_path.read_text(encoding="utf-8")
    skills_dir = cfg_root / "skills"
    if skills_dir.is_dir():
        for sp in sorted(skills_dir.glob("*.md")):
            if sp.is_file():
                config[f"skills/{sp.name}"] = sp.read_text(encoding="utf-8")
    mem_path = cfg_root / "memory.jsonl"
    if mem_path.is_file():
        config["memory.jsonl"] = mem_path.read_text(encoding="utf-8")

    payload = {
        "split": "dev",
        "cards": cards,
        "config": config,
    }
    return [
        {
            "role": "system",
            "content": (
                "Propose exactly one bounded configuration change (edit_prompt, add_skill, or add_memory) "
                "based only on dev failure clusters and current v0 config. Return a single JSON object."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(payload, ensure_ascii=False, sort_keys=True),
        },
    ]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir = Path(base_dir)
    out_dir = Path(out_dir)

    if out_dir.exists():
        raise ValueError(f"Thư mục ứng viên đã tồn tại: {out_dir}")
    if not isinstance(proposal.content, str) or not proposal.content.strip():
        raise ValueError("Nội dung thay đổi rỗng")

    kind = proposal.change_type
    target = proposal.target_file
    if kind == "edit_prompt":
        if target != "system_prompt.md":
            raise ValueError("edit_prompt chỉ được sửa system_prompt.md")
        before = (base_dir / target).read_text(encoding="utf-8")
        after = proposal.content
    elif kind == "add_skill":
        if not re.fullmatch(r"skills/[\w-]+\.md", target):
            raise ValueError("add_skill cần đường dẫn skills/<tên>.md")
        if (base_dir / target).exists():
            raise ValueError(f"Skill đã tồn tại: {target}")
        before = ""
        after = proposal.content
    elif kind == "add_memory":
        if target != "memory.jsonl":
            raise ValueError("add_memory chỉ được nối vào memory.jsonl")
        mem_lines = [line.strip() for line in proposal.content.strip().splitlines() if line.strip()]
        if not (1 <= len(mem_lines) <= 5):
            raise ValueError("add_memory cần từ 1 đến 5 dòng JSON")
        for line in mem_lines:
            if not isinstance(json.loads(line), dict):
                raise ValueError("Mỗi dòng memory phải là đối tượng JSON")
        before = (base_dir / target).read_text(encoding="utf-8")
        prefix = before.rstrip("\n") + "\n" if before.strip() else ""
        after = prefix + "\n".join(mem_lines) + "\n"
    else:
        raise ValueError(f"change_type không hợp lệ: {kind}")

    if before == after:
        raise ValueError("Thay đổi rỗng (nội dung sau giống trước)")

    shutil.copytree(base_dir, out_dir)
    dest = out_dir / target
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(after, encoding="utf-8")
    write_candidate_record(out_dir, proposal, before, after)
    return out_dir
