# Korpor Classroom

เว็บแอปสำหรับห้องเรียนสด ที่ให้ครูส่งคำถามแบบปรนัยไปยังเครื่องนักเรียน เก็บคำตอบแบบเรียลไทม์ สรุปคะแนน และวิเคราะห์ว่าใครตอบถูกหรือผิด

## ความสามารถหลัก

- ครูสร้างห้องเรียนพร้อมรหัสห้องสำหรับนักเรียน
- มีระบบสมัครและล็อกอินแยกบทบาท `ครู` และ `นักเรียน`
- นักเรียนล็อกอินก่อน แล้วเข้าห้องด้วยรหัสห้องจากเบราว์เซอร์ของตัวเอง
- ครูส่งคำถามแบบหลายตัวเลือกไปยังทั้งห้อง เฉพาะกลุ่ม A-G หรือเฉพาะนักเรียนที่เลือกได้
- ครูลากการ์ดนักเรียนเพื่อแบ่งกลุ่ม `A-G` ได้จากหน้าแดชบอร์ด
- ครูตั้งเวลาส่งคำถามล่วงหน้าได้ และระบบจะปล่อยคำถามอัตโนมัติเมื่อถึงเวลา
- ระบบบันทึกคำตอบ คะแนน ความถูกต้อง และสถิติรายคนลง SQLite
- ครูเห็นผลตอบสด ตารางคะแนนสะสม และคลังคำถามย้อนหลัง
- ครูเลือกนักเรียนรายคนเพื่อดู Radar Chart วิเคราะห์จุดแข็ง จุดอ่อน ความเร็ว การมีส่วนร่วม และผลตาม tag
- หน้านักเรียนมีป๊อปอัปคำถามใหม่อัตโนมัติ พร้อมเสียงอ่านคำถามและปุ่มเปิด/ปิดเสียงเอไอ
- ส่งออกข้อมูลเป็น CSV เพื่อนำไปวิเคราะห์ต่อใน Excel หรือ Google Sheets ได้
- มีสคริปต์สำหรับรันเซิร์ฟเวอร์แบบ background บน Windows
- มี `Student Native Client` สำหรับ Windows ที่รันซ่อนใน system tray และเด้งหน้าต่างคำถามแบบ native อัตโนมัติเมื่อมีคำถามใหม่

## เทคโนโลยี

- Python
- FastAPI
- WebSocket
- SQLite
- HTML/CSS/JavaScript แบบไม่ต้อง build

## วิธีเริ่มใช้งาน

1. ติดตั้ง dependency

```powershell
python -m pip install -r requirements.txt
```

2. รันเซิร์ฟเวอร์

```powershell
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

หรือใช้ไฟล์ช่วยรันบน Windows

```powershell
.\start.ps1
```

ถ้าต้องการให้เซิร์ฟเวอร์รันอยู่ข้างหลังแบบ background

```powershell
.\start.ps1 -Background
```

ตรวจสถานะหรือหยุดเซิร์ฟเวอร์ background

```powershell
.\status-background.ps1
.\stop-background.ps1
```

## Student Native Client บน Windows

ติดตั้ง dependency ให้ครบก่อน

```powershell
python -m pip install -r requirements.txt
```

รัน Student Native Client ทันที

```powershell
.\start-student-tray.ps1
```

ตรวจสถานะหรือปิด Student Native Client

```powershell
.\status-student-tray.ps1
.\stop-student-tray.ps1
```

ติดตั้งให้เปิดเองตอนบูต Windows

```powershell
.\install-student-tray-startup.ps1
```

ถอนออกจาก Startup

```powershell
.\uninstall-student-tray-startup.ps1
```

ไฟล์ตั้งค่าของ native client จะถูกเก็บไว้ที่ `%APPDATA%\KorporClassroom\student-tray-config.json`
โดยใน tray menu สามารถ:

- เปิด `Control Panel`
- เปิดคำถามปัจจุบันแบบ native
- เช็กสถานะเซิร์ฟเวอร์
- เปิดหรือปิดเสียงอ่านคำถาม

3. เปิดหน้าใช้งาน

- เข้าสู่ระบบ/สมัครบัญชี: `http://localhost:8000/login`
- ครู: `http://localhost:8000/teacher`
- นักเรียนบนเว็บ: `http://localhost:8000/student`
- นักเรียนแบบ native: รัน `.\start-student-tray.ps1` แล้วล็อกอินจาก `Control Panel`

## ใช้งานในห้องเรียนจริง

- ถ้าจะให้นักเรียนในวงแลนเข้าจากเครื่องตัวเอง ให้ครูเปิดผ่าน IP ของเครื่องครูแทน `localhost`
- ตัวอย่าง: `http://192.168.1.20:8000/teacher`
- จากนั้นส่งลิงก์ `student` หรือรหัสห้องให้นักเรียน

## โครงสร้างโปรเจกต์

- `app/main.py` เซิร์ฟเวอร์ API และ WebSocket
- `app/database.py` การจัดการฐานข้อมูล SQLite
- `static/teacher.html` หน้าครู
- `static/student.html` หน้านักเรียน
- `static/teacher.js` ตรรกะฝั่งครู
- `static/student.js` ตรรกะฝั่งนักเรียน
- `static/style.css` งานออกแบบหน้าจอ
- `start.ps1` รันเซิร์ฟเวอร์แบบปกติหรือ background
- `stop-background.ps1` หยุด background server
- `status-background.ps1` ตรวจสถานะ background server
- `tray/student_tray.py` ตัว Student Native Client สำหรับ Windows
- `start-student-tray.ps1` รัน Student Native Client ทันที
- `install-student-tray-startup.ps1` ติดตั้ง Student Native Client ให้เริ่มตอนบูตเครื่อง
