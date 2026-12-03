# One image for every app service: erp, worker and web differ only in their command.
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
# Same Japanese model as local development (tessdata_best), so OCR results match.
ADD https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/main/jpn.traineddata /usr/share/tessdata-best/jpn.traineddata
ENV TESSDATA_PREFIX=/usr/share/tessdata-best

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1
WORKDIR /app

# Dependencies first, so code changes do not reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY assets ./assets
RUN uv sync --frozen --no-dev

ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
CMD ["uvicorn", "invoice_pipeline.web.app:app", "--host", "0.0.0.0", "--port", "8000"]
