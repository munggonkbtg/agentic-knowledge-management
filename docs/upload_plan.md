# แผน implement ระบบ upload เอกสารใหม่

วันที่เขียน: 2026-12-09 สถานะ: **ระยะที่ 0–7 เสร็จ (decision 77–82); ระยะที่ 8 ยกเลิก (decision 132, แบบอยู่ใน `upload_experiment_plan.md`); รอบ DEPENDS บน `data/` ยังรอ LLM server**

เอกสารนี้ต่อจาก `docs/pilot_plan.md`, `docs/passage_plan.md` และ `docs/decisions.md` (ข้อล่าสุดคือ 76)
เขียนจากโค้ดที่ commit `724315d` ตัวเลขทุกตัวนับจาก `output/dev-pods-01/` (6 หน้า, 69 sections, 132 passages)
เว้นแต่จะบอกไว้เป็นอย่างอื่น เอกสารออกแบบฉบับเต็ม (UX, API, edge cases, ทางเลือก) อยู่ใน Claude Doc
"Agentic KMS: ออกแบบระบบ Document Upload" แผนนี้คือส่วนที่ลงมือทำ

## 1. สรุป

เพิ่มระบบรับไฟล์ `.md` เข้า `data/docs/` แล้วอัปเดตกราฟด้วยการรัน stage เดิมซ้ำ โดยแบ่งเป็นสองรอบ:

- **รอบ upload** รัน G0, G1, G2, G5 ไม่ใช้ LLM
- **รอบ DEPENDS** รัน G3, G4, G5 เมื่อผู้วิจัยเปิด LLM server แล้วสั่งเอง หนึ่งรอบครอบคลุม upload ทุกครั้งที่ค้างอยู่

โค้ดใหม่อยู่ใน package `src/depgraph_upload/` (ข้าง `depgraph_viz`) สั่ง stage เป็น subprocess
stage ที่ถูกแก้มีเพียง G1 และ G5 เพื่อเพิ่ม node `Version`

ข้อตกลงจากการคุยวันที่ 2026-12-09:

| เรื่อง | ข้อตกลง |
|---|---|
| Version ของเอกสาร | เก็บในกราฟ |
| ประเภทเอกสาร | ผู้ใช้ต้องระบุทุกไฟล์ (`new_knowledge` หรือ `existing_knowledge_update`) |
| Stage ต่อ upload | เฉพาะโครงสร้างและ RELATED แล้วรัน DEPENDS ภายหลัง |
| Exit code 4 ของ G4 | หยุดให้คนตัดสิน ระบบไม่โหลดกราฟเอง |
| ข้อจำกัด | 5 MB ต่อไฟล์, 50 ไฟล์และ 50 MB ต่อ job (ผู้ออกแบบเลือก ปรับได้ใน config) |
| LLM server | เปิดเฉพาะตอนมี job ของรอบ DEPENDS |
| การทดลอง | วัดทั้ง memoized rebuild และ local update |

## 2. ข้อเท็จจริงจากโค้ดที่แผนนี้อาศัย

- G0 อ่านเฉพาะ `<dataset>/docs/**`, `dataset.yaml` และ `<dataset>/_site/` (`shared/ingest/dataset.py: open_source`)
  ทุกไฟล์ใต้ `docs/` เข้า fingerprint ของ corpus โฟลเดอร์อื่นใต้ `data/` ไม่ถูกอ่าน และ `.gitignore` มี `data/*` อยู่แล้ว
- id ของเอกสารคือ `id_prefix` + path ใต้ `docs/` id ของ section มาจาก path ของ heading id ของ passage ผูกกับลำดับ
- `run_ingest(dataset_root, out_dir)` รับโฟลเดอร์ใดก็ได้และเขียนผลไปที่ใดก็ได้ จึงใช้ทำ dry-run ได้โดยไม่แตะ run จริง
- `manifest.json` เก็บ sha256 ของทุกไฟล์ใน `inputs` และ `units.jsonl` มี `content_hash` ต่อ unit
- G1 ข้ามงานด้วย fingerprint ทั้ง stage (`corpus_inputs` + config) G2 ข้ามการ embed เมื่อ `(node_id, content_hash)`
  ของทุก section ตรงเดิม ถ้าเปลี่ยนแม้ section เดียวจะ embed ใหม่ทั้งหมด
- G3 และ G4 เรียก LLM ผ่าน `LLMClient.call` ซึ่ง cache ด้วย sha256 ของ request ทั้งก้อน request ของ `judge`
  มีชื่อหน้า (`heading_path[0]` ของ Document), heading path และข้อความของทั้งสอง section
  คู่ที่ทั้งสามอย่างไม่เปลี่ยนจึงไม่เรียก LLM ซ้ำ ถ้า title ของหน้าเปลี่ยน ทุกคู่ของหน้านั้นถูกถามใหม่
- G5 ลบทุก node ของ `run_id` แล้ว `CREATE` ใหม่ และตรวจว่าจำนวน edge ที่สร้างเท่ากับในไฟล์
  edge ที่ปลายไม่มีอยู่จะทำให้ check `counts_match_files` ไม่ผ่าน (exit code 3)
- CLI ให้ exit code 0 / 2 / 3 / 4 พิมพ์สรุป JSON ทาง stdout และ progress ทาง stderr ในรูป `[g3] k/n calls, …`
  (`shared/common.py: progress`)
- `tests/test_architecture.py` บังคับว่า `src/depgraph/` มีเพียง CLI, stage 6 ตัว, `core/` และ `shared/`
  มีเพียง CLI ที่ import stage และชื่อไฟล์ของ run อยู่ใน `core/layout.py` ที่เดียว
- viewer (`depgraph_viz`) อ่านอย่างเดียว ทุก endpoint เป็น `GET` ไม่มี login และ deploy บน Vercel โดยไม่มี torch
  `web/src/api/client.ts` มีเฉพาะ `get` และ overview ใช้ `staleTime: Infinity`
- ใน working copy นี้ยังไม่มีไฟล์ผลของ G3 และ G4 สำหรับ run ใดเลย จึงยังไม่มีตัวเลขเวลาต่อคำขอ LLM
- บน `dev-pods-01` (6 หน้า) G4 เคยได้ 0.044 edge ต่อ section ต่ำกว่า checkpoint 0.1 (`decisions.md`, Observations)
  คลังขนาดเล็กจึงมีโอกาสสูงที่รอบ DEPENDS จะจบด้วย exit code 4 ทุกครั้ง

