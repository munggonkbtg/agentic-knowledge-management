# รายงาน QA: agentic-knowledge-management (ธันวาคม 2026)

Branch `qa/2026-12-audit` · ทดสอบบน Windows 11, Python 3.11.14, uv 0.9.17 · ไม่มีการเรียก LLM จริงหรือ Neo4j จริง
ทุกการทดสอบใช้ fake ของ test suite (scripted `httpx` client, fake Neo4j driver, fixed vectors, `RunStage` double)

---

## สรุปหนึ่งหน้าสำหรับเจ้าของโปรเจกต์

พบข้อบกพร่องที่ยืนยันแล้ว **24 ข้อ** (QA-001 ถึง QA-025 ไม่มี QA-004) จากทั้งหมด 46 leads: High 5 ข้อ, Medium 12 ข้อ,
Low 7 ข้อ ไม่มีข้อใดระดับ Critical. 19 ข้อมี test ใน `tests/qa/` ที่เขียนตามพฤติกรรมที่ถูกต้องและติด
`xfail(strict=True)` ไว้: วันที่แก้เสร็จ test จะเปลี่ยนเป็นสีแดง ให้ลบ marker ออก. QA-020 และ QA-022 มี test ที่ตรึงพฤติกรรมปัจจุบันไว้ ส่วน QA-023 บันทึกจากการอ่านโค้ดและไฟล์ผลลัพธ์ และ QA-024, QA-025 (หน้าจอ Upload) บันทึกจากการทดสอบด้วยมือใน Chrome. รายละเอียดทุกข้ออยู่ใน
[findings.md](findings.md) และทุก lead (ทั้งที่ยืนยันและที่หักล้างได้) อยู่ใน [hypotheses.md](hypotheses.md)

### 5 อย่างที่ควรแก้ก่อน และเหตุผล

1. **QA-015 คำตอบ LLM ที่ parse ไม่ได้ถูก cache ไว้ตลอดไป** (High). stop rule ของ G3/G4 ตรวจแค่ครั้งเดียวที่ call
   ที่ 100. ถ้า server เริ่มตอบเพี้ยนหลังจากนั้น run ยังจบด้วย exit 0 และคำตอบเสียถูกเก็บใน `cache/llm.sqlite`.
   run ถัดไปใช้คำตอบเสียจาก cache โดยไม่ถาม server ที่ซ่อมแล้ว. ผลคือกราฟ DEPENDS และตัวเลข RQ ผิดแบบเงียบ ๆ
   และแก้ได้เฉพาะลบแถวใน sqlite ด้วยมือ
2. **QA-019 (+QA-020) ตัวสแกน secret และข้อมูลส่วนบุคคลพลาดรูปแบบที่พบบ่อย** (High). เลขบัตรประชาชนที่เขียนแบบเว้นวรรค
   (แบบที่พิมพ์บนบัตร), password ที่มีสัญลักษณ์, `รหัสผ่าน:`, JWT, key แบบ `sk-`/`AIza`, เบอร์มือถือไทย ผ่านไปได้หมด.
   ในทางกลับกันมี false alarm 76 จุดบนหน้า K8s สาธารณะ (เช่นตัวเลขใน hash ถูกนับเป็นเลขบัตร). กฎองค์กรห้ามข้อมูลส่วนบุคคล
   และเมื่อหลุดเข้าไปแล้ว (QA-020) ไม่มีคำสั่งลบค่านั้นออกจากทุกสำเนา (`_kb/history/`, job folders, LLM cache, Neo4j)
3. **QA-001 process ตายระหว่าง rollback ทำให้ KB ผสมแต่สถานะบอก `in_sync`** (High). `docs/` เป็นของเก่า แต่ run folder
   ที่กราฟใช้เป็นของใหม่ ระบบไม่เตือนและยังรับ upload ใหม่. ผู้ใช้จะเห็นกราฟที่ไม่ตรงกับเอกสารโดยไม่รู้ตัว
