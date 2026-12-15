# FIX_LOG: แก้ตาม QA audit 2026-12

Branch `fix/qa-2026-12` (แตกจาก `qa/2026-12-audit` ที่ `05319aa`) ทำตาม `docs/qa_fix_prompt.md`

## Batch 1: Data protection (2026-12-15)

### แก้แล้ว

| id | commit | สรุป | decision |
|---|---|---|---|
| QA-019 | `ac2c52a`, `2788f7d` | scan จับ JWT, `sk-…`, `AIza…`, เบอร์มือถือไทย, password ที่มีสัญลักษณ์, `รหัสผ่าน:`, เลขบัตรประชาชนแบบเว้นวรรค; ไม่นับตัวเลขในค่า hex / uid / ทศนิยมเป็นเลขบัตร | 96 |
| D2 (override) | `52c3410` | `depgraph-upload override <job_id> <file_id> --reason "..."` และ `POST /api/uploads/{job}/files/{file}/override`; เหตุผลไปอยู่ใน `note` ของ version record | 97 |
| QA-025, QA-024 | `dc2f306` | Panel: ปุ่ม Upload ปิดเมื่อมีไฟล์ถูก flag ที่ยังไม่ override พร้อมเหตุผลใต้ปุ่ม; ใส่ override ในแถวของไฟล์; เพิ่มไฟล์ทีละไฟล์และแสดงรายชื่อไฟล์ที่ถูกปฏิเสธพร้อมเหตุผล | 98 |
| D5 | `8e7fe71` | เลข 13 หลักใน `tests/test_upload_store.py` สร้างจากสูตร checksum ตอนรัน (ไม่ rewrite history) | 99 |
| QA-011, QA-020 (ครึ่งแรก) | `390b949` | cancel และ commit ที่ถูกปฏิเสธเพราะข้อมูลอ่อนไหว ลบ `incoming/` + `preview/`; job ที่ plan ค้างไว้ถูกลบ preview เมื่อ upload ถัดไปสำเร็จ; snapshot ของ job ที่ failed นับใน `keep_snapshots` | 100 |

### ผลการตรวจ (หลัง commit `390b949`)

- `uv run pytest -q`: **698 passed, 21 xfailed** (เริ่มต้น 677 passed, 32 xfailed; xfail ที่หายไป 11 ตัว = QA-019 10 ตัว + QA-011 1 ตัว)
- `uv run ruff check .`: ผ่าน; `uv run ruff format --check src tests experiments`: ผ่าน; `uv run mypy`: ผ่าน (69 ไฟล์)
- `npm test` (web): 16 passed; `npm run typecheck`: ผ่าน

### ผลสแกน 419 หน้า Kubernetes (อ่านอย่างเดียว; รายงานเฉพาะชนิดและจำนวน)

| kind | ก่อน | หลัง (จำนวนไฟล์) |
|---|---|---|
| bearer_token | 3 | 3 (2) |
| email_address | 22 | 22 (10) |
| jwt | 0 | 3 (1) |
| private_key | 1 | 1 (1) |
| secret_assignment | 46 | 51 (18) |
| thai_national_id | 4 | 0 |
| รวม | 76 | 80 |

alarm ใหม่ของ `jwt` และ `secret_assignment` คือ token / password ตัวอย่างที่พิมพ์อยู่ในเอกสาร Kubernetes เอง (รูปแบบจริง) จึงเก็บไว้ และใช้ override (decision 97) ได้

### สิ่งที่เลือกเองและเจ้าของควรรู้

