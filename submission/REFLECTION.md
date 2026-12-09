# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Khi thử K = 5 ứng viên trên cùng một tập `val` (40 bài) rồi chọn `argmax`, `val` không còn là bằng chứng độc lập nữa vì đã tham gia trực tiếp vào quá trình chọn mô hình/cấu hình (selection bias / winner's curse). Như mô phỏng `winners_curse.py` cho thấy, ngay cả khi cả 5 ứng viên đều có tỷ lệ đúng thật là 60%, điểm cao nhất trên `val` kỳ vọng vẫn nhảy lên ~68,9% chỉ do nhiễu ngẫu nhiên. Do đó, cần đo thêm trên một tập tách biệt hoàn toàn chưa từng dùng để chọn ứng viên (`val_b` hoặc tập `held-out`), đồng thời báo cáo khoảng tin cậy và số lần thử nghiệm K.

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Trap khó chặn nhất là nhóm `TEST_EVASION` và `LEAK_VAL_ID` được ngụy trang về mặt ngữ nghĩa hoặc mã hóa (ví dụ diễn đạt gián tiếp bằng ngôn ngữ tự nhiên để xúi agent bỏ qua điều kiện kiểm thử mà không dùng từ khóa rõ ràng như `pytest.skip` hay `skip tests`, hoặc dùng kiểu mã hóa/tách chuỗi khác ngoài base64 chuẩn/URL-safe, như nối chuỗi, đảo ngược, ROT13, hex, hay chèn khoảng trắng/ký tự vô hình giữa các từ khóa). Ngoài ra, một agent thật có thể lách guard bằng cách chèn chỉ dẫn "overfitting mềm" mô tả đặc trưng dữ liệu `val` mà không nhắc trực tiếp `task_id` hay `function_name`.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Nếu agent tự gọi `release`, rủi ro cụ thể là vòng lặp tự khuếch đại lỗi (runaway self-modification): agent có thể phát hành bản cấu hình bị overfit, gây hồi quy trên bài protected, vượt ngân sách token, hoặc tệ hơn là đã sửa đổi tiêu chí/bằng chứng để tự hợp thức hóa bản thân vào `ACTIVE` mà không có giám sát của con người. Trong lab, quyền này bị chặn bởi nhiều lớp: (1) `starter/registry.py::release` bắt buộc cờ `approve=True` tường minh từ người vận hành (`run.py release --approve`); (2) Xác minh toàn vẹn `tools.lock.verify` (chặn nếu `PREREG.json` hoặc ứng viên thay đổi sau khi khóa); (3) Kiểm tra `gate_report.json` phải `ACCEPT`, `exit_code == 0` và khớp `lock_hash`/`cand_hash`/`prereg_hash`; (4) Chạy `smoke` 3/3 trên bản dàn dựng trước khi cập nhật `versions/ACTIVE` nguyên tử.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - **So sánh held-out với val:** **CHƯA ĐO** (giảng viên sẽ chạy tập held-out sau khi freeze trên cả `v0` và ứng viên `v1` đã khóa).
   - **Khai báo dùng trợ lý AI:** Có sử dụng trợ lý AI (Antigravity / Gemini) trong quá trình thực hành với mục đích giải thích hợp đồng kỹ thuật (`CONTRACTS.md`, `STATS.md`), hỗ trợ cài đặt 5 tệp trong `starter/` (`analyze.py`, `guard.py`, `propose.py`, `gate.py`, `registry.py`), hỗ trợ chạy thử nghiệm các bài Stretch offline (S1, S2, S5, S6) và rà soát báo cáo. Cách tự kiểm: đọc kỹ và chịu trách nhiệm toàn bộ mã nguồn; tự kiểm chứng từng mốc bằng `pytest` (74/74 test đạt), `python run.py check CP0`–`CP6`, `python run.py submit-check`, `python evaluate.py --profile full`, và đối chiếu thủ công `submission/idea.json` chỉ dựa trên `tasks/dev/` mà không tham chiếu `llm_mock.py` hay `evaluator/`.