## 3. ขอบเขต

ทำในแผนนี้:

1. Node `Version` และ edge `HAS_VERSION`, `SUPERSEDES` (G1, G5, viewer)
2. การจัดเก็บ: staging, ตรวจไฟล์, ตรวจชน, commit แบบ atomic, history, rollback
3. Dry-run ด้วย ingest และ diff ระดับ section
4. Job และตัวสั่ง stage สำหรับรอบ upload และรอบ DEPENDS พร้อม CLI `depgraph-upload`
5. API `/api/uploads`, `/api/kb/*` และหน้า Upload ใน Graph Explorer
6. Cache ของ embedding ราย section
7. การทดลองเทียบ memoized rebuild กับ local update (ระยะที่ 8 เขียนแผนแยกก่อนเริ่ม)

ไม่ทำในแผนนี้:

- ไม่แก้ G0, G2 (ยกเว้น cache ในระยะที่ 7), G3, G4 และ prompt
- ไม่เก็บ Section ของฉบับเก่าในกราฟ (ดูหัวข้อ 8 ข้อ 1)
- ไม่รับไฟล์ชนิดอื่นนอกจาก `.md` ที่เป็น UTF-8
- ไม่ทำ authentication, หลายผู้ใช้ หรือ upload บน Vercel
- ไม่ลบเอกสารออกจากคลัง และไม่ย้ายหรือเปลี่ยนชื่อเอกสาร
- ไม่จำแนกเป็นเพิ่มเติม แทนที่ หรือขัดแย้ง (งานถัดไปของงานวิจัย)
- ไม่ทำ delta sync ของ Neo4j

## 4. การออกแบบ

### 4.1 โฟลเดอร์ `data/_kb/`

```
data/
├── docs/                     คลังปัจจุบัน (สิ่งเดียวที่ G0 อ่าน) ไม่เปลี่ยนรูปแบบ
└── _kb/
    ├── LOCK                  job ที่ถือสิทธิ์เขียน: job_id, pid, เวลา
    ├── versions.jsonl        หนึ่งบรรทัดต่อ version ของเอกสาร (G1 อ่านผ่าน dataset.versions)
    ├── state.json            kb_state และรายการ section ที่รอ DEPENDS
    ├── jobs/<job_id>/
    │   ├── job.json          ชนิด, สถานะ, ไฟล์, ผลของแต่ละ stage, diff
    │   ├── incoming/         ไฟล์ที่ส่งขึ้นมา (byte เดิม)
    │   ├── preview/          โฟลเดอร์จำลองและผล run_ingest (ลบเมื่อ job จบ)
    │   ├── backup/           ไฟล์ใน docs/ ที่ถูกแทนที่, versions.jsonl และ state.json เดิม
    │   ├── snapshot/         สำเนา output/<run_id>/ ก่อน job
    │   └── logs/<stage>.log  stderr ของแต่ละ stage
    └── history/<path ของเอกสาร>/v0001__<เวลา UTC>__<sha256 8 ตัวแรก>.md
```

- `job_id` = `<เวลา UTC แบบ 20261209T034000Z>-<ลำดับ 4 หลัก>`
- ชื่อไฟล์เอกสาร: คงชื่อที่ส่งมา ปรับเป็น Unicode NFC ตัด path นำหน้า นามสกุลต้องเป็น `.md`
  ปฏิเสธ `..`, อักขระควบคุม, `< > : " | ? *`, ชื่อสงวนของ Windows, ลงท้ายด้วยจุดหรือช่องว่าง และ path ยาวเกิน 200 ตัวอักษร
- สอง path ที่ต่างกันเฉพาะตัวพิมพ์เล็กใหญ่ถือว่าชนกัน (เครื่อง dev เป็น Windows เครื่องรันเป็น macOS)
- ฉบับอัปเดตเขียนทับที่ path ของเอกสารเดิมเสมอ ไม่ขึ้นกับชื่อไฟล์ที่ส่งมา id ของเอกสารและ section ที่ heading เดิมจึงคงเดิม
- ระบบไม่แก้ byte ของไฟล์ (ingest แปลง CRLF และ BOM ตอนอ่านอยู่แล้ว)

### 4.2 Schema ของ `Version`

เพิ่ม class `Version` ใน `src/depgraph/shared/schemas.py` แยกจาก `Node` ตามแบบ `Passage`

| Field | ชนิด | ความหมาย |
|---|---|---|
| `node_id` | str | `<doc_id>@v<เลข 4 หลัก>` เช่น `…/pod-lifecycle.md@v0002` |
| `node_type` | `"Version"` | เท่ากับ label ใน Neo4j (`:DGNode:Version`) |
| `doc_id` | str | เอกสารเจ้าของ |
| `heading_path` | list[str] | `[title ของเอกสาร]` เพื่อให้ viewer แสดงชื่อได้ |
| `order` | int | เลข version เริ่มที่ 1 |
| `content_hash` | str | sha256 ของไฟล์ฉบับนั้น (ค่าเดียวกับ `inputs` ใน manifest) |
| `created_at` | str | เวลา UTC ที่ commit |
| `job_id` | str หรือ null | job ที่สร้าง (`null` สำหรับฉบับตั้งต้น) |
| `upload_as` | `initial` / `new_knowledge` / `existing_knowledge_update` | ค่าที่ผู้ใช้ระบุ |
| `detected_as` | เหมือน `upload_as` | ค่าที่ระบบตรวจพบจาก path และ sha256 |
| `is_current` | bool | ฉบับที่อยู่ใน `docs/` ตอนนี้ |
| `history_path` | str หรือ null | path ของไฟล์ใน `history/` (`null` สำหรับฉบับปัจจุบัน) |
| `sections_added`, `sections_changed`, `sections_removed` | list[str] | id ของ section เทียบกับฉบับก่อนหน้า คำนวณในขั้น plan |
| `version_schema` | str | `version-v1` |
| `run_id` | str | เหมือน node อื่น |

Edge (ต่อท้าย `EdgeType` ทำให้ `EDGE_TYPES` ได้ค่าใหม่เอง):

