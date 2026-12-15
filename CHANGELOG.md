# Changelog

## 1.1.0 — 2026-12-15

- Add HPE (`hpe`) manufacturer detection (evaluated before HP) and `--brand hpe` CLI support.
- Automatically forward product/part numbers (`pn`) from Snipe-IT `model_number` on single and batch lookups.
- Handle HTTP `422 REQUIRES_PRODUCT_NUMBER` and batch `requires_product_number` responses, logging returned `candidateProducts` so operators can set the exact `pn` and retry.
- Update `User-Agent` version header to `1.1.0`.

## 1.0.1 — 2026-10-30

- Read the current public B2B API contract, including asynchronous partial results.
- Preserve purchase dates; never invent a missing warranty start date.
- Add an offline CheckWarranty planning mode (`--plan`).
- Build an independently installable CLI package with a unique module name.
- Test installed CLI distributions in CI.

Live dry-run requests may consume API credits. Use sandbox keys and test serials.
