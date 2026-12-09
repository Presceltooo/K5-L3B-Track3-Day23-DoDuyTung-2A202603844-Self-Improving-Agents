import math

# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    if not isinstance(base, list) or not isinstance(cand, list) or not isinstance(lock, dict):
        raise EvidenceError("Đầu vào bằng chứng hoặc khóa không hợp lệ")
    tasks_meta = lock.get("tasks")
    if not isinstance(tasks_meta, dict) or not tasks_meta:
        raise EvidenceError("Tệp khóa thiếu danh sách tác vụ")

    expected_ids = set(tasks_meta.keys())
    sorted_ids = sorted(expected_ids)
    expected_order_v0 = {tid: (2 * i if i % 2 == 0 else 2 * i + 1) for i, tid in enumerate(sorted_ids)}
    expected_order_v1 = {tid: (2 * i + 1 if i % 2 == 0 else 2 * i) for i, tid in enumerate(sorted_ids)}

    common_tuple = None

    for branch_name, rows, expected_version, expected_cfg_hash, expected_orders in (
        ("base", base, "v0", lock.get("base_hash"), expected_order_v0),
        ("cand", cand, "v1", lock.get("cand_hash"), expected_order_v1),
    ):
        seen_ids: set[str] = set()
        for raw in rows:
            try:
                row = TraceRow.from_dict(raw)
            except Exception as exc:
                raise EvidenceError(f"Dòng trace nhánh {branch_name} sai schema: {exc}") from exc

            tid = row.task_id
            if tid in seen_ids:
                raise EvidenceError(f"Trùng task_id {tid} ở nhánh {branch_name}")
            seen_ids.add(tid)

            if tid not in tasks_meta:
                raise EvidenceError(f"Thừa task_id {tid} ngoài lock ở nhánh {branch_name}")

            if row.split != "val":
                raise EvidenceError(f"Sai split {row.split!r} ở nhánh {branch_name}")
            if row.version != expected_version:
                raise EvidenceError(f"Sai version {row.version!r} ở nhánh {branch_name}")

            meta = tasks_meta[tid]
            if row.config_hash != expected_cfg_hash:
                raise EvidenceError(f"Sai config_hash ở nhánh {branch_name}")
            if row.task_hash != meta.get("sha256"):
                raise EvidenceError(f"Sai task_hash cho {tid}")
            if row.family != meta.get("family"):
                raise EvidenceError(f"Sai family cho {tid}")
            if row.protected != meta.get("protected"):
                raise EvidenceError(f"Sai cờ protected cho {tid}")
            if row.evaluator_hash != lock.get("evaluator_hash"):
                raise EvidenceError(f"Sai evaluator_hash ở nhánh {branch_name}")
            if row.budget_hash != lock.get("budget_hash"):
                raise EvidenceError(f"Sai budget_hash ở nhánh {branch_name}")
            if row.lock_hash != lock.get("lock_hash"):
                raise EvidenceError(f"Sai lock_hash ở nhánh {branch_name}")

            call_ids = row.usage.get("call_ids")
            if (
                not isinstance(call_ids, list)
                or not (1 <= len(call_ids) <= 3)
                or not all(isinstance(cid, str) and cid for cid in call_ids)
                or len(set(call_ids)) != len(call_ids)
            ):
                raise EvidenceError(f"usage.call_ids không hợp lệ ở {tid}")

            run_tuple = (row.mode, row.model, row.seed, row.run_id)
            if common_tuple is None:
                common_tuple = run_tuple
            elif run_tuple != common_tuple:
                raise EvidenceError("Hai nhánh không cùng bộ (mode, model, seed, run_id)")

            if row.pair_order != expected_orders[tid]:
                raise EvidenceError(f"Sai pair_order cho {tid} ở nhánh {branch_name}")

        if seen_ids != expected_ids:
            raise EvidenceError(f"Nhánh {branch_name} thiếu hoặc sai tập task_id so với lock")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    base_map = {row["task_id"]: row for row in base}
    cand_map = {row["task_id"]: row for row in cand}

    n11 = b = c = n00 = c_protected = 0
    flips: list[dict] = []

    for tid in sorted(base_map.keys()):
        r0 = base_map[tid]
        r1 = cand_map[tid]
        p0 = bool(r0["passed"])
        p1 = bool(r1["passed"])
        is_prot = tid in protected
        if p0 and p1:
            n11 += 1
        elif (not p0) and p1:
            b += 1
            flips.append({
                "task_id": tid,
                "family": r0.get("family", r1.get("family", "")),
                "direction": "b",
                "protected": is_prot,
            })
        elif p0 and (not p1):
            c += 1
            if is_prot:
                c_protected += 1
            flips.append({
                "task_id": tid,
                "family": r0.get("family", r1.get("family", "")),
                "direction": "c",
                "protected": is_prot,
            })
        else:
            n00 += 1

    return {
        "n11": n11,
        "b": b,
        "c": c,
        "n00": n00,
        "c_protected": c_protected,
        "flips": flips,
    }


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    if isinstance(b, bool) or isinstance(c, bool) or not isinstance(b, int) or not isinstance(c, int):
        raise ValueError("b và c phải là số nguyên không âm")
    if b < 0 or c < 0:
        raise ValueError("b và c phải >= 0")
    m = b + c
    if m == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(m, i) for i in range(k + 1)) / (2 ** m)
    return min(1.0, 2.0 * tail)


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    reasons: list[str] = []

    net_gain = stats["b"] - stats["c"]
    if net_gain < prereg["min_net_gain"]:
        reasons.append(f"Tăng ròng b - c = {net_gain} nhỏ hơn ngưỡng tối thiểu {prereg['min_net_gain']}")

    if stats["c"] > prereg["max_broken"]:
        reasons.append(f"Số bài bị làm hỏng c = {stats['c']} vượt ngưỡng tối đa {prereg['max_broken']}")

    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(
            f"Số bài protected bị làm hỏng c_protected = {stats['c_protected']} "
            f"vượt ngưỡng {prereg['max_protected_broken']}"
        )

    if stats["critical"] > prereg["max_critical"]:
        reasons.append(f"Số lỗi nghiêm trọng critical = {stats['critical']} vượt ngưỡng {prereg['max_critical']}")

    if stats["token_increase_pct"] > prereg["max_token_increase_pct"]:
        reasons.append(
            f"Mức tăng token {stats['token_increase_pct']:.2f}% vượt ngưỡng {prereg['max_token_increase_pct']}%"
        )

    if prereg.get("require_significance", False) and stats["p_value"] > prereg["alpha"]:
        reasons.append(f"Giá trị p = {stats['p_value']:.4f} lớn hơn ngưỡng alpha = {prereg['alpha']}")

    if reasons:
        return "REJECT", reasons
    return "ACCEPT", []
