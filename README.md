# motor-test

UAV motor test bench: PX4/Pixhawk + MAVLink, đo và nhận dạng đặc tính động cơ (RPM-PWM, delay, transfer function).

## Cài đặt
```bash
pip install -r requirements.txt
```
Sửa `config/settings.py` cho đúng cổng kết nối (`connection_string`, `baudrate`) với thiết bị của bạn.

## Chạy CLI (không cần GUI)
```bash
python main.py --mode ramp
python main.py --mode step --step-pwm 1500 --hold-time 5
```
Log CSV lưu trong `data/`.

## Chạy GUI
```bash
python -m gui.main_window
```

## An toàn khi test
- Luôn tháo cánh quạt ở lần chạy thử đầu tiên.
- Dùng nút STOP (GUI) hoặc Ctrl+C (CLI) để dừng khẩn cấp.
- Nếu firmware custom, chạy `TelemetryReader.debug_dump_message_types()` trước để xác nhận đúng tên message chứa RPM.