4. **QA-012 หัวข้อภาษาไทยทำให้ section id ขึ้นกับตำแหน่ง** (Medium แต่โดนบ่อยมากกับข้อมูลภาษาไทย). `slug()` ตัดสระและ
   วรรณยุกต์ทิ้ง (`มี`, `มิ`, `ม` กลายเป็น `ม` เหมือนกัน) แล้วแยกด้วย `~2`, `~3` ตามลำดับ. เพิ่ม section เดียวด้านบน
   ทำให้ section ที่ไม่ได้แก้ถูกรายงานว่าเปลี่ยน, DEPENDS ถูกลบแล้วถาม LLM ใหม่ และ diff ของ RQ3 มี noise
5. **QA-018 หน่วยความจำของ G2 โตเป็นกำลังสองของจำนวน section** (High เมื่อขยาย). วัดได้ 330 MB ที่ 4,158 sections (K8s)
   ประมาณ ~33 GB ที่ 10 เท่า ซึ่งเกินเครื่อง 16–32 GB. นี่คือกำแพงแรกเมื่อ KB โตขึ้น

ถัดมาที่ควรดู: QA-005 (นาฬิกาถอยหลังทำให้ rollback ลบเวอร์ชันใหม่กว่า), QA-016 (G5 หลัง G4 ล้มยังผ่าน check),
QA-021 (viewer ตอบทุก Host header ทำให้อ่านข้อความผ่าน DNS rebinding ได้), QA-008 (LOCK ติดตายหลัง restart)

### สิ่งที่ไม่ได้ทดสอบ และเหตุผล

- **LLM จริง**: ไม่ได้รับอนุญาต (Neo4j จริงได้รับอนุญาตเมื่อ 2026-12-15 และใช้ใน campaign G แล้ว). จึงยังไม่รู้ว่าโมเดลจริงทำตามคำสั่งที่ฝังใน
  เอกสารหรือไม่ (C3) และยังไม่ได้วัดเวลาต่อ call (D2) ทำให้ตารางขยายมีแค่จำนวน call ไม่มีเวลา
- **embedding จริงบน GPU**: ใช้ vector สุ่มวัดหน่วยความจำแทน
- **ข้อจำกัด path 260 ตัวอักษรของ Windows**: เครื่องนี้เปิด `LongPathsEnabled=1` จึงทดสอบไม่ได้ คำนวณได้ว่า path
  ใน preview ยาวได้ ~292 ตัวอักษร ซึ่งเกิน 260 บน Windows ที่ไม่ได้เปิด
- **macOS จริง**: จำลองชื่อไฟล์ NFD บน NTFS แทน
- **การ crash ระดับ OS จริง (kill -9, ไฟดับ)**: จำลองด้วย `BaseException` ที่จุดรอยต่อ และ pid ที่ตายแล้ว
- **campaign G ส่วนที่ไม่ได้ลอง**: stage ที่ exit 3 และ 4 (ทำไม่ได้อย่างปลอดภัยถ้าไม่มี LLM), ฐานข้อมูลเข้าไม่ถึง (ต้องเขียน env
  file ชั่วคราว ซึ่งห้าม), ไฟล์ job ถูกเขียนทับระหว่างอ่าน และไฟล์ถูกเปิดค้างระหว่าง rollback, ช่วงกราฟว่างตอน G5 ที่ขนาด K8s
- **split `test` ของข้อมูลประเมิน**: อ่าน label เพื่อตรวจว่า id resolve ได้เท่านั้น ไม่ได้รันวิธีใดเพื่อเลือกค่า

### สิ่งที่ต้องให้คนตัดสินใจ

1. **การลบข้อมูลส่วนบุคคล vs. การ rollback** (QA-020): ประวัติทุกเวอร์ชันถูกเก็บไว้เพื่อ rollback. ถ้าต้องลบค่าหนึ่งออกให้หมด
   rollback ข้ามเวอร์ชันนั้นจะทำไม่ได้. ต้องเลือกว่าอะไรสำคัญกว่า และจะมีคำสั่ง purge หรือไม่
2. **false alarm ของตัวสแกน** (QA-019): commit ปฏิเสธไฟล์ที่ถูก flag ทุกไฟล์ (422). หน้า K8s สาธารณะสูงสุด 32 หน้าจึง upload
   แบบไม่แก้ไม่ได้. จะมี allow-list หรือ override ที่มีคนรีวิวหรือไม่
