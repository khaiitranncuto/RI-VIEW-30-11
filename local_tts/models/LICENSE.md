# License, attribution and research-use notice

## 1. Dataset (training data)

- Name: `pnnbao-ump/ngochuyen_voice`
- Source: https://huggingface.co/datasets/pnnbao-ump/ngochuyen_voice
- Revision used: `1ebbfbd1fb828dfd41bff8b1645ad9e56cfc614a`
- License: **Creative Commons Attribution-NonCommercial 4.0 International
  (CC BY-NC 4.0)** — https://creativecommons.org/licenses/by-nc/4.0/
- Attribution: dataset author `pnnbao-ump`; voice: “Ngọc Huyền” (theo tên dataset).
- **Audio gốc và transcript không được đóng gói lại trong release này.** Người dùng phải tự
  tải dataset từ nguồn trên và tuân thủ license gốc.

## 2. Model weights

Acoustic checkpoint `runs/acoustic_ngochuyen/best.pt` là **derivative được huấn luyện từ
dataset CC BY-NC 4.0**. Vì vậy:

- Chỉ dùng cho **nghiên cứu / phi thương mại**;
- Không dùng trong sản phẩm/dịch vụ thương mại khi chưa có quyền riêng cho dataset và giọng;
- Không bán, không cấp phép lại như một tài sản thương mại;
- Phải giữ attribution dataset ở trên khi chia sẻ lại;
- Không dùng để giả giọng người thật, lừa đảo, quấy rối, nội dung chính trị, hoặc bất kỳ mục
  đích gây hại nào.

Release này **không cấp thêm quyền** ngoài quyền của dataset gốc. Nếu license gốc thay đổi
hoặc bạn cần dùng thương mại, hãy liên hệ tác giả dataset/người giọng.

## 3. Vocos pretrained

`artifacts/pretrained/vocos-mel-24khz/pytorch_model.bin` là checkpoint **Vocos**
(`charactr/vocos-mel-24khz`), license MIT. Nguồn:
https://huggingface.co/charactr/vocos-mel-24khz

## 4. Không bảo hành

Phần mềm/trọng số được cung cấp **“as is”**, không bảo hành dưới bất kỳ hình thức nào. Tác giả
không chịu trách nhiệm cho việc sử dụng sai, vi phạm quyền giọng nói, hoặc thiệt hại phát sinh.

## 5. Không phải production

Đây là **research release**. Không dùng làm hệ thống production, không dùng cho khách hàng,
không dùng cho nội dung phát sóng chưa kiểm duyệt. Chưa có đánh giá an toàn, consent, hay
kiểm thử quy mô lớn.