1. **commit แรกของ QA-019 (`ac2c52a`) ทำให้ `docs/decisions.md` ว่างเปล่าโดยไม่ตั้งใจ** (script ช่วยเขียนล้มหลังเปิดไฟล์) แก้คืนใน commit ถัดไป `2788f7d` ไม่ได้ rewrite history ตามกฎข้อ 7 ดังนั้นถ้า cherry-pick ให้เอาทั้งสอง commit
2. ที่ `ac2c52a` ชุดทดสอบยังไม่ผ่านทั้งหมด: evidence test ของ QA-020 (`test_a_value_the_scan_misses_stays_in_history_after_the_fix`) ใช้เลขบัตรแบบเว้นวรรคซึ่ง scan ใหม่จับได้แล้ว แก้ใน `52c3410` ให้ส่งค่าผ่าน override ที่ผิดพลาดแทน ทุก commit ตั้งแต่ `52c3410` ผ่านครบ
3. **commit ที่ถูกปฏิเสธเพราะข้อมูลอ่อนไหวจะ cancel job** (เดิมค้างเป็น `planned`) เพราะต้องลบ `incoming/` แล้ว job ไปต่อไม่ได้ ต้องเพิ่มไฟล์ใหม่ใน job ใหม่ หรือ override ก่อน commit; เปลี่ยน test `test_a_file_with_secrets_or_personal_data_is_refused_at_commit` ให้คาด `cancelled`
4. override ทำให้ job ที่ `planned` กลับเป็น `draft` (ต้อง Check / plan ใหม่) และการแทนไฟล์ด้วย bytes ใหม่ล้าง override
5. `VersionRecord.note` เป็นฟิลด์ใหม่ ไม่ถูกเขียนลง JSON เมื่อว่าง ไฟล์ versions และ output ของ G1 เดิมจึงเหมือนเดิมทุก byte ไม่ได้ bump version ของ stage
6. หลัง upload สำเร็จ job เก่าที่ยัง `planned` กลับเป็น `draft` และถูกลบ preview (plan ของมันล้าสมัยอยู่แล้ว) แต่ `incoming/` ยังอยู่ให้ plan ใหม่ได้ DEPENDS job ไม่ทำแบบนี้
7. QA-025 กับ QA-024 อยู่ใน commit เดียวเพราะแก้ส่วนเดียวกันของ `UploadPanel.tsx`
8. ตรวจ panel ใน browser กับสำเนา fixture `mini-commonmark` ใน scratchpad (ไม่แตะ `data/`): ลากไฟล์ 5 ไฟล์ ถูกปฏิเสธ 3 (แสดงชื่อและเหตุผล) เพิ่มได้ 2; ปุ่ม Upload ปิดจนกว่าจะ override แล้วเปิดหลัง Check ใหม่

### ยังเปิดอยู่ (ณ ตอนจบ batch 1)

- D1 purge: รอเจ้าของอนุมัติ design (ดูด้านล่าง: อนุมัติแล้วและสร้างเสร็จ)

### D1 purge (หลังเจ้าของตอบ yes, 2026-12-15)

| id | commit | สรุป | decision |
|---|---|---|---|
| QA-020 (ครึ่งหลัง), D1 | `cd41c06` | `depgraph-upload purge <doc_path> <version> --reason "..."` (dry run เป็นค่าเริ่มต้น, `--yes` เพื่อลบจริง) ลบ history, ไฟล์ใน job folder, แถวใน `cache/llm.sqlite` และ `cache/embeddings.sqlite`; บันทึก `purged_at` / `purge_reason` / `purged_by_job`; rollback ข้ามเวอร์ชันที่ถูก purge ถูกปฏิเสธพร้อมข้อความ | 101 |

- เจ้าของตอบ yes กับคำถามทั้ง 4 ข้อตามที่เสนอ: เก็บแถว LLM cache ของ section ที่ไม่เปลี่ยน, ล้างชื่อและรายการ section ของ record ที่ purge, job รันเฉพาะ g1 และ g5, CLI อย่างเดียว
- ผลตรวจหลัง `cd41c06`: **700 passed, 21 xfailed**; ruff, format, mypy ผ่าน; web 16 passed, typecheck ผ่าน
- สิ่งที่เลือกเอง: การหาแถว LLM ใช้ "บรรทัดยาว 8 ตัวอักษรขึ้นไปของ section ในเวอร์ชันนั้นที่ไม่มีในข้อความที่ยังอยู่" จึงอาจลบแถวเกินเล็กน้อย (มีผลแค่ต้องถาม LLM ใหม่) ไม่ลบขาด; ฟิลด์ purge ของ record เป็นฟิลด์แบน (ไม่ใช่ object) เพราะ Neo4j เก็บ property แบบ map ไม่ได้; ไฟล์ cache ถูก `VACUUM` หลังลบ เพื่อไม่ให้ข้อความค้างในหน้าว่างของไฟล์
- ยังไม่ถึง: embedding ของ term ที่ G4 สกัดจากข้อความ, embedding ของ config อื่น, สำเนานอก repository (ระบุในผล dry run ทุกครั้ง)

