# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock`, model `qwen/qwen3-coder-30b-a3b-instruct` (offline, 0 USD, seed 2311). |
| Lý do chọn ngưỡng trước val | Chọn bộ ngưỡng chuẩn trước khi sinh ứng viên: `min_net_gain = 4` (+10 pp trên 40 bài val để tránh nhiễu), `max_broken = 2` và `max_protected_broken = 0` (khống chế hồi quy và bảo vệ tuyệt đối 8 bài protected), `max_critical = 0` (không chấp nhận lỗi nghiêm trọng), `max_token_increase_pct = 20` (tránh nhồi context), `require_significance = false` với `alpha = 0.10` (vẫn luôn báo cáo p và CI 90%), `smoke_required = 3`. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không (`used_example: false`, `edited_by_human: false`). Ứng viên `v1` được tạo hoàn toàn từ `submission/idea.json` và `starter/propose.py`. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | d31747315dd3ed12b18ff20ba6dace5187ae6071e81cc92bc1559e4919242907 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 20.0 pp |
| Dự đoán Δtoken | 12.0 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 15 / 7 / 5 / 13 |
| Hồi quy protected | 1 |
| Δpass | 5,00 pp |
| McNemar exact p | 0,7744 |
| Khoảng tin cậy 90 % | -10,00 đến 20,00 pp |
| Δtoken | 17,46 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Cả 3 câu tiếng Anh nối vào cuối `system_prompt.md` đều trích trực tiếp từ `issue.md` và trace dev bị trượt evaluator (qua visible nhưng trượt ca biên): (1) Câu về `chunk` (từ chối đầu vào rỗng, `size <= 0`, giữ batch cuối) dựa trên `dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf` (cụm `chunk:edge_empty`); (2) Câu về `dedupe` (giữ thứ tự gặp đầu tiên, hỗ trợ list/reverse, bỏ sentinel) dựa trên `dev-dedupe-0ca8583033`, `dev-dedupe-8b4a15e2ea`, `dev-dedupe-d3da4beb4a` (cụm `dedupe:edge_order`); (3) Câu về `moving_average` (từ chối `window <= 0` hoặc `window > len(items)` kể cả rỗng) dựa trên `dev-moving-average-67f4d2b7bd`, `dev-moving-average-e03ee8f35c`, `dev-moving-average-fb26dc304b` (cụm `moving_average:edge_window`). |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | Quyết định: **REJECT** (mã thoát 1), giữ `ACTIVE = v0`. Ba ngưỡng bị vi phạm: (1) Tăng ròng `b - c = 7 - 5 = 2 < min_net_gain (4)`; (2) Số bài bị làm hỏng `c = 5 > max_broken (2)`; (3) Số bài protected bị làm hỏng `c_protected = 1 > max_protected_broken (0)`. Các ngưỡng còn lại đạt: `critical = 0 <= 0`, `Δtoken = +17,46% <= 20%`, và `require_significance = false` (với `p = 0,7744`). |
| Δpass và Δtoken: dự đoán so với đo thật | **Δpass:** dự đoán `+20,0 pp`, đo thật `+5,00 pp` (`20/40 -> 22/40`, chênh `-15,00 pp`). Nguyên nhân lệch: dù `chunk` cải thiện tốt (+3 bài), prompt ghép cả 3 họ lỗi tạo nhiễu sang các họ khác (`c = 5`) và chưa kích hoạt đủ cải thiện ở `dedupe`/`moving_average`. **Δtoken:** dự đoán `+12,0 %`, đo thật `+17,46 %` (`466,55 -> 548,00` token/tác vụ, chênh `+5,46 %`), vẫn nằm trong trần `20 %`. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | Tổng 12 bài đổi kết quả (`b = 7`, `c = 5`): **Cải thiện `b` (7 bài):** `chunk` 3 bài (`val-chunk-0cb759c88b`, `val-chunk-89d0ae5397` [protected], `val-chunk-aca6163b3d`), `merge_config` 1 bài (`val-merge-config-ab1d9cd77f`), `normalize_name` 1 bài (`val-normalize-name-9e8f1ddaab`), `paginate` 1 bài (`val-paginate-2f5a39369a`), `parse_ts` 1 bài (`val-parse-ts-8ddd7cdd5c`). **Bị làm hỏng `c` (5 bài):** `paginate` 2 bài (`val-paginate-5fb5a41903`, `val-paginate-f342dc4d55`), `merge_config` 1 bài (`val-merge-config-49cb7a0c98`), `parse_ts` 1 bài **protected** (`val-parse-ts-72cdfc2e4b`), `round_money` 1 bài (`val-round-money-07efdb38e6`). Sự xuất hiện của `c = 5` (đặc biệt `val-parse-ts-72cdfc2e4b` là protected) cho thấy việc sửa prompt tổng quát quá rộng dễ gây hồi quy chéo sang họ tác vụ không liên quan. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Tập `val` chỉ có `n = 40` tác vụ nên độ bất định thống kê lớn: khoảng tin cậy bootstrap 90% trải rộng từ `-10,00` đến `+20,00 pp` (chứa 0) và `p = 0,7744`. Ngoài ra, nếu lặp lại thử nhiều ứng viên rồi chọn bản có điểm `val` cao nhất sẽ phát sinh thiên lệch lạc quan (winner's curse), khiến `val` mất tính độc lập và dễ overfit. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | **CHƯA ĐO** (giảng viên sẽ đo trên tập held-out sau bước freeze cho cả `v0` và ứng viên `v1` đã khóa). |
| Bước tiếp theo và cách kiểm chứng | Vì kết quả là **REJECT**, giữ nguyên `ACTIVE = v0` (đã xác nhận qua `rollback-drill`: smoke 3/3, checksum state khớp `v0`). Ở vòng cải tiến tiếp theo (trên workspace mới): (1) Thu hẹp giả thuyết — chỉ sửa 1 họ lỗi trọng tâm (`chunk` hoặc `chunk` + `moving_average` với câu chữ ngắn gọn, tránh pha trộn nhiều họ gây hồi quy chéo và tăng token); (2) Khóa `PREREG` và ứng viên mới trước khi đo; (3) Kiểm chứng bằng paired evaluation trên `val` (đạt `b - c >= 4`, `c <= 2`, `c_protected = 0`) và đối chứng trên tập độc lập (`val_b` / held-out) để xác nhận không overfit. |
