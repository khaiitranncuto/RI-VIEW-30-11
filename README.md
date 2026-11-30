# Tool Review Phim

Ứng dụng Flask hỗ trợ phân tích video bằng Gemini, tạo lời thuyết minh AI,
phụ đề động và dựng video review bằng FFmpeg.

## Cài đặt

Yêu cầu Python 3.10+, FFmpeg và Git LFS để tải các video và model ONNX của repo.

```powershell
git lfs install
git clone https://github.com/khaiitranncuto/ri-view-27-11.git
cd ri-view-27-11
git lfs pull
```

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Sau đó mở `http://127.0.0.1:5001` và nhập Gemini API key trên giao diện.

### Giọng Ngọc Huyền local trên Windows

Mã tích hợp và mã ViFastTts đi kèm. Giọng Hoài Mỹ và Nam Minh dùng Edge TTS;
hai giọng này không cần cài model local. Để dùng giọng local trong môi trường
được phép, tạo môi trường riêng và cài các thư viện chạy ONNX:

```powershell
python -m venv local_tts\venv
.\local_tts\venv\Scripts\python.exe -m pip install numpy onnxruntime
```

Cặp `acoustic.onnx` và `vocoder.onnx` nằm trong `local_tts/models/`.
Model Ngọc Huyền do ViFastTts công bố dành cho nghiên cứu và sử dụng phi thương mại.
Xem [trang model](https://huggingface.co/dvchd/vifasttts-ngochuyen-small)
và [giấy phép đi kèm](local_tts/models/LICENSE.md).
Mã ViFastTts đi kèm dùng giấy phép MIT hoặc Apache-2.0, đính kèm trong
`local_tts/ViFastTts/`.

Muốn tự động sao chép video sau khi render, sao chép
`app_settings.example.json` thành `app_settings.json`, rồi đặt
`export_directory` tới thư mục đích.

## Cấu trúc

```text
app.py                 Flask API và luồng phân tích Gemini
recap_pipeline.py      Xử lý recap toàn phim, kiểm tra và sửa chọn lọc theo scene ID
render_worker.py       Worker render chạy tách khỏi web server
video_renderer.py      Pipeline FFmpeg và đóng gói CapCut
tts_engine.py          Tạo giọng đọc, timing và phụ đề
event_storyboard.py    Kiểm tra TIME range và evidence reel
task_store.py          Lưu trạng thái/payload của render task
process_utils.py       Chính sách subprocess trên Windows
templates/             Giao diện HTML
static/                CSS, JavaScript và kết quả render
tests/                 Bộ kiểm thử tự động
docs/                  Tài liệu kiến trúc
```

Video nguồn được đặt ở thư mục gốc để giữ tương thích với luồng hiện tại.
Cache, log, task và thư mục tạm được tạo tự động khi cần và không được lưu
trong Git.

## Kiểm thử

```powershell
python -m unittest discover -s tests -v
```

## Cơ chế recap hiện tại

- Xem tổng quan, thu thập sự kiện từ video chi tiết ở 2 FPS và lập kế hoạch toàn phim.
- Phân bổ số đơn vị lời kể theo mục tiêu; một đơn vị có thể chứa nhiều câu ngữ pháp và nhiều shot.
- Viết theo các nhóm sự kiện nhỏ, giữ ngữ cảnh trước–sau; không chia bài viết thành ba phần cố định.
- Kiểm tra ID, số đơn vị, tiếng Việt và liên kết hình bằng code; kiểm chứng nội dung bằng Gemini.
- Tạo giọng với Edge TTS, đồng bộ phụ đề và dựng video bằng FFmpeg.

`recap_writer_config.json` chọn `flat` mặc định. Có thể chuyển sang `legacy`
hoặc đặt biến môi trường `RECAP_WRITER_FORMAT=legacy` để dùng giao thức cũ.
Chi tiết và giới hạn được ghi trong `docs/WRITER_FORMAT_TRIAL.md`.

## Bàn giao và sử dụng

Video nguồn nằm ở thư mục gốc và video đã dựng nằm trong `static/output/`.
Khóa Gemini và Groq do người dùng nhập trên giao diện và được lưu trong trình duyệt.
Whisper qua Groq cần khóa Groq; muốn dùng phương án Whisper cục bộ thì cài thêm
`faster-whisper` theo cấu hình được mô tả trong giao diện và tài liệu pipeline.
Một số chức năng dùng dịch vụ bên ngoài: kết nối mạng, quota, phí API và khả năng
phục vụ của Gemini/Groq/Edge TTS phụ thuộc tài khoản và dịch vụ đang sử dụng.

Kiểm thử tự động kiểm tra logic bằng dữ liệu giả lập; không thay thế việc chạy
thử đầy đủ một video bằng tài khoản và máy sẽ bàn giao.

## Lưu ý

- API key, `app_settings.json`, lịch sử công việc và cache là dữ liệu cục bộ.
- Tool tự chuyển tên video tải lên sang ASCII để tránh lỗi codec trên Windows.
- Timeline dựng dùng audio làm trục chính và TIME START–END làm vùng neo hình ảnh.
- Tài liệu pipeline chi tiết nằm tại `docs/ARCHITECTURE.md`.