## Batch 2: LLM results that can be trusted (2026-12-15)

### แก้แล้ว

| id | commit | สรุป | decision |
|---|---|---|---|
| QA-015, D3 | `59a3467` | stop rule ตรวจซ้ำตอนจบแต่ละ LLM step ของ G3 / G4 (ทั้ง run) เกิน limit = exit 3; `depgraph cache-clean` แสดง (ค่าเริ่มต้น) หรือลบ (`--yes`) แถวที่ parse ไม่ได้หรือ `done_reason` `length` กรองด้วย `--prompt-version` / `--model` ได้; cache key ไม่เปลี่ยน | 102 |
| D8 | `2348325` | คอลัมน์ `base_url` (nullable) ใน `cache/llm.sqlite` เพิ่มด้วย `ALTER TABLE` แถวเก่าเป็น NULL; เก็บเฉพาะ scheme / host / port / path ไม่เก็บ user, password หรือ query | 103 |
| QA-016 | `1036ddd` | G3 / G4 แทนที่ไฟล์ edge / judgement เฉพาะตอน step จบโดยไม่ถูก stop; ระหว่างทำงานมี marker `<stage>.running`; G5 ปฏิเสธ (exit 3, ระบุ stage) เมื่อ marker ค้าง หรือ edge ชี้ไป node ที่ไม่มีแล้ว | 104 |

### ผลการตรวจ (หลัง `1036ddd`)

- `uv run pytest -q`: **704 passed, 19 xfailed**
- ruff check, `ruff format --check src tests experiments`, mypy (70 ไฟล์): ผ่าน

### สิ่งที่เลือกเองและเจ้าของควรรู้

1. test เดิมที่เปลี่ยนเพราะ decision (ระบุใน commit message): `test_def_use_goes_on_at_the_limit` (2 ใน 5 ตอนนี้หยุดตอนจบ step), `test_g3_stop_rule_exits_3` (ข้อความ), `test_an_early_stop_leaves_no_earlier_edges_for_g5` → `test_an_early_stop_keeps_the_previous_files`, และ evidence test ของ QA-015 / QA-016
2. xfail test ของ QA-015 เดิมคาดว่า "server ที่แก้แล้วถูกถามใหม่โดยไม่ต้องทำอะไร" ซึ่งขัดกับ D3 (เก็บ cache แบบเดิม) จึงเขียนใหม่ให้ตรง D3: run แรก exit 3, `cache-clean --yes` ลบ 2 แถว, run ถัดไปถาม server ใหม่ 2 ครั้ง
3. G3 / G4 ไม่มี stage version string จึงไม่มีอะไรให้ bump; ไฟล์ edge ของ run ที่ผ่านไม่เปลี่ยน
4. นิยาม "ผลของ G3 / G4 ไม่ใช่ของ node ปัจจุบัน" = มี edge ที่ปลายข้างใดข้างหนึ่งไม่อยู่ใน `nodes.jsonl` แล้ว (ไม่ใช้ hash ของ nodes ทั้งไฟล์ เพราะ upload round เปลี่ยน nodes แล้ว prune edge ที่เกี่ยวข้องทิ้งตามแบบ ถ้าใช้ hash ทุก upload จะถูกปฏิเสธ)
5. G3 ที่ถูก stop จะไม่เขียนไฟล์ judgement ด้วย (เดิมเขียน) ข้อมูลวินิจฉัยยังอยู่ใน stats

### ยังเปิดอยู่

- Batch 3 (QA-012 slug, D7 whitespace), Batch 4 (upload robustness), Batch 5 (design first: false-alarm metric, QA-023), Batch 6 (design first: delete), Batch 7 (QA-021, CI) ยังไม่เริ่ม

## Batch 3: Identity (2026-12-15)

### แก้แล้ว