3. **กฎช่องว่างในชื่อ path** (A5): ตอนนี้ช่องว่างหน้าและหลัง path ถูกตัด แต่ช่องว่างกลาง path (`a/ x.md`) ถูกเก็บไว้
   และชื่อไฟล์ `"x.md "` ถูกปฏิเสธ. ควรเป็นกฎเดียวกัน
4. **ลบ / เปลี่ยนชื่อ / ย้ายหน้า** (A10): ยังไม่มีในระบบ upload. ต้องการหรือไม่
5. **เลขบัตรใน test เดิม** (O3): `tests/test_upload_store.py` บรรทัด 133, 134 และ 140 มีตัวเลข 13 หลักที่ผ่าน checksum.
   ไม่รู้ว่าเป็นของใครหรือไม่. แนะนำให้สร้างจากสูตรตอนรันแทน (ไม่ได้แก้เอง เพราะกฎห้ามแก้ test เดิม)
6. **base_url ไม่อยู่ใน cache key** (decision 57): ตั้งใจไว้ แต่ server สองเครื่องที่ใช้ชื่อโมเดลเดียวกันจะใช้คำตอบร่วมกัน
   และไม่มีบันทึกว่า server ไหนตอบ. ยืนยันว่ายอมรับความเสี่ยงนี้หรือไม่

---

## Baseline (Phase 0)

| รายการ | ผล |
|---|---|
| `uv sync --extra embed --extra viz` | ok |
| `pytest -q` ก่อนเริ่ม | 587 passed |
| coverage | 94% |
| `ruff check` | clean |
| `ruff format --check` | **exit 1** ที่ `docs/references_design.md` (โค้ด Python ในไฟล์ markdown) |
| `mypy` (src + experiments, 69 ไฟล์) | clean ทั้งก่อนและหลัง |
| web: `npm ci`, vitest 15 tests, typecheck, build | ok, 0 vulnerabilities |
| CI ใน repo | ไม่มี |
| 3 test ที่ "fail" ใน pytest cache | เป็น cache เก่า: test 2 ตัวถูกเปลี่ยนชื่อ และอีก 1 parameter ไม่เคยถูก commit |

รายละเอียด: [00_baseline.md](00_baseline.md). แผนที่ระบบและ invariants I1–I20: [01_system_map.md](01_system_map.md).
แผนการทดสอบ: [02_test_plan.md](02_test_plan.md). บันทึกดิบ: [_worklog.md](_worklog.md)

## ความสมบูรณ์ของข้อมูล (kms-dataset และโฟลเดอร์ที่ห้ามเขียน)

- `kms-dataset` hash ก่อนเริ่ม หลัง Phase 1 หลัง campaign F และหลัง campaign G (ครั้งสุดท้าย 2026-12-15 16:29): **เหมือนกันทุกครั้ง** (HEAD `81b9dac`, git status สะอาด)
  ดู [kms_dataset_hashes.txt](kms_dataset_hashes.txt)
- `data/`, `output/`, `runs/`, `cache/`, `judge_check/`, `model_check/` ใน repo: fingerprint (path, ขนาด, mtime)
  ก่อนและหลัง **เหมือนกัน** (`e0ca32d9…`)
- ไม่มีการแก้ไฟล์ใน `src/`, `experiments/`, `prompts/`, `config/`, `web/src/` และไม่ได้แก้ test เดิม.
  mutation test ของ metric ทำบน**สำเนา**ของ `harness.py` ใน temp folder
- ไฟล์ที่เปลี่ยนนอก `docs/qa/` และ `tests/qa/`: `pyproject.toml` และ `uv.lock` (เพิ่ม `hypothesis` เป็น dev dependency
  ตามที่เจ้าของอนุมัติ)

## Campaign A: upload service (crash, race, lock)

state machine ของ hypothesis (upload / depends / rollback / retry / decide) ไม่พบการละเมิด invariant ใน process เดียว.
ปัญหาอยู่ที่รอยต่อกับโลกภายนอก:

