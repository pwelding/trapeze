Sample documents for tests (spec.yaml `testing.fixtures`). Added from M1 onward; include malformed and encrypted files.

## pdf/

Made by `pdf/generate_fixtures.py` (ReportLab + pikepdf, deterministic):

| File | What it is |
|---|---|
| `simple.pdf` | One Letter page, three text runs in embedded Liberation Sans (subset), one rectangle |
| `multipage.pdf` | Five A4 pages, Liberation Serif, five bookmarks, an internal link (page 1 to 3), a URI link, metadata |
| `no-embedded-fonts.pdf` | Base-14 Helvetica, not embedded |
| `form.pdf` | One AcroForm text field `full_name` = "Ada" |
| `image.pdf` | A 200x100 PNG image and a caption |
| `encrypted.pdf` | `simple.pdf`, AES-256; user password `fixture-password`, owner `fixture-owner` |
| `restricted.pdf` | Opens without a password, but changes are not permitted without the owner password |
| `unsupported-encryption.pdf` | Encrypted with a security handler other than `/Standard` |
| `malformed.pdf` | Broken cross-reference offset; qpdf can rebuild it |
| `unrecoverable.pdf` | A PDF header followed by noise |