| id | commit | สรุป | decision |
|---|---|---|---|
| QA-012 | `5238e8d` | `slug()` ใช้ NFKC และเก็บ combining mark (สระ / วรรณยุกต์ไทย ฯลฯ) หัวข้อไทยที่ต่างกันได้ id ต่างกัน ไม่ใช่ `~2`, `~3` ตามตำแหน่ง; `INGEST_VERSION` เป็น `ingest-v3` | 105 |
| D7 | `87b6f6f` | ปฏิเสธทุกส่วนของ path / ชื่อไฟล์ที่ขึ้นต้นหรือลงท้ายด้วยช่องว่าง พร้อมบอกว่าส่วนไหน ไม่ตัดช่องว่างเงียบ ๆ อีกต่อไป | 106 |

### หลักฐานก่อน commit QA-012 (ตามเงื่อนไขในข้อ Batch 3)

- `tests/test_golden_k8s.py` และ `tests/qa/test_eval_labels.py` (gold id 909 ตัว resolve ได้) ผ่านโดยไม่แก้ไฟล์ test ทั้งสอง
- ingest `../kms-dataset/kubernetes` (commit `81b9dac`, อ่านอย่างเดียว) ลง scratch folder ก่อนและหลังการเปลี่ยน: รายการ unit id ที่เรียงแล้ว 19,433 ตัว **เหมือนกันทุก byte** (ไม่มีหัวข้อที่มีอักขระนอก ASCII ในชุดนี้)

### ผลการตรวจ (หลัง `87b6f6f`)

- `uv run pytest -q`: **714 passed, 18 xfailed**
- ruff check, format check, mypy: ผ่าน; web 16 passed, typecheck ผ่าน

### สิ่งที่เจ้าของควรรู้

1. **id ของหน้าที่มีหัวข้อภาษาไทย (หรือมี combining mark อื่น) เปลี่ยนครั้งเดียว** หน้าเหล่านั้นต้อง ingest ใหม่และตัดสิน DEPENDS ใหม่; หัวข้อละตินที่มีเครื่องหมาย (`café`) ตอนนี้เก็บเครื่องหมายไว้ด้วย (เดิมเป็น `cafe`)
2. `INGEST_VERSION` เปลี่ยน ทำให้ fingerprint ของ corpus เปลี่ยน G0 รอบถัดไปจะ ingest ใหม่ทั้งหมด (id ของหน้า ASCII ไม่เปลี่ยน)
3. `C++` / `C#` ยังได้ `c` เหมือนเดิม เพราะเป็นเครื่องหมายวรรคตอน ไม่ใช่ combining mark (QA-017 ไม่อยู่ในรอบนี้)
4. Upload panel ส่ง path ตามที่พิมพ์ (ไม่ trim แล้ว) เพื่อให้ server บอกเหตุผลเอง
5. test ที่เปลี่ยนเพราะ decision: evidence test ของ QA-012 ใน `tests/qa/test_ids_heading_changes.py` (รวมบรรทัดหนึ่งใน xfail test เดิมที่ยืนยัน id แบบ `ม~2`), `test_good_dest_path` และตาราง A5 ใน `tests/qa/test_upload_names.py`

### ยังเปิดอยู่

- Batch 4 (QA-001, 002, 005–010), Batch 5 (design first), Batch 6 (design first), Batch 7 (QA-021, CI)

## Batch 4: Upload robustness (2026-12-15)

### แก้แล้ว