| Edge | จาก → ไป | `method` | `attrs` |
|---|---|---|---|
| `HAS_VERSION` | Document → Version ทุกฉบับ | `version-v1` | ว่าง |
| `SUPERSEDES` | Version ใหม่ → Version ก่อนหน้า | `version-v1` | ว่าง |

- แหล่งข้อมูลคือ `data/_kb/versions.jsonl` ซึ่ง `depgraph_upload` เขียนตอน commit G1 แปลงเป็น node และ edge
  ไฟล์นี้มี field เดียวกับตารางข้างบน ยกเว้น `node_id`, `node_type`, `run_id` ที่ G1 เติม
- Section และ Passage ในกราฟเป็นของฉบับปัจจุบันเท่านั้น ข้อความฉบับเก่าอ่านจาก `history_path`
- กฎที่ต้องถือ (ต่อจาก decision 69): ตัวชี้วัดคุณภาพกราฟ (RQ4) และการเทียบกราฟ (RQ3) ไม่นับ `HAS_VERSION` และ
  `SUPERSEDES` เพราะสร้างแบบกำหนดตายตัว
- ฉบับตั้งต้น: คำสั่ง `depgraph-upload init` สร้าง `v0001` ให้เอกสารทุกฉบับใน manifest ปัจจุบันด้วย `upload_as: initial`

### 4.3 Config

`src/depgraph/core/config.py` เพิ่มสองส่วน ทุก field มีค่า default เพื่อให้ `config/*.yaml` ทั้ง 5 ไฟล์ใช้ต่อได้

```yaml
dataset:
  root: data
  holdout: null
  versions: data/_kb/versions.jsonl   # ใหม่ ไม่บังคับ; null หรือไฟล์ไม่มี = ไม่มี node Version

upload:                               # ใหม่ ทั้งส่วน
  enabled: false                      # true เฉพาะใน config/data.yaml
  max_file_mb: 5
  max_files: 50
  max_job_mb: 50
  keep_snapshots: 5                   # snapshot/ และ backup/ ของ job ล่าสุดกี่งานที่เก็บไว้
```

- `load_config` ต้อง resolve `dataset.versions` เป็น path แบบเดียวกับ `root` และ `holdout`
- `dataset.versions` ที่ตั้งไว้แต่ไฟล์ไม่มี ไม่ใช่ error (ต่างจาก `holdout`) เพราะ `data.yaml` ต้องใช้ได้ก่อน `init`
- `depgraph_upload` ปฏิเสธทุกคำสั่งเมื่อ `upload.enabled` เป็น false `kms-dataset` จึงไม่ถูกเขียน

### 4.4 ไฟล์ใหม่ใน `output/<run_id>/`

| ไฟล์ | เนื้อหา | เขียนโดย | อ่านโดย |
|---|---|---|---|
| `versions.jsonl` | Version หนึ่งบรรทัดต่อ node | G1 | G5 |
| `edges_version.jsonl` | `HAS_VERSION` และ `SUPERSEDES` | G1 | G5 |

แยกจาก `nodes.jsonl` ตามแบบ Passage fingerprint ของ G2–G4 จึงไม่เปลี่ยน เพิ่ม property `versions` และ
`edges_version` ใน `RunLayout` เมื่อไม่มี version G1 ต้องลบไฟล์ทั้งสองถ้ามีค้างจาก run ก่อน (แบบเดียวกับ passage ที่ปิด)

### 4.5 Job

Job มีสองชนิด: `upload` และ `depends` บันทึกเป็น `job.json` (pydantic, เขียนแบบ temp + `os.replace`)

| สถานะ | ความหมาย | ไปต่อได้ที่ |
|---|---|---|
| `draft` | รับไฟล์และตั้งค่ารายไฟล์ (เฉพาะ `upload`) | `planned`, `cancelled` |
| `planned` | มี preview แล้ว รอยืนยัน | `queued`, `draft`, `cancelled` |
| `queued` | รอ lock | `running`, `cancelled` |
| `running` | มี `step` บอกขั้นปัจจุบัน | `succeeded`, `failed`, `needs_decision` |
| `needs_decision` | G4 จบด้วย exit code 4 (เฉพาะ `depends`) | `running` (โหลดต่อ), `rolled_back` |
| `failed` | มีขั้นที่ล้ม | `running` (retry), `rolled_back` |
| `succeeded` | จบ | `rolled_back` (จนกว่าจะมี job ถัดไป) |
| `cancelled`, `rolled_back` | จบ | — |

`state.json` เก็บ `kb_state`: `in_sync`, `updating`, `depends_pending`, `stale` (มี job ที่ `failed` หรือ
`needs_decision` ค้าง) และ `pending_sections` job ใหม่เริ่มไม่ได้เมื่อ `kb_state` เป็น `updating` หรือ `stale`

การสั่ง stage: `[sys.executable, "-m", "depgraph.cli", "--config", <config>, <stage>]` ทีละ stage ตั้ง
`PYTHONIOENCODING=utf-8` เก็บ stdout เป็นสรุป JSON, stderr ลง `logs/<stage>.log` และอ่านบรรทัด `[tag] k/n calls`
เป็น progress รอบ upload เรียก `g0 --no-env` เพราะ preflight ตรวจ Neo4j เองด้วย `shared/envcheck.check_neo4j`

การแปล exit code: 0 ไปต่อ, 2 `failed` แบบ retry ได้, 3 `failed` ให้คนตัดสิน, 4 `needs_decision`

### 4.6 รอบ upload

1. **Stage** เก็บไฟล์ลง `incoming/` ตรวจนามสกุล ขนาด UTF-8 แบบ strict ไม่มี byte NUL ชื่อไฟล์ และคำนวณ sha256
   ตรวจชนกับ `inputs` ของ manifest: path ซ้ำ, เนื้อหาซ้ำที่ path เดิม (ข้าม), เนื้อหาซ้ำที่ path อื่น (เตือน)
   ผู้ใช้ตั้ง `upload_as` และ `dest_path` ครบทุกไฟล์
