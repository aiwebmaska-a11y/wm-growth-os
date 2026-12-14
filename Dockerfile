FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml requirements.txt README.md ./
COPY src ./src

RUN pip install --no-cache-dir -r requirements.txt

ENV GROWTH_OS_MODE=approval
ENV GROWTH_OS_DRY_RUN=true
ENV GROWTH_OS_CURRENCY=INR
ENV GROWTH_OS_DB_PATH=/tmp/growth_os.db

EXPOSE 8788
CMD ["sh", "-c", "wm-growth ui --host 0.0.0.0 --port ${PORT:-8788} --no-browser"]