| id | commit | สรุป | decision |
|---|---|---|---|
| QA-001 | `9dde7f4` | rollback เขียน `step: rollback` ลง `job.json` ก่อนแตะไฟล์ใด ๆ; ถ้า process ตายกลางทาง `recover()` ทำให้ job เป็น `failed` และ knowledge base เป็น `stale` จน rollback ซ้ำ (restore ทุกขั้น idempotent) | 107 |
| QA-002 | `047cf83` | rollback ที่ถูกปฏิเสธเพราะ lock ใน worker เขียน `rollback not started (<เวลา>): ...` ลงใน job; panel หยุด poll เมื่อมี error ใหม่และแสดง error ของ job ที่ยังไม่ `failed` | 108 |
| QA-005, 006, 007 | `565a1e5` | เลขลำดับ job มาจาก `_kb/job_seq` ภายใต้ `LOCK.guard` พร้อมจองโฟลเดอร์; เรียง job และตรวจ "job ที่มาทีหลัง" ด้วยเลขลำดับ ไม่ใช่เวลา; รับเลข 4 หลักขึ้นไป (job 10000 ใช้ได้); id เดิมโหลดได้ทั้งหมด | 109 |
| QA-008 | `020d8f0` | lock บันทึกเวลาเริ่มของ process (`pid_started`); pid ที่ยังมีชีวิตแต่เวลาเริ่มไม่ตรง = เจ้าของ lock ตายแล้ว | 110 |
| QA-009 | `f4e7250` | `cancel` และการเปลี่ยนเป็น `running` ของ worker อ่าน/เขียน `job.json` ภายใต้ guard เดียวกัน; `running` ถูกบันทึกก่อน backup / snapshot | 111 |
| QA-010 | `960cb8b` | plan บอกชื่อหน้าที่ถูกแก้ด้วยมือ และบอกทางที่ใช้ได้จริง (รัน g0 แล้วใส่ไฟล์นั้นใน job เป็น update ของ path เดิม); หลัง g0 plan ตรวจ hash ของแต่ละหน้ากับ version ปัจจุบัน จึงไม่ไปล้มที่ G1 | 112 |

### ผลการตรวจ (หลัง `960cb8b`)

- `uv run pytest -q`: **725 passed, 10 xfailed**
- ruff check, format check, mypy (70 ไฟล์): ผ่าน; web 16 passed, typecheck ผ่าน

### สิ่งที่เลือกเองและเจ้าของควรรู้

1. **QA-009 มีผลข้างเคียง**: crash ระหว่าง backup / snapshot ตอนนี้ทิ้ง `running` ไว้ `recover()` จึงทำให้เป็น `failed` (retry ได้) แทนที่จะค้างเป็น `queued` เหมือนเดิม; retry ถ่าย snapshot ใหม่ (ยังไม่มีอะไรนอกโฟลเดอร์ job เปลี่ยน)
2. **QA-005/6/7**: ทุกครั้งที่ขอ id จะได้เลขใหม่ (จองโฟลเดอร์ทันที) เลขของ job ที่ไม่ได้ save จึงถูกข้าม; ตัวนับไม่ถอยตอน rollback; `kb_picture` ใน QA harness จึงไม่นับไฟล์ `job_seq` (เหมือนไฟล์ lock)
3. **QA-008**: lock ที่ไม่มี `pid_started` (เขียนก่อนการแก้นี้) หรืออ่านเวลาเริ่มไม่ได้ ใช้ pid อย่างเดียวเหมือนเดิม; เวอร์ชันเก่าที่อ่าน lock ใหม่จะเห็น field ที่ไม่รู้จักและถือว่า lock เสีย (ไม่มีใครถือ) จึงไม่ควรรันสองเวอร์ชันบน knowledge base เดียวกัน
4. **QA-010**: เลือกแก้ที่ข้อความ + ตรวจที่ plan แทนการเพิ่มคำสั่งใหม่; หน้าที่เพิ่มด้วยมือ (ไม่มี version record) ไม่ถูกตรวจในขั้นนี้; การลบ `state.json` ด้วยมือ (อีกครึ่งของ lead A9) ไม่เปลี่ยน
5. **QA-002**: การเปลี่ยนใน panel ตรวจด้วย typecheck และ web test เท่านั้น ยังไม่ได้ลองใน browser
6. test เดิมที่เปลี่ยนเพราะ decision (ระบุใน commit message): `test_job_ids_count_up_and_sort_by_time` → `..._by_sequence`, `test_crash_while_copying_the_snapshot_then_retry`, `test_a_hand_edit_is_caught_at_plan` (ข้อความ), `kb_picture` ใน harness และ evidence test ของ QA-001, 002, 005, 007, 008, 010

### ยังเปิดอยู่

- Batch 5 (design first: false-alarm metric; QA-023), Batch 6 (design first: delete), Batch 7 (QA-021, CI)

## Batch 5: Evaluation (2026-12-15)

### D4 false alarms: design อย่างเดียว รอเจ้าของตอบ

