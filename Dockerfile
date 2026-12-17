FROM node:22-bookworm-slim AS client
WORKDIR /client
COPY package*.json ./
RUN npm ci --no-fund --no-audit
COPY tsconfig.json vite.config.ts index.html ./
COPY service/topics.json service/phrases.json service/phrasal.json ./service/
COPY src ./src
COPY public ./public
RUN npm run build

FROM python:3.13-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
COPY requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt && useradd -m -u 10001 study && mkdir /data && chown study /data
COPY service ./service
COPY --from=client /client/dist ./dist
USER study
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "service.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
