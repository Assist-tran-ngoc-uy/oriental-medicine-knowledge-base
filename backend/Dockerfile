FROM python:3.11.14-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home app
RUN mkdir -p /home/app/.paddlex /home/app/.cache/huggingface \
    && chown -R app:app /home/app/.paddlex /home/app/.cache
WORKDIR /app
COPY pyproject.toml ./
RUN pip install --upgrade pip && pip install .
COPY . .
RUN chown -R app:app /app
USER app

FROM base AS runtime

FROM base AS test
USER root
RUN pip install ".[dev]"
USER app
CMD ["pytest", "-q", "-m", "not model and not integration"]

FROM base AS ocr
USER root
RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-vie tesseract-ocr-chi-sim tesseract-ocr-chi-tra \
      libgl1 libglib2.0-0 fonts-dejavu-core fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/* \
    && pip install "paddleocr==3.8.0" "opencv-python-headless==4.12.0.88" "numpy==2.2.6" "pytesseract==0.3.13" \
    && pip install "paddlepaddle==3.2.0" -i https://www.paddlepaddle.org.cn/packages/stable/cpu/
USER app

FROM base AS embedding
USER root
RUN pip install "torch==2.9.1" --index-url https://download.pytorch.org/whl/cpu \
    && pip install "FlagEmbedding==1.3.5" "transformers==4.57.3"
USER app