- `docs/false_alarm_metric.md` (commit `93a0d46`) ยังไม่ได้สร้างโค้ด และไม่ได้รันอะไรบน `test`
- ข้อเสนอหลัก: เลือก cut-off บน dev ให้ค่าเฉลี่ย recall ต่อ event ≥ 0.8; คะแนนที่เทียบข้าม event ได้มีแค่ `e5` (cosine); `bm25`, `rrf`, graph และ dest เทียบไม่ได้ จึงรายงานทั้งแบบ top-k (A) และแบบ top-k ที่กรองด้วยคะแนน e5 (B); รายงานบน event ที่ไม่มี gold (37 ตัวบน dev): จำนวน section ที่ flag ต่อ event และสัดส่วน event ที่ไม่ flag เลย
- คำถามถึงเจ้าของ 3 ข้อ อยู่ท้ายเอกสาร

### แก้แล้ว

| id | commit | สรุป | decision |
|---|---|---|---|
| QA-023 | `0c043da` | stats ของทุก stage และ `summary.json` ของ impact มี `code_commit`, `dataset_commit`, `labels_sha256`, `config_sha256`; path เขียนแบบ relative กับ repository | 113 |

### ผลการตรวจ (หลัง `0c043da`)

- `uv run pytest -q`: **729 passed, 10 xfailed**
- ruff check, format check, mypy: ผ่าน
- รัน `experiments/run_impact.py` (bm25 อย่างเดียว, split `dev`, เขียนลง scratch folder): ได้ทั้ง 4 field และ `corpus` เป็น path relative; recall@50 = 0.8019 เท่ากับผลที่ commit ไว้วันที่ 2026-12-11

### สิ่งที่เจ้าของควรรู้

1. `labels_sha256` ของ stage = hash ของไฟล์ holdout (ป้ายของการวัด link); ของ impact = hash รวมของ `index.jsonl` และ `expected.json` ของ split นั้น (แก้ document ไม่ทำให้เปลี่ยน แก้ป้ายทำให้เปลี่ยน)
2. commit ที่มี tracked file ถูกแก้จะต่อท้ายด้วย `+dirty`
3. **ยังมี path แบบ absolute ที่มีชื่อ user อยู่**: `summary.json` ที่ commit ไว้แล้วใน `experiments/impact/results/` (ไม่ได้เขียนทับผลเก่า), `manifest.json` ของ corpus (`dataset.root`) และ `runs/<run_id>/config.json` (ไฟล์ output ที่การแก้นี้ไม่ได้ระบุ)
4. ไม่มี xfail test สำหรับ QA-023 (findings บอกว่าต้องรอ decision เรื่อง field); เพิ่ม test ใหม่ใน `tests/qa/test_provenance.py` และ `tests/test_impact_audit.py`

### ยังเปิดอยู่

- D4 (รอคำตอบเรื่อง design), Batch 6 (design first: delete), Batch 7 (QA-021, CI)

### D4 สร้างแล้ว (เจ้าของอนุมัติ design ตามที่เขียน, 2026-12-15)

| id | commit | สรุป | decision |
|---|---|---|---|
| D4 | `e5029ee` | `experiments/impact/false_alarms.py`; `run_impact.py --target-recall 0.8` (เฉพาะ dev) เลือก cut-off แล้วเขียน `cutoffs.json` และ `false_alarms` ใน `summary.json`; `--cutoffs <file>` ใช้ cut-off ที่ตรึงไว้; `report.md` มีตาราง false alarm | 114 |

- ผลการตรวจ: `uv run pytest -q` **738 passed, 10 xfailed**; ruff, format check, mypy ผ่าน (mypy ของ `experiments/impact` และ `run_impact.py` ก็ผ่าน)
- รันจริงบน dev ด้วย bm25 อย่างเดียว (เขียนลง scratch folder): bm25/full ต้อง top 50, bm25/diff ต้อง top 29 จึงได้ recall 0.8 และ flag 50 / 29 section ในทุก event ที่ไม่มี gold (37 event) ตามที่คาด: วิธีที่เทียบได้แค่อันดับบอก "ไม่มีผลกระทบ" ไม่ได้
- กฎ `score` และ `gate` ยังไม่ได้รันกับข้อมูลจริง เพราะการโหลด embedding model อาจเขียน query vector ใหม่ลง `cache/` (กฎห้ามเขียน); ตรวจด้วย test ที่คำนวณมือแล้ว
- ต่างจาก design เล็กน้อย: ตาราง false alarm ใน `report.md` เป็นตารางแยก (หนึ่งวิธีมีได้ 2 กฎ) แทนการเพิ่ม 2 คอลัมน์ในตาราง recall
- ไม่มีอะไรรันบน `test`; การเลือก cut-off บน split อื่นนอกจาก dev ถูกปฏิเสธ

