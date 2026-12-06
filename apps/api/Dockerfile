# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm

# LibreOffice (MPL-2.0) runs as an external process only. Open fonts only.
# qpdf is used for `qpdf --check` validation of generated PDFs.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libreoffice-core libreoffice-writer libreoffice-calc libreoffice-impress \
      fonts-noto-core fonts-noto-cjk fonts-liberation2 fonts-dejavu-core \
      fonts-crosextra-carlito fonts-crosextra-caladea fontconfig \
      qpdf tini \
 && rm -rf /var/lib/apt/lists/*

# The spec forbids poppler. LibreOffice depends on it only for importing PDFs (libpdfimportlo.so and its
# xpdfimport helper), which PDF Studio never does: the converter accepts office formats only. Remove those two
# files and the library, then fail the build if any remaining LibreOffice library misses a dependency
# (DECISIONS D42; CI's image audit checks the result).
RUN rm -f /usr/lib/libreoffice/program/libpdfimportlo.so /usr/lib/libreoffice/program/xpdfimport \
 && dpkg --purge --force-depends $(dpkg-query -W -f '${Package}\n' 'libpoppler*') \
 && ! (for f in /usr/lib/libreoffice/program/*.so /usr/lib/libreoffice/program/soffice.bin; do ldd "$f"; done 2>/dev/null | grep "not found")

RUN pip install --no-cache-dir uv==0.11.32
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project
COPY pdfstudio ./pdfstudio
RUN uv sync --frozen --no-dev
# Convert Noto Sans CJK to TrueType outlines once at build time (about 30 s).
ENV PDFSTUDIO_FONT_CACHE_DIR=/opt/pdfstudio/fonts
RUN python -m pdfstudio.fonts --build-cache

RUN useradd --create-home --uid 10001 pdfstudio
USER pdfstudio
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=2).status == 200 else 1)"
ENTRYPOINT ["tini", "--"]
CMD ["uvicorn", "pdfstudio.main:app", "--host", "0.0.0.0", "--port", "8000"]