- crash ระหว่าง rollback → **QA-001**. รอยต่ออื่นทั้งหมด (ระหว่างไฟล์ของ commit, หลังเขียน versions, ระหว่าง copy
  snapshot, ใน g1/g2/g5, ระหว่าง rmtree กับ copytree) กู้คืนได้ถูกต้อง
- error บน worker thread ของ API → **QA-002**
- เวลาและ id ของ job → **QA-005** (นาฬิกาถอยหลัง), **QA-006** (สอง process ในวินาทีเดียวกัน), **QA-007** (job ที่ 10000)
- LOCK และ cancel → **QA-008** (pid ถูกใช้ซ้ำหลัง restart), **QA-009** (cancel ระหว่าง snapshot)
- การแก้ `docs/` ด้วยมือ → **QA-010** (คำแนะนำในข้อความพาไปสู่ G1 fail)
- พื้นที่ดิสก์ → **QA-011** (preview ~46 MB และ snapshot ~120 MB ต่อ job ที่ทิ้งหรือ fail ที่ขนาด K8s ไม่ถูกลบ)
- file id ที่ต่างกันแค่ตัวพิมพ์ → **QA-003** (Low, ต้องใช้ client ที่ทำเอง)

## Campaign B: id, Unicode, markdown

- **QA-012**: `slug()` ตัด combining marks (ไทย ญี่ปุ่น เทวนาครี) และ `+#` ทิ้ง ทำให้ id ซ้ำกันแล้วต้องแยกด้วยตำแหน่ง
- **QA-013**: ชื่อไฟล์ NFD (จาก macOS รุ่นเก่าหรือ zip) อัปเดตไม่ได้เลย, **QA-014**: ไฟล์ที่ต่างกันแค่ตัวพิมพ์ใน `docs/`
  บล็อกทั้งสองหน้า
- หักล้างได้: fuzz markdown 3,300 เอกสาร (fence, front matter เสีย, quote, list, HTML, `\r`, BOM, shortcode)
  ไม่ crash, id ไม่ซ้ำ, parent มีจริง, section ครอบเนื้อหาครบ. การเปลี่ยนแค่ title ใน front matter
  ทำให้ section ถูกส่งเข้ารอบ DEPENDS ตามที่ควร. ข้อสังเกต: หน้าเดียวที่มี 10,000 หัวข้อใช้ 21.6 วินาที (โตแบบกำลังสองต่อหน้า)

## Campaign C: stage, cache, LLM

- **QA-015**: คำตอบเสียหลัง stop check ผ่านและถูก cache ตลอดไป
- **QA-016**: G4 ลบไฟล์ cross DEPENDS ก่อน call แรก ถ้า LLM ล่ม G5 จะโหลดกราฟที่ไม่มี cross DEPENDS และผ่าน check
- **QA-017**: `normalise_term` รวม `C++`/`C#`/`C` และคำไทยที่ต่างแค่สระเป็นคำเดียว → candidate ของ G4 เกินจริง
- หักล้างได้: fingerprint และ cache key ครอบทุก setting ที่มีผลต่อ output (device ตั้งใจไม่ใส่);
  corpus เหมือนกันทุก byte ภายใต้ hash seed ต่างกัน; G5 ที่ batch ซ้ำถูกจับได้ด้วย count check และรันใหม่ซ่อมได้
- prompt injection (C3): กับ fake model ที่ "เชื่อฟัง" คำสั่งที่ฝังในเอกสารพร้อม quote ตัวเองผ่าน evidence check ได้.
  ต้องทดสอบกับโมเดลจริงเพื่อรู้ความเสี่ยงจริง
- threshold (C8, อ่าน `output/` อย่างเดียว): cosine อัดกันอยู่ใน [0.78, 0.975]; เลื่อน threshold 0.02 ทำให้ edge
  ลด 4 เท่า. ค่า `top_k:5` ที่ใช้อยู่หลีกเลี่ยงปัญหานี้แล้ว

## Campaign D: ตารางการขยาย

วัดบนเครื่องนี้ (16 GB RAM) ด้วย fake แล้วคาดการณ์ 10x และ 100x. ตารางเต็มอยู่ใน [03_scale.md](03_scale.md)