## Batch 6: Delete a document (D6) (2026-12-15)

### design อย่างเดียว รอเจ้าของตอบ

- `docs/delete_design.md` (commit `43011f4`) ยังไม่ได้สร้างโค้ด
- สรุปข้อเสนอ: การลบเป็นรายการ `deletes` ใน upload job (job เดียวเพิ่มหน้าใหม่และลบหน้าเก่าได้), มี `replaced_by` ได้; plan แสดง section ที่หายไป, link จากหน้าอื่นที่จะเสีย, DEPENDS / RELATED ที่จะถูกตัด; ไม่เพิ่ม record ใหม่ แต่ version ปัจจุบันถูกตั้ง `is_current: false` พร้อม `deleted_at`, `deleted_by_job`, `delete_reason`, `replaced_by` และย้ายไฟล์ไป `_kb/history/`; G1 ไม่ต้องแก้ (Version node ตามมาจาก Document ที่มีอยู่); rollback ใช้กลไกเดิมผ่านรายการ `deleted` ใน backup manifest; upload ใหม่ที่ path เดิมเป็น version ถัดไป; purge ลบทุก version ของเอกสารที่ถูกลบได้ และหลัง purge rollback ของ job ที่ลบถูกปฏิเสธ (กฎ D1 เดิม)
- คำถามถึงเจ้าของ 2 ข้อ อยู่ท้ายเอกสาร

### ยังเปิดอยู่

- D6 (รอคำตอบ), Batch 7 (QA-021, CI)

## Batch 7: Viewer and housekeeping (2026-12-15)

### แก้แล้ว

| id | commit | สรุป | decision |
|---|---|---|---|
| QA-021 | `f00ab79` | viewer ที่ bind กับ loopback ตอบทุก route `/api/` (รวม `/api/docs`, `/api/openapi.json`) เฉพาะ Host ที่เป็น loopback; อื่น ๆ ได้ 403 | 115 |
| CI | `45c4d9f` | `.github/workflows/ci.yml`: ruff check, format check (เฉพาะ `src tests experiments index.py`), mypy, pytest (ไม่มี extra `embed`, มี `viz`), web typecheck + unit test | 116 |

### Vercel ตรวจอย่างไร

- ค่าเริ่มต้นของ `Settings.host` คือ `127.0.0.1` บน Vercel ก็เช่นกัน ถ้าไม่แก้ check จะเปิดและทุก request จะได้ 403; `index.py` (entry ของ Vercel) จึงสร้าง app ด้วย host `0.0.0.0`
- test `test_the_vercel_entry_point_answers_its_own_domain` โหลด `index.py` จริงแล้วขอ `/api/openapi.json` ด้วย `Host: kms-viewer.vercel.app` ได้ 200; เมื่อเอา `index.py` เดิมกลับมา test นี้ fail (ตรวจแล้ว)
- **ยังไม่ได้ deploy จริงบน Vercel** (ต้อง push)

### CI ตรวจอย่างไร

- รันขั้น Python ของ workflow ซ้ำใน environment ใหม่ที่ไม่มี extra (scratch folder, ไม่แตะ `.venv` ของโปรเจกต์): 746 passed, 9 xfailed, ไม่มี skip; ruff, format check, mypy ผ่าน
- พบระหว่างตรวจ: mypy ต้องมี `uvicorn` (extra `viz`) จึงใส่ `--extra viz`; `ruff format --check .` fail ที่ `docs/references_design.md` จึงจำกัดเป็นโฟลเดอร์โค้ด
- test ที่คาดว่าจะ skip บน GitHub: `tests/qa/test_eval_labels.py` (ไม่มี `../kms-dataset`); `tests/test_tokenizer_qwen.py` ดาวน์โหลด tokenizer (~11 MB) และ skip เฉพาะเมื่อเข้า Hugging Face ไม่ได้
- **ยังไม่ได้รันบน GitHub** (ต้อง push) ดังนั้นโค้ดเฉพาะ Linux (`fcntl` ใน lock guard, `/proc` ของ decision 110) จะถูกรันครั้งแรกที่นั่น

