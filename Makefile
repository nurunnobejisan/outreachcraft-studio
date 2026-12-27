.PHONY: install run frontend test compile backup

install:
	python3 -m venv .venv
	.venv/bin/pip install --upgrade pip
	.venv/bin/pip install -r requirements.txt
	.venv/bin/playwright install chromium

run:
	.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

frontend:
	cd frontend && npm install && npm run dev

test:
	.venv/bin/python -m pytest -v

compile:
	.venv/bin/python -m py_compile app/*.py tests/*.py

backup:
	curl -s -X POST http://127.0.0.1:8000/api/system/backup && echo ""