2. **Plan** สร้าง `preview/dataset/` = สำเนา `dataset.yaml`, `_site/`, `docs/` ปัจจุบัน บวกไฟล์ใหม่ตามตำแหน่ง
   เรียก `run_ingest(preview/dataset, preview/corpus)` แล้วเทียบกับ `output/<run_id>/corpus/`:
   เอกสารที่จะเกิด, section ที่เพิ่ม / แก้ / ลบ (เทียบ `unit_id` และ `content_hash` ของ unit ชนิด section),
   link ที่ resolve และไม่ resolve, link เดิมที่เพิ่ง resolve หรือเพิ่งขาด, ไฟล์ที่ตก scope
   บันทึก fingerprint ของ corpus ปัจจุบันไว้ใน job
3. **Preflight** จอง `LOCK` (สร้างไฟล์แบบ exclusive) ตรวจ Neo4j และตรวจว่า sha256 ของ `docs/` ยังตรงกับตอน plan
4. **Snapshot** คัดลอก `output/<run_id>/` ไป `snapshot/` คัดลอกไฟล์ที่จะถูกแทนที่, `versions.jsonl`, `state.json` ไป `backup/`
5. **Commit** เขียนไฟล์ลง `docs/` ทีละไฟล์แบบ temp + `os.replace` ตรวจ sha256 ซ้ำ ย้ายฉบับเดิมเข้า `history/`
   เพิ่มบรรทัดใน `versions.jsonl` (ตั้ง `is_current: false` และ `history_path` ให้ฉบับก่อนหน้า)
   ถ้าขั้นนี้ล้มกลางทาง คืนทุกอย่างจาก `backup/` ทันที
6. **Build** `g0 --no-env` → `g1` → `g2`
7. **Diff และคัด DEPENDS** เทียบ `nodes.jsonl` ของ snapshot กับผลใหม่ ได้ชุด section ที่เพิ่ม, แก้ (`content_hash` ต่าง) และลบ
   เขียน `edges_depends_within.jsonl` และ `edges_depends_cross.jsonl` ใหม่ผ่าน `cfg.layout` และ `write_jsonl`
   โดยเก็บเฉพาะ edge ที่ปลายทั้งสองไม่อยู่ในชุดแก้หรือลบ เพิ่ม section ที่เพิ่มและแก้เข้า `pending_sections`
   ถ้ายังไม่เคยมีไฟล์ DEPENDS ขั้นนี้ไม่เขียนอะไร
8. **โหลดกราฟ** `g5`
9. **Finish** เขียนสรุป diff ลง `job.json` ปล่อย lock ตั้ง `kb_state`

Rollback ของรอบ upload: คืนไฟล์ใน `docs/` (และลบไฟล์ที่ job เพิ่ม), คืน `versions.jsonl`, `state.json`,
คืน `output/<run_id>/` จาก `snapshot/` แล้วรัน `g5` ถ้า job ไปถึง G5 แล้ว

### 4.7 รอบ DEPENDS

1. **Preflight** `check-llm` และ Neo4j ถ้า LLM ติดต่อไม่ได้ job ไม่ถูกสร้าง
2. **Snapshot** คัดลอกไฟล์ที่ G3 และ G4 เขียน (edge, judgements, unsure, def_use, candidates, stats)
3. **Build** `g3` → `g4` กับทั้งคลัง exit code 4 หยุดที่ `needs_decision`
4. **โหลดกราฟ** `g5` แล้วล้าง `pending_sections` ตั้ง `kb_state: in_sync`

Rollback ของรอบ DEPENDS: คืนไฟล์จาก snapshot แล้วรัน `g5` รายการ `pending_sections` คงเดิม

### 4.8 API

Router อยู่ใน `src/depgraph_upload/api.py` และถูกต่อเข้า `depgraph_viz.app.create_app` เมื่อครบสามเงื่อนไข:
ตั้ง `DEPGRAPH_VIZ_UPLOAD_CONFIG` (ถ้าไม่ตั้ง ใช้ `config/data.yaml` เมื่อมีไฟล์นี้; ตั้งเป็นค่าว่างเพื่อปิด), config นั้นมี `upload.enabled: true`, และ host เป็น `127.0.0.1` หรือ `localhost`

| Method และ path | หน้าที่ |
|---|---|
| `GET /api/capabilities` | `uploads`, ข้อจำกัด, `kb_state`, จำนวน section ที่รอ DEPENDS (อยู่ใน `depgraph_viz` ตอบได้เสมอ) |
| `GET /api/kb/tree` | โฟลเดอร์และเอกสารใน `docs/`: path, title, sha256 |
| `GET /api/kb/versions?doc_path=` | version ของเอกสารหนึ่งฉบับ |
| `POST /api/uploads` | สร้าง job `draft` |
| `PUT /api/uploads/{job_id}/files/{file_id}?filename=` | ส่งหนึ่งไฟล์เป็น raw body (ไม่ใช้ multipart จึงไม่เพิ่ม dependency) |
| `PATCH /api/uploads/{job_id}/files/{file_id}` | `upload_as`, `dest_path`, `note` |
| `DELETE /api/uploads/{job_id}/files/{file_id}` | เอาไฟล์ออก |
| `POST /api/uploads/{job_id}/plan` | dry-run |
| `POST /api/uploads/{job_id}/commit` | ยืนยัน เข้าคิว; ถ้าแผนมี `reviews` ต้องส่ง `{reason, reviews}` (decision 120) |
| `POST /api/kb/depends` | สร้างและเริ่ม job รอบ DEPENDS |
| `GET /api/uploads/{job_id}`, `GET /api/uploads?limit=` | สถานะและประวัติ (ทั้งสองชนิด) |
| `POST /api/uploads/{job_id}/cancel`, `retry`, `rollback`, `decision` | ควบคุม job |

รหัสผิดพลาด: 404, 409 (สถานะไม่อนุญาต, fingerprint ไม่ตรง, คลังไม่ว่าง), 413, 415, 422, 503 (preflight ไม่ผ่าน)
body เป็น `{"detail": "…"}` ตามเดิม ตัวรัน job ใน server เป็น worker thread เดียวที่เรียกฟังก์ชันชุดเดียวกับ CLI

### 4.9 UI

- ปุ่ม **Upload** บน topbar แสดงเมื่อ `capabilities.uploads` เป็นจริง เปิด panel ด้านขวาแบบเดียวกับ details panel
- 4 ขั้น: เลือกไฟล์ (drag & drop, หลายไฟล์), ตรวจทาน (ตารางรายไฟล์ ช่องประเภทเป็นช่องบังคับ ไม่เลือกไว้ล่วงหน้า),
  ประมวลผล (แถบขั้นตอน 5 ขั้น), ผลลัพธ์ (ตัวเลข diff, คำเตือน, ปุ่มดูบนกราฟ, ปุ่มย้อนกลับ)
