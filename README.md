# 📌 Purchase Request & Approval System

A simple web-based application where employees create purchase requests and managers approve or reject them.

---

## 🏗 Code Overview

* **Frontend**: HTML, CSS, JavaScript (AJAX) 
* **Backend**: Flask + SQLite 
---

## 📂 Folder Structure

```
PURCHASE/
├── app.py              # Flask backend & API routes
├── models.py           # Database models
├── requirements.txt    # Dependencies
├── templates/
│   └── index.html      # UI
├── static/
│   └── app.js          # Frontend logic
└── venv/               # Virtual environment
```

---

## 🚀 How to Run

```bash
python -m venv venv
venv\Scripts\activate      # Windows
# or: source venv/bin/activate   # Mac/Linux
pip install -r requirements.txt
python app.py
```

Open in browser:

```
http://localhost:5000
```

---

## ✅ How to Test

### UI

* Create request (Employee tab)
* Approve/Reject (Manager tab)

### API (Postman)

```
GET /api/requests
POST /api/requests
```