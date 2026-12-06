"""PDFium is not thread-safe. Every call into it, from any request thread, holds this lock."""

import threading

pdfium_lock = threading.RLock()
