# Roop eval saha2 (real repo, 2 small tasks)

Same setup as saha1 (fixture /workspace/saha_new at 60b4c45, node:test via the tsx loader, `roop-blind-strict`).
Specs give goal, constraints and done criteria only. Each hidden test fails on the untouched repo and passes with `reference/`.

| id | category | what |
|---|---|---|
| bug-bold-multiline | bug | `removeBoldMarkup` leaves `**` when bold text spans a line break |
| feature-chat-cache-cap | feature | chat message cache: 200 messages per room, 20 rooms LRU |