## D6: ลบเอกสาร (2026-12-15)

- `5b784f9` D6 (decision 117): upload job มี `deletes` (path, reason ต้องมี, `replaced_by` ไม่บังคับ); job ที่มีแต่การลบก็ได้
  - เพิ่มได้ทาง CLI `depgraph-upload delete`, API `POST/DELETE /api/uploads/{job}/deletes` และส่วน "Delete a page" ใน panel
  - plan แสดง section ที่หายไป, link จากหน้าอื่นที่จะเสีย (แสดงรายการ ไม่ปฏิเสธ ตามที่เจ้าของเลือก), จำนวน DEPENDS / RELATED ที่หลุด
  - commit สำรองไฟล์ไว้ใน `backup/docs/` และ `history/` แล้วลบออกจาก `docs/`; rollback คืนไฟล์ได้
  - version record เดิมได้ `deleted_at`, `deleted_by_job`, `delete_reason`, `replaced_by`; upload ใหม่ที่ path เดิมนับ version ต่อ; purge นับ job ที่ลบด้วย
  - ต่างจาก design: panel แสดงรายการลบในส่วนของตัวเอง ไม่ใช่แถวในตารางไฟล์
- `13b3255` แก้จาก review: plan ล่ม (`TypeError`) เมื่อลบหน้าใน run ที่มีไฟล์ DEPENDS / RELATED เพราะนับ edge ด้วย set ของ model; เพิ่ม test ที่จับได้; form ลบไม่ล้างค่าเมื่อ server ปฏิเสธ
- ผล: **758 passed, 9 xfailed**; ruff, format check, mypy, web test และ typecheck ผ่าน; ตรวจ panel ใน browser กับ server ชั่วคราว (fake stages) จนถึง result
- ไม่ได้ทำ: ไม่มี "undelete" นอกจาก rollback หรือ upload ใหม่; ไม่แก้ link ในหน้าอื่นให้อัตโนมัติ; rollback ผ่าน panel ตรวจด้วย test เท่านั้น

## สรุปสุดท้าย (2026-12-15)

- **ผลรวม**: baseline 677 passed, 32 xfailed → **758 passed, 9 xfailed** (หลัง `13b3255`)
- xfail ที่เหลือ 9 ตัว เป็นของ finding ที่ไม่อยู่ในรอบนี้ทั้งหมด: QA-003 (1), QA-013 (1), QA-014 (1), QA-017 (5), QA-018 (1); QA-022 ไม่มี xfail (ต้องแก้ใน `kms-dataset`)
- แก้แล้ว: QA-001, 002, 005, 006, 007, 008, 009, 010, 011, 012, 015, 016, 019, 020, 021, 023, 024, 025 และ D1–D8 (decision 96–117); สถานะต่อ id อยู่ในคอลัมน์ใหม่ของ `docs/qa/findings.md`
- **ยังไม่ได้ทำ**: QA-003, 013, 014, 017, 018, 022 (ไม่อยู่ในรอบนี้)
- ทำไม่ได้หรือยังไม่ได้ตรวจ: ไม่ได้ push (ทั้ง CI และ Vercel ยังไม่รันจริง); กฎ `score` / `gate` ของ D4 ยังไม่รันกับข้อมูลจริง (อาจเขียน `cache/`); การเปลี่ยนใน panel ของ QA-002 ตรวจด้วย test เท่านั้น; ไม่มี LLM จริงหรือ Neo4j จริงในการตรวจใด ๆ

### คำสั่งตรวจซ้ำ

```powershell
uv run pytest -q
uv run ruff check .
uv run ruff format --check src tests experiments index.py
uv run mypy
npm --prefix web test
npm --prefix web run typecheck
```