- ป้ายสถานะคลังบน topbar และปุ่ม **รัน DEPENDS** เมื่อ `kb_state` เป็น `depends_pending`
- หน้าตัดสินใจเมื่อ job เป็น `needs_decision`: แสดงค่า edge ต่อ section ที่วัดได้กับเกณฑ์ 0.1 ปุ่มโหลดต่อและย้อนกลับ
- ติดตามด้วย `refetchInterval` 2 วินาที ส่งไฟล์ด้วย `XMLHttpRequest` เพื่อให้มีความคืบหน้ารายไฟล์
- หลัง job สำเร็จ invalidate query `runs`, `schema`, `graph`
- ไฟล์ที่น่าจะเป็นฉบับใหม่ของเอกสารเดิม (ชื่อพิมพ์ผิด, `-v2`, วันที่ต่อท้าย, title หรือ heading ตรงกัน) แสดงข้อความ
  "Looks like an update of …" พร้อมปุ่ม **Use as update** ระบบไม่ตั้งค่าแทนผู้ใช้ (decision 95, `depgraph_upload/match.py`)

### 4.10 โครงสร้าง package และกฎ import

```
src/depgraph_upload/
├── __init__.py
├── store.py      ตรวจไฟล์และชื่อ, ตรวจชน, staging, commit, history, rollback ของไฟล์
├── versions.py   อ่านและเขียน data/_kb/versions.jsonl, init
├── plan.py       โฟลเดอร์จำลอง, run_ingest, preview, diff ระดับ section
├── jobs.py       model ของ job, state machine, LOCK, state.json, กู้คืนหลัง crash
├── runner.py     subprocess ต่อ stage, progress, exit code, snapshot และคืน output/<run_id>/
├── diff.py       diff ของ node และ edge, การคัด DEPENDS เดิม
├── service.py    ลำดับของรอบ upload และรอบ DEPENDS (API และ CLI เรียกที่นี่)
├── cli.py        depgraph-upload
└── api.py        router ของ FastAPI
```

กฎที่เพิ่มใน `tests/test_architecture.py`: `depgraph_upload` import ได้เฉพาะ `depgraph.core` และ `depgraph.shared`
ไม่ import stage และไม่ import `depgraph.cli`; `depgraph` ไม่ import `depgraph_upload`;
`depgraph_upload` (ยกเว้น `api.py`) ไม่ import `fastapi` เพื่อให้ CLI ใช้ได้โดยไม่ต้องมี server

## 5. ขั้นตอน implement

ทำทีละระยะ หยุดรายงานผู้วิจัยหลังระยะที่ 1, 4 และ 6 (ตามหลัก decision 6)

### ระยะที่ 0: บันทึกข้อตกลง

- [x] เพิ่ม decision 77 เป็นต้นไปใน `docs/decisions.md`: Version ในกราฟแบบ metadata; ผู้ใช้ระบุประเภทเสมอและเก็บ
      `detected_as` แยก; upload สองรอบและกฎคัด DEPENDS เดิม; exit code 4 หยุดให้คนตัดสิน; ข้อจำกัด; package
      `depgraph_upload` และการสั่ง stage เป็น subprocess; โฟลเดอร์ `data/_kb/`
- [x] เพิ่มรูปแบบไฟล์ `versions.jsonl` (ทั้งของ dataset และของ run) ในหัวข้อ "รูปแบบไฟล์" ของ `docs/pilot_plan.md`
- [x] ได้คำตอบประเด็นย่อย 3 ข้อในหัวข้อ 8 (ทางเลือก ก ทั้งสามข้อ)

### ระยะที่ 1: Version ในกราฟ (ยังไม่มี upload)

ไฟล์ใหม่ `src/depgraph/shared/versions.py`

- [x] `load_version_records(path) -> list[dict]` อ่านและตรวจรูปแบบของ `versions.jsonl` ของ dataset
- [x] `build_versions(records, documents, run_id) -> list[Version]` เฉพาะเอกสารที่อยู่ใน scope
- [x] `version_edges(versions, run_id) -> list[Edge]`
- [x] `validate_versions(versions, edges, documents, manifest_inputs)` คืนรายการที่ผิด: เอกสารที่ไม่มีฉบับปัจจุบันหนึ่งตัวพอดี,
      `content_hash` ของฉบับปัจจุบันไม่ตรง manifest, เลข version ไม่ต่อเนื่อง, `SUPERSEDES` ไม่เป็นสายเดียวต่อเอกสาร
- [x] `VERSION_SCHEMA = "version-v1"`

แก้ไฟล์เดิม

- [x] `shared/schemas.py`: class `Version`; `EdgeType` ต่อท้ายด้วย `"HAS_VERSION"`, `"SUPERSEDES"`;
      `Edge._check` ให้สองชนิดนี้ไม่มี `attrs`
- [x] `core/config.py`: `DatasetConfig.versions`, `UploadConfig`, resolve path ใน `load_config`
- [x] `core/layout.py`: property `versions`, `edges_version`
- [x] `shared/ingest/corpus.py`: `corpus_inputs` รวม sha256 ของไฟล์ version (หรือ `None`) เพื่อให้ G1 รันใหม่เมื่อไฟล์เปลี่ยน
- [x] `g1_structural.py`: เรียก `shared/versions` หลัง `build_structural`, รวมผล check, เขียนไฟล์, ลบไฟล์ค้างเมื่อไม่มี version,
      สถิติ `version` ใน stats, `G1_VERSION` เป็น `g1-v7`
- [x] `shared/neo4j_store.py`: `"Version"` ใน `LOAD_NODES`
- [x] `g5_neo4j.py`: `NODE_LABELS` เพิ่ม `Version`; `edge_files()` เพิ่มสองชนิดตามลำดับของ `EDGE_TYPES`;
      อ่าน `versions.jsonl` เมื่อมี; check ใหม่ `documents_without_one_current_version` (เฉพาะ run ที่มี Version),
      `supersedes_not_a_chain`, `has_version_wrong_endpoints`