| ปริมาณ | 6 sections | 419 หน้า (K8s) | 10x | 100x | การโต |
|---|---|---|---|---|---|
| sections | 6 | 4,158 | 41.6k | 416k | linear |
| เวลา ingest (G0) | 0.02 s | 7.5 s | ~75 s | ~13 นาที | linear |
| **RAM ของ G2 similarity** | <1 MB | **330 MB** | **~33 GB** | ~3.3 TB | **กำลังสอง** (QA-018) |
| เวลา G2 similarity | <0.1 s | 4.3 s | ~7 นาที | ~12 ชั่วโมง | กำลังสอง |
| คู่ของ G3 (window 5) | 6 | 27,212 | 272k | 2.7M | linear |
| snapshot ต่อการ upload | — | ~120 MB | ~1.2 GB | ~12 GB | linear ทุกครั้งที่ upload |

สิ่งที่พังก่อน: G2 ที่ประมาณ 10 เท่า, ถัดมาคือเวลา LLM ของ G3/G4 (จำนวน call โตแบบ linear แต่ไม่รู้เวลาต่อ call),
แล้วจึงเป็นดิสก์ของ snapshot

## Campaign E: ข้อมูลส่วนบุคคลและการเปิดเผย

- **QA-019**: ตัวสแกนพลาด 7 รูปแบบที่พบบ่อย และ false alarm บนตัวเลขใน hash/uid. ทุกค่าที่ใช้ทดสอบสร้างตอนรัน
  (ต่อ string, เลขบัตรสร้างจากสูตร checksum ด้วย seed คงที่) ไม่มีค่าจริงในไฟล์ใด
- **QA-020**: upload ที่ถูกปฏิเสธยังทิ้งค่าไว้ใน `incoming/` และ `preview/` ของ job; ค่าที่สแกนไม่เจอยังอยู่ใน
  `_kb/history/` หลังแก้หน้าแล้ว
- **QA-021**: route อ่านของ viewer (`/api/node` ที่คืนข้อความเต็ม, `/api/graph`, `/api/search`, `/api/runs`) ไม่ตรวจ
  Host header ต่างจาก route upload ที่ตรวจครบ. security header (CSP, X-Frame-Options, nosniff, no-store) มีครบ

## Campaign F: ความถูกต้องของการประเมิน

- gold id ทั้ง 909 units ของ 445 events resolve ได้ทั้งหมด (dev 130, test 315) ตรึงไว้ใน test
- **ภัยต่อความถูกต้อง (F5)**: 122 events (dev 37, test 85) ไม่มี gold และถูกข้ามตอนคิดคะแนน จึงไม่มีการวัด false alarm
  เมื่อ upload ที่ไม่กระทบอะไร. วิธีที่ flag หน้าเยอะ ๆ จึงไม่ถูกลงโทษ
- `src/` อ่าน `eval/` ผ่าน `dataset.holdout` เท่านั้น
- **QA-022** (dataset): 2 จาก 388 masks ของ RQ1 (dev 1, test 1) ยังมีลิงก์พี่น้อง `page/#fragment` ไปหน้าเดียวกัน
  ทำให้เป้าหมายที่ซ่อนยังเห็นได้. check การรั่วของ G1 ใช้กฎ exact-href เดียวกันจึงมองไม่เห็น
- **QA-023**: stats และ `summary.json` ไม่บันทึก commit ของโค้ด, commit ของ dataset หรือ hash ของ label/config.
  `summary.json` เก็บ absolute path ที่มีชื่อ user ของ Windows ผู้เขียน
- metric (recall@k, precision@k, doc_recall@k, RR, RRF) ตรงกับค่าที่คำนวณด้วยมือ. mutation 7 จุดบนสำเนาของ
  `harness.py` ถูก test จับได้ทั้ง 7 (control ที่ไม่ mutate ผ่าน)

## Campaign G: viewer และหน้าจอ Upload ที่รันจริง (Chrome บนเครื่องนี้)

