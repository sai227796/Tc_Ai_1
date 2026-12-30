FROM python:3.13-slim AS api
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend backend
COPY alembic.ini .
CMD ["sh","-c","python -m alembic upgrade head && python -m uvicorn backend.main:app --host 0.0.0.0"]
FROM api AS service
COPY --from=docker:cli /usr/local/bin/docker /usr/local/bin/docker
COPY sandbox/service.py sandbox/service.py
CMD ["python","-m","uvicorn","sandbox.service:app","--host","0.0.0.0","--port","8091"]