- [x] `depgraph_viz/queries.py`: `"Version"` ใน `NODE_LABELS`; `SEARCH` ตัด Version ออกเหมือน Passage;
      `OVERVIEW_LABELS` คงเดิม
- [x] `depgraph_viz/serialize.py`: title ของ Version เป็น `v<k> · <title>`; `models.py` แก้ comment ของ `label`
- [x] `web/src/graph/style.ts` (สี node และ edge ใหม่), `layouts.ts` (`EDGE_LENGTH`, `EDGE_ELASTICITY`),
      `App.tsx` (`DEFAULT_HIDDEN_LABELS` เพิ่ม `Version`)
- [x] `config/data.yaml`: `dataset.versions: data/_kb/versions.jsonl`
- [x] test: `tests/test_versions.py` (ใหม่), `test_g1.py`, `test_g5.py`, `test_g5_run.py`, `test_neo4j_store.py`,
      `test_viz.py`, `test_config.py`, `test_stats.py`, `web/src/graph/merge.test.ts`

**หยุดรายงาน**: run ที่ไม่มีไฟล์ version ให้ `nodes.jsonl`, `edges_structural.jsonl`, `passages.jsonl` เหมือนเดิมทุก byte;
run ที่มีไฟล์ version (เขียนมือ 2 ฉบับของหนึ่งเอกสาร) ผ่าน check ของ G1 และ G5; ภาพจาก viewer

### ระยะที่ 2: การจัดเก็บและ dry-run (ยังไม่รัน pipeline)

- [x] `store.py`: ตรวจไฟล์, ตรวจชื่อและ path, ตรวจชน, staging, commit พร้อม backup, history, คืนค่า
- [x] `versions.py`: `init`, เพิ่ม version, คืนค่าจาก backup
- [x] `plan.py`: โฟลเดอร์จำลอง, `run_ingest`, preview และ diff ระดับ section, link ที่เพิ่ง resolve หรือเพิ่งขาด
- [x] test `tests/test_upload_store.py`, `test_upload_plan.py` ด้วย fixture `mini-commonmark` และ `mini-hugo`:
      เอกสารใหม่, ชื่อซ้ำ, เนื้อหาซ้ำที่ path เดิมและ path อื่น, ฉบับอัปเดต, หลายไฟล์ที่ link ถึงกัน, สองไฟล์ชี้ path เดียวกัน,
      path traversal, ชื่อสงวนของ Windows, ชนแบบต่างตัวพิมพ์, ไฟล์ไม่ใช่ UTF-8, ไฟล์ตก scope, commit ล้มกลางทางแล้วคืนค่า,
      sha256 ของ `docs/` หลัง rollback เท่าก่อน commit

### ระยะที่ 3: Job, ตัวสั่ง stage และรอบ upload ผ่าน CLI

- [x] `jobs.py`: model, state machine, `LOCK`, `state.json`, กู้คืน job ที่ค้าง `running` ตอนเริ่ม
- [x] `runner.py`: รับ `run_stage` เป็นพารามิเตอร์เพื่อให้ test ใส่ตัวปลอมได้; ตัวจริงใช้ subprocess; อ่าน progress; snapshot และคืนค่า
- [x] `diff.py`: diff ของ node และ edge แยกตามชนิด; การคัด DEPENDS เดิม
- [x] `service.py`: รอบ upload ตามข้อ 4.6
- [x] `cli.py` และ script `depgraph-upload` ใน `pyproject.toml` (เพิ่ม `src/depgraph_upload` ใน wheel):
      `init`, `add`, `plan`, `commit`, `status`, `list`, `retry`, `rollback`, `cancel`
- [x] `config/data.yaml`: `upload.enabled: true`
- [x] `depgraph/cli.py`: เตือนทาง stderr เมื่อรัน stage ด้วยมือขณะมี `LOCK` ของ dataset นั้น (ไม่หยุด)
- [x] `tests/test_architecture.py`: กฎของ `depgraph_upload`
- [x] test `tests/test_upload_jobs.py`, `test_upload_runner.py`, `test_upload_service.py`: ลำดับขั้น, exit code 2 และ 3,
      retry จาก stage ที่ล้ม, rollback, lock ซ้อน, crash ระหว่าง commit, การคัด DEPENDS (edge ที่ปลายถูกแก้หรือลบหายไป
      ที่เหลือคงอยู่), test รูปแบบบรรทัด progress เทียบกับ `shared/common.progress`

### ระยะที่ 4: รอบ DEPENDS

- [x] `service.py`: รอบ DEPENDS ตามข้อ 4.7 รวม `needs_decision`
- [x] `cli.py`: `depends`, `decide <job_id> load|rollback`
- [x] test: exit code 4 หยุดก่อน G5; `decide load` รัน G5; `decide rollback` คืนไฟล์; `pending_sections` ถูกล้างเมื่อสำเร็จเท่านั้น

**หยุดรายงาน** (รันจริงบน `data/` ด้วย `config/data.yaml`): upload เอกสารใหม่ 1 ฉบับและฉบับอัปเดต 1 ฉบับผ่าน CLI โดยปิด
LLM server; จำนวน node และ edge ก่อนและหลัง; รอบ DEPENDS หนึ่งรอบพร้อมจำนวนคำขอ LLM จริงและ cache hit
และเวลาต่อคำขอ; rollback แล้ว fingerprint ของ corpus เท่าเดิม

### ระยะที่ 5: API

- [x] `depgraph_upload/api.py`: router ตามข้อ 4.8, worker thread เดียว, จำกัดขนาดระหว่างอ่าน stream
- [x] `depgraph_viz/settings.py`: `DEPGRAPH_VIZ_UPLOAD_CONFIG`; `app.py`: ต่อ router แบบ lazy ตามเงื่อนไข;
      `api.py` และ `models.py`: `GET /api/capabilities`
- [x] `vercel.json`: เพิ่ม `src/depgraph_upload/**` ใน `excludeFiles`
- [x] test `tests/test_upload_api.py`: ทุก endpoint, รหัสผิดพลาด, router ไม่ถูกต่อเมื่อปิดหรือ host ไม่ใช่ loopback;
      `test_viz.py` เดิมผ่านทั้งหมด รวม test ที่ตรวจว่า `queries.py` ไม่มีคำสั่งเขียน

### ระยะที่ 6: UI