ใช้ server จริง, stage subprocess จริง และ Neo4j จริง. dataset ชั่วคราวสองชุด: `qa-viewer-01` (สำเนา mini-commonmark,
เปิด upload) และ `qa-viewer-02` (สำเนาหน้า kubernetes_test, อ่านอย่างเดียว). config ชั่วคราวอยู่ใน `<repo>/qa_scratch/`
เพื่อให้โปรแกรมอ่าน `.env` เองโดยไม่ต้องคัดลอก. **ข้อต่างจากที่สั่ง**: G2 ใช้ embedding model ที่มีใน cache อยู่แล้ว
(`Qwen/Qwen3-Embedding-0.6B`, offline, CPU) ไม่ใช่ค่าเริ่มต้นของโปรเจกต์ และตั้ง LLM base URL เป็น port ที่ปิดอยู่
เพื่อไม่ให้มี LLM call จริง. ไม่ได้ใช้ entry ใน `.claude/launch.json` ที่ชี้ไป `config/data.yaml`

**จำนวน node ใน Neo4j ต่อ `run_id`** (กฎข้อ 5)

| เวลา | data-01 | qa-viewer-01 | qa-viewer-02 |
|---|---|---|---|
| ก่อนเขียนครั้งแรก | 197 | – | – |
| หลัง G5 ของ run ทดสอบ | 197 | 18 | 194 |
| ก่อนลบ (จบการทดสอบ) | 197 | 33 | 194 |
| หลังลบ run `qa-` ด้วย `neo4j_store.delete_run` | 197 | – | – |

ไม่ได้ลบหรือโหลดซ้ำ run ของเจ้าของ. ลบ run `qa-` ทั้งสองแล้ว (ไม่มี finding ที่ต้องเก็บไว้เป็นหลักฐาน)

- **G1 ฝั่งอ่าน**: run picker, search (heading, ข้อความ, อักขระ regex เป็นตัวอักษรธรรมดา, คำไทย), รายละเอียด node ทำงานถูก.
  run ที่ไม่มีอยู่ → กราฟว่าง 200, node ที่ไม่มี → 404, `limit` 0 / -5 / 99999 → 422, `q` ว่างหรือ 5000 ตัว → 422.
  ข้อสังเกต UX: หน้าเปิดที่ run ของเจ้าของ (`data-01`) แต่ปุ่ม Upload เป็นของ `qa-viewer-01` (panel เขียนว่า "into run …" ไว้)
- **G2 happy path**: หน้าใหม่ + update (คำแนะนำ "Use as update" ทำงาน), plan, commit (stepper ~40 วินาที), ผลลัพธ์บนจอ
  ตรงกับ `job.json`, `state.json`, `versions.jsonl`, `docs/` และ Neo4j (18 → 25). rollback: `docs/` ตรงกับ fixture ทุก byte,
  `in_sync`, Neo4j กลับเป็น 18
- **G3 unhappy paths**:
  - **QA-024** (Low): เลือก 5 ไฟล์พร้อมกัน ไฟล์แรกที่ถูกปฏิเสธ (ใหญ่เกิน 5 MB) ทำให้ไฟล์ที่เหลือหายไปเงียบ ๆ และข้อความไม่บอกชื่อไฟล์
  - **QA-025** (Low): ไฟล์ที่ถูก flag ว่ามี secret ยังกด Upload ได้; server ปฏิเสธถูกต้อง (422) แต่ข้อความไปขึ้นด้านบน
    นอกสายตา
  - **QA-002 ยืนยันบนหน้าจอจริง**: LOCK ถือโดย process อื่นที่ยังมีชีวิต แล้วกด Roll back → 202, หน้าจอไม่แสดงอะไรเลย, job ไม่เปลี่ยน
  - ทำงานถูกและข้อความชัด: ไฟล์ไม่ใช่ UTF-8, ไฟล์ว่าง, 51 ไฟล์, commit ซ้ำจากแท็บที่สอง ("job … is running"), DEPENDS
    ตอน LLM เข้าไม่ถึง (บอก URL และ `depgraph check-llm`)
  - **หยุด server ระหว่าง g1**: job ค้าง `running`, KB `updating`, LOCK มี pid ที่ตายแล้ว. เปิด server ใหม่: หน้าจอบอก
    "Stopped at g1 … the process ended" พร้อมปุ่ม Retry และ Roll back; Retry ทำ job จนเสร็จ
  - หน้าไทยผ่าน upload ได้ และเห็น **QA-012** บนระบบจริง: section id เป็น `thai.md#การตงคา/ม` และ `…/ม~2`
