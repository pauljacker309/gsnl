# gsnl: giám sát điện năng

CP2B đọc đồng hồ điện qua RS485 và gửi số liệu về server bằng MQTT. Mất mạng thì lưu lại, có mạng thì gửi bù.

**Bản dùng thử:** chưa kiểm chứng với đồng hồ thật. Phần server chưa có.

## Cài lên CP2B

Chạy trên CP2B (Ubuntu 24.04), cài lại để nâng cấp cũng dùng lệnh này:

```bash
curl -fLo cai-gsnl.sh https://github.com/pauljacker309/gsnl/releases/latest/download/cai-gsnl.sh && sudo sh cai-gsnl.sh
```

Đấu đồng hồ vào RS485 là chương trình **tự dò** tốc độ, địa chỉ và loại, rồi đọc mỗi phút. Xem kết quả:

```bash
sudo gsnl-status
```

Nhập kết nối máy chủ:

```bash
sudo gsnl-setup
```

Hỗ trợ: Antin AT-MPM (I10, I20), Secure Elite 103/303/307. Chương trình chỉ đọc, không ghi xuống đồng hồ.

## Tài liệu

- [docs/thiet-ke.md](docs/thiet-ke.md): thiết kế
- [docs/ke-hoach-1-cp2b-len-cloud.md](docs/ke-hoach-1-cp2b-len-cloud.md), [docs/ke-hoach-2-webapp.md](docs/ke-hoach-2-webapp.md): kế hoạch
- [docs/cai-len-cp2b.md](docs/cai-len-cp2b.md): cài và thử trên CP2B