- [x] `web/src/api/uploads.ts`: type และ client (`send` สำหรับ POST / PATCH / DELETE, `XMLHttpRequest` สำหรับ PUT)
- [x] `web/src/upload/UploadPanel.tsx`, `FileTable.tsx`, `StageStepper.tsx`, `ResultView.tsx`, `DecisionView.tsx`
- [x] `web/src/App.tsx`: ปุ่ม Upload, ป้ายสถานะคลัง, ปุ่มรัน DEPENDS, invalidate query; `styles/app.css`
- [x] test `web/src/api/uploads.test.ts`; `npm run typecheck`, `npm test`, `npm run build`
- [x] `README.md`, `data/README.md`, `viz/README.md`: วิธีใช้และโครงสร้าง `data/_kb/`

**หยุดรายงาน**: ทำ user journey ครบในเบราว์เซอร์ และยืนยันว่า viewer ที่ตั้ง `DEPGRAPH_VIZ_UPLOAD_CONFIG=""` ไม่มีปุ่ม Upload

### ระยะที่ 7: Cache ของ embedding

- [x] `shared/embedding.py`: `embed_texts` อ่านและเขียน vector ตามคีย์ (model, revision, prefix, max_tokens, sha256 ของข้อความ)
      ใน `cache/embeddings.sqlite` ใช้กับ section ใน G2 และ term ใน G4
- [x] stats ของ G2: จำนวนที่ embed จริงและจำนวนที่ได้จาก cache
- [x] test: ผลเท่ากับการ embed ใหม่ทั้งหมดทุกค่า; เปลี่ยน model หรือ revision แล้วไม่ใช้ cache เดิม

### ระยะที่ 8: การทดลอง (เขียนแผนแยกก่อนเริ่ม)

แผนแยก: [`upload_experiment_plan.md`](upload_experiment_plan.md) (decision 83) ยกเลิกแล้ว (decision 132)

คำถาม: กราฟที่อัปเดตทีละเอกสารใกล้เคียงกราฟที่สร้างใหม่ทั้งหมดเพียงใด และประหยัดกว่าเท่าไร

- โหมด A (memoized rebuild, แผนนี้) เป็นตัวอ้างอิง: เมื่อรอบ DEPENDS จบ กราฟเท่ากับการรัน G0–G5 ทั้งชุดด้วย cache เดียวกัน
- โหมด B (local update): คำนวณเฉพาะ section ของเอกสารที่เปลี่ยน ไม่ปรับ top-k และ candidate ของ section เดิม
  เขียนผลลง `run_id` ของตัวเองและใช้ไฟล์ cache แยก เพื่อไม่ให้คำตอบที่ A ถามไว้ทำให้ต้นทุนของ B ดูต่ำ
- วิธี: เริ่มจากกราฟเดียวกัน upload เอกสารลำดับเดียวกันในสองโหมด รันรอบ DEPENDS หลังทุกฉบับ
- ตัวชี้วัดความใกล้เคียง: precision และ recall ของชุด `edge_id` ของ B เทียบ A แยกตามชนิด edge
  (ไม่นับ edge ไป Passage, `HAS_VERSION`, `SUPERSEDES`) และการสะสมของความต่างตามจำนวน upload
- ตัวชี้วัดต้นทุน: จำนวนคำขอ LLM จริง, จำนวนข้อความที่ embed, เวลารวมต่อ upload ของ A, B และ full rebuild ไม่ใช้ cache
- ข้อมูล: `kubernetes/eval/incoming_documents` (split dev) ต้องมีตัวรันที่เรียก `service` โดยตรงและ rollback หลังทุกเหตุการณ์

## 6. เกณฑ์ยอมรับ

1. `uv run pytest`, `ruff`, `mypy` และ `npm run typecheck`, `npm test`, `npm run build` ผ่านทั้งหมด
2. Run ที่ไม่มีไฟล์ version ให้ไฟล์ของ G1 เหมือนเดิมทุก byte และ G2–G4 รันซ้ำได้โดยไม่ embed ใหม่และไม่เรียก LLM ใหม่
3. หลัง upload เอกสารใหม่ จำนวน node และ edge ที่อ่านกลับจาก Neo4j เท่ากับในไฟล์ และ check ของ G5 ผ่านทั้งหมด
4. หลัง upload ฉบับอัปเดต เอกสารมี Version 2 ตัว ตัวใหม่เป็นปัจจุบัน มี `SUPERSEDES` 1 เส้น และไฟล์ฉบับเดิมอยู่ใน `history/`
5. รอบ upload สำเร็จได้ขณะ LLM server ปิด
6. หลังรอบ upload ที่แก้ section ซึ่งมี DEPENDS ไม่มี DEPENDS ใดในกราฟที่ปลายเป็น section ที่ถูกแก้หรือลบ
7. หลังรอบ DEPENDS ไฟล์ edge ทุกไฟล์เท่ากับการรัน `g0`–`g5` ต่อเนื่องบน `docs/` เดียวกันด้วย cache เดียวกัน
8. Rollback ของรอบ upload ทำให้ sha256 ของทุกไฟล์ใน `docs/`, `versions.jsonl` และ fingerprint ของ corpus เท่าก่อน job
9. Exit code 4 ไม่ทำให้ G5 รันจนกว่าผู้ใช้จะเลือก
10. Viewer ที่ไม่ตั้งค่า upload ตอบ `uploads: false` ไม่มี route ใต้ `/api/uploads` และ test เดิมของ `test_viz.py` ผ่าน
11. ไม่มีไฟล์ใดใน `kms-dataset` ถูกเขียน (hash ของโฟลเดอร์ก่อนและหลังชุด test เท่ากัน)

## 7. ความเสี่ยง