- **G4 สิ่งที่ผู้อ่านเห็นระหว่าง upload**: poll จำนวน node ทุก 0.5 วินาทีตลอด commit และ rollback: 18 → 25 → 18 ไม่เคยเห็น 0
  หรือกราฟครึ่ง ๆ. ช่วงว่างหลัง G5 ลบมีอยู่จริงแต่สั้นกว่า 0.5 วินาทีที่ขนาดนี้; ที่ขนาด K8s ยังไม่ได้วัด
- **G5 subprocess จริง**: `runner.py` บังคับ `PYTHONIOENCODING=utf-8` และเปิด log เป็น UTF-8 จึงไม่มีปัญหา cp874; ข้อความไทยผ่าน
  G1/G2/G5 ถูกต้อง
- **G6 Host / Origin บน server จริง**: route upload/kb ปฏิเสธ `Host: localhost.`, `evil.example`, `127.0.0.1:8791@evil.example`,
  `127.0.0.1.nip.io`, ไม่มี Host, `Origin: null`, Origin ต่างเว็บ และ `Sec-Fetch-Site: cross-site` (403); `[::1]` ผ่าน (ถูกต้อง).
  POST `text/plain` ที่ไม่มี Origin และ Sec-Fetch ผ่าน (201, ได้ draft job ว่าง) ซึ่งมีแต่ browser เก่าหรือ client ที่ไม่ใช่ browser ส่ง.
  **QA-021 ยืนยันบน server จริง**: `/api/node`, `/api/search`, `/api/capabilities`, `/api/docs` ตอบ `Host: evil.example` ด้วย 200
- เก็บกวาด: หยุด server, ปิดแท็บ Chrome, คืน `.claude/launch.json`, ลบ `qa_scratch/` และโฟลเดอร์ชั่วคราว, ลบ run `qa-` ใน Neo4j

---

## คำสั่งสำหรับรันซ้ำทั้งหมด

```powershell
uv sync --extra embed --extra viz
```

```powershell
uv run pytest -q
```

```powershell
uv run pytest -q -m qa
```

```powershell
uv run pytest -q -m "qa and not slow"
```

```powershell
uv run pytest -q -m qa --runxfail
```

คำสั่งสุดท้ายแสดงว่า defect แต่ละข้อยังอยู่ (test ที่ xfail จะ fail ให้เห็นรายละเอียด). test ที่ติด `slow`
(stateful, monster documents, gold labels) ใช้เวลา 8–30 วินาทีต่อไฟล์. `test_eval_labels.py` ต้องมี `kms-dataset`
อยู่ข้าง repo (ถ้าไม่มีจะ skip)

```powershell
uv run ruff check tests/qa
```

```powershell
uv run ruff format --check tests/qa
```

ตรวจ hash ของ kms-dataset ซ้ำ (Git Bash) ด้วยคำสั่งเดียวกับใน `kms_dataset_hashes.txt`:
`find <folder> -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum` สำหรับแต่ละโฟลเดอร์

## ผลการรันครั้งสุดท้าย

| คำสั่ง | ผล |
|---|---|
| `uv run pytest -q` | 677 passed, 32 xfailed (2 นาที 46 วินาที) |
| `uv run pytest -q -m qa` | 90 passed, 32 xfailed |
| `uv run pytest -q -m "qa and not slow"` | 83 passed, 32 xfailed (49 วินาที) |
| `uv run ruff check tests/qa`, `ruff format --check tests/qa` | clean |
| `uv run mypy` (ขอบเขตของโปรเจกต์) | clean |

ก่อนเริ่ม suite มี 587 tests; เพิ่ม 90 tests ที่ผ่าน และ 32 xfail (19 findings)

## ตัวเลขสรุป

| | จำนวน |
|---|---|
| leads ที่ตรวจ | 46 |
| ยืนยันแล้ว | 22 leads → 24 findings |
| หักล้างได้ | 15 |
| ยังเปิดอยู่ | 9 |
| test ใหม่ใน `tests/qa/` | 23 ไฟล์ test (+ conftest, harness, __init__) |
