# PDF import, Qwen review and LaTeX reading editions

New uploads are registered and inspected locally before a job is queued. No model or Mathpix call is made until `POST /api/library/inbox/{id}/start`.

Options:

- `mathpix_mode`: `off` (native text + local OCR for missing pages), `missing`, or `all` (including pages with an existing text layer).
- `qwen_proofread`: Qwen-only text review, no silent fallback to another model.
- `make_latex`: compile a complete reading edition and downloadable LaTeX sources.

The UI defaults to whole-book Mathpix, Qwen review, and LaTeX output for mathematical materials. Each can be changed before starting. Text-layer inspection reports native extraction, not previously stored OCR; text availability does not imply correct formula extraction.

State sequence: `awaiting_options` → `queued` → `ocr` → `proofread` → `awaiting_review` (when there are suggestions or uncertainties) → `typeset` → `organize` → `completed` → explicit filing. Existing jobs without processing options keep their original behavior.

## Preservation and recovery

- The original PDF is unchanged. Native extraction, OCR output, Mathpix response metadata, Qwen responses and decisions remain available in the processing records.
- Each OCR page commits together with its checkpoint. Retry skips successful pages. A paid call interrupted before receiving a response may still require a repeated request; this is not exactly-once billing.
- Qwen sees extracted text, **not source-page images**. It proposes anchored local changes and flags uncertainties; it cannot certify visual transcription or mathematical correctness. It never silently replaces the source text. Completed chunks are reused on retry; no page text is truncated.
- User decisions are accepted only in `awaiting_review`. Each change must still match the saved source. All proposed changes and flagged pages must be acknowledged before typesetting.
- Native/local OCR can lose mathematical structure; use Mathpix for mathematical books when formula extraction is needed.
- Sequential per-source-page XeLaTeX compilation records an exact reading-page → source-page map. Page numbers are continuous; diagrams detected by Mathpix are preserved as source image crops. Fully unreadable pages are preserved as images and reported as such.
- Unsupported math commands, compile failures and severe overflow stop publication. A partial book never replaces the existing reading edition. A retry keeps completed pages.
- OCR/Qwen do not guarantee exact recovery of every symbol or figure. Keep the original available for comparison.

Artifacts: `documents/{id}.retypeset.pdf`, `{id}.retypeset-map.json`, `{id}.latex.zip`; job-specific raw OCR, review audit and intermediate TeX in `jobs/{job_id}`. `GET /api/documents/{id}/latex/source` downloads the source bundle.

## Runtime

Requires Tesseract (`chi_sim+eng`), Pandoc, XeLaTeX/ctex, amsmath/mathtools/adjustbox, and Noto CJK fonts. TeX receives no provider credentials; shell escape and outside-directory reads/writes are disabled. Pandoc raw TeX is disabled; math commands are restricted. External Markdown images/links are never fetched during conversion.

Qwen readiness is checked against the text model endpoint, independently of the ASR service. Mathpix credentials remain server-side.