| ความเสี่ยง | ผล | การกัน |
|---|---|---|
| รอบ DEPENDS บนคลังเล็กจบด้วย exit code 4 เกือบทุกครั้ง | ผู้ใช้ต้องตัดสินทุกรอบ | หน้าตัดสินใจแสดงค่าที่วัดได้; ถ้ารบกวน ให้ผู้วิจัยตัดสินว่าจะทำเกณฑ์เป็นค่าใน config หรือไม่ |
| ยังไม่มีตัวเลขเวลาต่อคำขอ LLM | บอกเวลาของรอบ DEPENDS ล่วงหน้าไม่ได้ | วัดตอนหยุดรายงานหลังระยะที่ 4 จาก `seconds_per_call_mean` ใน stats ของ G3 และ G4 |
| G4 ใช้ e5 บน GPU เดียวกับ LLM server (เครื่อง 6 GB) | รอบ DEPENDS ล้มที่ G4 | ใช้ `embedding.device: cpu` ใน config ของเครื่องนั้น หรือรันบน M3 Pro |
| ก่อนระยะที่ 7 G2 embed ทุก section ใหม่ทุก upload | รอบ upload ช้าตามขนาดคลัง | ยอมรับในคลังขนาด `data/`; ระยะที่ 7 แก้ |
| ตัวอ่าน progress ผูกกับรูปแบบ log | ตัวนับใน UI หาย | test เทียบกับ `shared/common.progress`; เมื่ออ่านไม่ได้แสดงเฉพาะสถานะของ stage |
| G5 ลบก่อนโหลด | viewer เห็นกราฟว่างชั่วคราว | แถบสถานะคลังจาก `kb_state`; delta sync อยู่นอกแผนนี้ |
| มีคนแก้ `data/docs/` ด้วยมือ | `versions.jsonl` ไม่ตรงกับไฟล์ และ check ของ G1 ไม่ผ่าน | preflight เทียบ sha256; ข้อความ error บอกให้ใช้ `depgraph-upload`; ระบุใน `data/README.md` |
| title ของหน้าเปลี่ยนในฉบับอัปเดต | ทุกคู่ของหน้านั้นถูกถาม LLM ใหม่ | เป็นพฤติกรรมที่ถูกต้อง; รายงานจำนวนคำขอจริงต่อรอบ |
| heading ถูกเปลี่ยนชื่อ | section ได้ id ใหม่ เห็นเป็นลบหนึ่งเพิ่มหนึ่ง | รายงานใน diff; ไม่พยายามจับคู่เองในแผนนี้ |
| ข้อความในเอกสารชี้นำ LLM | DEPENDS ผิด | การตรวจคำพูดอ้างอิงที่มีอยู่; เป็นความเสี่ยงคงเหลือ |
| เอกสารมีข้อมูลส่วนบุคคลหรือ secret | ข้อมูลถูกส่งให้ LLM และเก็บใน Neo4j Aura | ขั้นตรวจไฟล์สแกนรูปแบบที่พบบ่อย เตือนตอน plan และปฏิเสธตอน commit (กฎองค์กร) |
| เปิด upload บนเครื่องที่คนอื่นเข้าถึงได้ | ใครก็เขียนคลังได้ | router ถูกต่อเฉพาะเมื่อ host เป็น loopback |
| snapshot โตตามจำนวน section | ใช้ disk | `keep_snapshots`; `embeddings.npy` ราว 4 KB ต่อ section |

## 8. การตัดสินของผู้วิจัย

ตัดสินแล้ว (2026-12-09): 7 ข้อในตารางของหัวข้อ 1

ตัดสินแล้ว (2026-12-09): ทางเลือก (ก) ทั้งสามข้อ (decision 77, 79, 82)

1. **ระดับของ Version ในกราฟ** (ก) node Version ต่อฉบับ โดย Section เป็นของฉบับปัจจุบันเท่านั้น หรือ
   (ข) เก็บ Section ของทุกฉบับในกราฟ ซึ่งต้องเปลี่ยน id ของ section และกระทบ G2–G4 กับทุก query
2. **DEPENDS ของ section ที่ถูกแก้ ระหว่างรอรอบ DEPENDS** (ก) คัดออกจากกราฟและแสดงป้ายค้าง หรือ
   (ข) คงไว้พร้อม property `stale: true` ซึ่งต้องแก้ check ของ G5
3. **รอบ DEPENDS ในการรันชุดทดสอบ 445 เหตุการณ์** (ก) รันหลังทุกเอกสารเฉพาะในการทดลองระยะที่ 8 หรือ
   (ข) รันหลังทุกเอกสารในทุกการประเมิน

## 9. อ้างอิง

แผนนี้อ้างเฉพาะไฟล์ใน repo ไม่ได้อ้าง paper หรือเว็บ

- อ่านเต็มไฟล์: `README.md`, `data/README.md`, `viz/README.md`, `docs/passage_plan.md`, `config/data.yaml`, `config/run.yaml`,
  `pyproject.toml`, `vercel.json`, `.gitignore`, `.claude/skills/verify/SKILL.md`, `src/depgraph/cli.py`, `core/config.py`,
  `core/layout.py`, `core/errors.py`, `g0_corpus.py`, `g5_neo4j.py`, `shared/files.py`, `shared/schemas.py`, `shared/common.py`,
  `shared/neo4j_store.py`, `shared/ingest/__init__.py`, `shared/ingest/corpus.py`, `shared/ingest/dataset.py`,
  `src/depgraph_viz/` (ทุกไฟล์ยกเว้น `__init__.py`), `web/src/App.tsx`, `api/client.ts`, `api/types.ts`, `graph/style.ts`,
  `components/FilterPanel.tsx`, `components/Toolbar.tsx`, `vite.config.ts`, `tests/conftest.py`, `tests/test_architecture.py`
- อ่านบางส่วน: `g1_structural.py`, `g2_related.py`, `g3_depends_within.py`, `g4_depends_cross.py`, `shared/llm.py`,
  `shared/depends.py`, `shared/passages.py`, `shared/envcheck.py`, `shared/ingest/markdown.py`, `docs/decisions.md`
  (หัวข้อ, ข้อ 69–76 และ Observations), `web/src/components/DetailsPanel.tsx`, รายชื่อ test ใน `tests/`
- ยังไม่ได้อ่าน: `shared/ingest/hugo.py`, `commonmark.py`, `dialects.py`, `shared/neo4j_http.py`, `shared/related.py`,
  `shared/embedding.py` (อ่านเฉพาะรายชื่อฟังก์ชัน), `web/src/graph/GraphCanvas.tsx`, `layouts.ts`, `merge.ts`, เนื้อหาของ test
- ผลรันในเครื่อง: `output/dev-pods-01/stats/`, `output/data-01/stats/`, `runs/dev-pods-01/config.json`
- `kms-dataset`: `README.md`, `kubernetes/eval/README.md`, ตัวอย่าง `expected.json` และ `index.jsonl`
