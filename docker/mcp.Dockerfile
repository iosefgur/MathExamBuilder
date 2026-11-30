FROM python:3.12-slim

# pandoc: DOCX -> Markdown+LaTeX (reading sources)
# libreoffice-writer: .doc/.rtf -> .docx, and .docx -> PDF for visual checks
# libreoffice-math: needed to import OMML equations (without it they vanish from the PDF)
# culmus + dejavu: Hebrew fonts so LibreOffice renders Hebrew correctly
RUN apt-get update && apt-get install -y --no-install-recommends \
        pandoc \
        libreoffice-writer \
        libreoffice-math \
        culmus \
        fonts-dejavu-core \
        fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install dependencies first (cached layer); source is bind-mounted at runtime.
COPY pyproject.toml ./
COPY src/mathexam/__init__.py src/mathexam/__init__.py
RUN pip install --no-cache-dir ".[dev]"

COPY MML2OMML.XSL /opt/assets/MML2OMML.XSL

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src
