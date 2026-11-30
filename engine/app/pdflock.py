"""PDFium (pypdfium2) is not thread-safe: concurrent use from two threads can crash the whole
process with no Python traceback. Every PDFium call in the engine runs under this one lock."""

import threading

PDFIUM_LOCK = threading.RLock()
