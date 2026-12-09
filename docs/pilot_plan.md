# แผน Pilot การสร้าง Document Dependency Graph สำหรับ Claude Code

Dec 1, 2026 · @natthaphong pimpason

## สรุป

Pilot นี้สร้าง document dependency graph จากเอกสาร Kubernetes หมวด `concepts/` (109 หน้า) ตาม workflow ที่ตกลงไว้ เพื่อตอบสามคำถามก่อนรันทั้งคลัง: `DEPENDS` มีมากพอไหม, ถูกต้องสักแค่ไหน และแต่ละ section ใช้เวลากับ token เท่าไร โค้ดพัฒนาบน Windows ด้วย Qwen3.5-4B แล้วรันจริงบน Apple M3 Pro 36 GB ด้วย Qwen3.8-27B ผ่าน Ollama

| ได้จาก pilot | ไม่ได้จาก pilot |
| --- | --- |
| ขนาดกราฟและจำนวน edge ต่อชนิด | recall ของ `DEPENDS` เพราะยังไม่มีชุดเฉลยที่คน label |
| ความหนาแน่นของ `DEPENDS` ต่อ section | การเทียบหกวิธีคัด candidate ของ RQ1 |
| ความแม่นยำโดยประมาณจากการสุ่มตรวจ 50 edge | ผลว่ากราฟช่วย impact analysis (RQ2) หรือไม่ |
| เวลาและ token ต่อ section เพื่อประมาณต้นทุนทั้งคลัง | ผลที่รายงานใน paper ได้ |
| model และโหมด thinking ที่ใช้ต่อ |  |

ทุกตัวเลขเวลาและหน่วยความจำในเอกสารนี้เป็นการประมาณ ยังไม่ได้วัดจริง

## บริบทโครงการสำหรับ Claude Code

ส่วนนี้เขียนถึงผู้ implement โดยตรง งานนี้คือ pilot ของการสร้างกราฟ ไม่ใช่ระบบ impact analysis ทุกขั้นต้องรันซ้ำแล้วได้ผลเดิม และต้องเริ่มต่อจากจุดที่หยุดได้

**งานวิจัย:** ระบบจัดการคลังความรู้ markdown เมื่อมีเอกสารใหม่ ระบบต้องหาว่าส่วนใดในคลังได้รับผลกระทบ โดยใช้กราฟที่บอกว่า section ใดพึ่งพา section ใด ข้อตกลงทั้งหมดอยู่ในเอกสาร [Agentic KMS: สรุปข้อตกลงของงานวิจัย](https://claude.ai/artifact/8wakBLmPiY3scgjRDp5kvA)

### ข้อตกลงของกราฟ

| เรื่อง | ข้อตกลง |
| --- | --- |
| ชื่อ | document dependency graph (ห้ามเรียก knowledge graph ในโค้ดหรือ log) |
| Node | `Document` และ `Section` โดย section เป็น node หลัก ไม่มี node ระดับ paragraph หรือ entity |
| `CONTAINS` | Document → Section, Section แม่ → Section ลูก ตาม heading |
| `REFERENCES` | Section → Section ตาม link และ anchor มีทิศ |
| `RELATED` | Section ↔ Section, cosine ของ embedding เกินเกณฑ์ ไม่มีทิศ |
| `DEPENDS` ภายในเอกสาร | หน้าต่าง 5–10 section ตามแนว LEDGER แล้วให้ LLM ทดสอบ counterfactual |
| `DEPENDS` ข้ามเอกสาร | คัด candidate ด้วย definition–usage matching แล้วให้ LLM ทดสอบ counterfactual |
| ทิศของ `DEPENDS` | ผู้พึ่งพา → ผู้ถูกพึ่งพา |
| ที่เก็บ | ไฟล์ JSONL เป็นแหล่งหลัก, Neo4j สำหรับ query |

คำอธิบายศัพท์: การทดสอบ counterfactual คือถาม LLM ว่า "ถ้าไม่มี section B ผู้อ่าน section A จะเข้าใจ A ไม่ครบหรือไม่" ถ้าใช่ แปลว่า A พึ่งพา B

### ชุดข้อมูล

> **อัปเดต 2026-12 (decisions 52–55):** kms-dataset (โครงสร้าง v0.1 ยังไม่ติด tag) เก็บแต่ละชุดข้อมูลในโฟลเดอร์ของตัวเอง: markdown ดิบอยู่ใน `kubernetes/docs/` และข้อมูลประเมินผลอยู่ใน `kubernetes/eval/` repo นี้สร้าง `units`/`edges` เองด้วย G0 (ingest) ได้ผลตรงกับ v0.2 ทุก field จึงไม่ต้องรัน `kmsdata` อีก และ `scope.include` ใช้แทน `scope.doc_prefix` รายละเอียดด้านล่างคือแผนเดิม

- Repository: [kms-dataset](https://github.com/Munggon221133/kms-dataset) v0.2
- คลัง T0 มี 419 หน้า ราว 906,000 token หมวด `concepts/` มี 109 หน้า ราว 266,000 token
- `data/processed/k8s/units.jsonl` และ `edges.jsonl` ไม่อยู่ใน Git ต้องสร้างด้วย `uv run kmsdata acquire` แล้ว `uv run kmsdata build-all`
- `units.jsonl` มี unit ชนิด document, section, paragraph, list, code\_block, table พร้อม `heading_path`, `order`, `text`, `content_hash`, `n_tokens`
- `edges.jsonl` มีเฉพาะ `CONTAINS` และ `REFERENCES` ระดับ unit พร้อม `cross_document`
- `link_masks.jsonl` คือ link ที่ซ่อนไว้ 388 รายการเพื่อใช้เป็นคำตอบของ RQ1 ห้ามให้กราฟเห็น
- `config/default.yaml` กำหนด `units.primary_level: section` ไว้แล้ว

อย่าแก้ไฟล์ใดใน kms-dataset ให้ใช้เป็น dependency แบบอ่านอย่างเดียว

## สภาพแวดล้อมสองเครื่อง

โค้ดชุดเดียวต้องรันได้ทั้งสองเครื่องโดยเปลี่ยนแค่ไฟล์ config เรียก LLM ผ่าน API แบบ OpenAI ที่ Ollama มีให้ ห้าม hard-code ชื่อ model, URL หรือ path

|  | เครื่องพัฒนา | เครื่องรันจริง |
| --- | --- | --- |
| ฮาร์ดแวร์ | i7-10750H, RAM 16 GB, RTX 2060 6 GB | Apple M3 Pro, unified memory 36 GB |
| OS | Windows | macOS |
| LLM | Qwen3.5-4B (รุ่นที่ไม่ใช่ -Base) 4-bit ผ่าน Ollama | Qwen3.8-27B 4-bit ผ่าน Ollama |
| Embedding | multilingual-e5-large บน CUDA | multilingual-e5-large บน MPS |
| Neo4j | Docker | Docker image รุ่นที่รองรับ Apple Silicon |
| ใช้เพื่อ | ทดสอบว่าโค้ดทำงานครบทุกขั้นบนชุดย่อย 5–10 หน้า | วัดผลจริงบนหมวด `concepts/` |

### Config

ใช้ไฟล์ `config/dev.yaml` และ `config/run.yaml` เลือกด้วย argument หรือ environment variable ค่าที่ต้องอยู่ใน config:

- `llm.base_url`, `llm.model` (tag เต็มรวม quantization), `llm.revision` (commit hash บน Hugging Face ถ้ามี)
- `llm.thinking` (true/false), `llm.reasoning_effort`, `llm.temperature`, `llm.top_p`, `llm.top_k`, `llm.num_ctx`, `llm.max_tokens`
- `embedding.model`, `embedding.device`, `embedding.max_tokens` (512)
- `scope.doc_prefix` (เช่น `content/en/docs/concepts/`), `scope.limit_docs` สำหรับชุดย่อย
- `related.thresholds` (รายการค่า), `depends.window` (5–10), `depends.candidates_per_section`
- `paths.dataset`, `paths.output`, `paths.cache`

ทุก run เขียน config ที่ใช้จริงพร้อม git commit ของโค้ดลง `runs/<run_id>/config.json`

### ข้อกำหนดที่ใช้ทั้งสองเครื่อง

- Python จัดการด้วย `uv` พร้อม `uv.lock`
- Path ใช้ `pathlib` ทั้งหมด ห้ามเขียนคำสั่งที่ใช้ได้แค่ PowerShell หรือแค่ bash
- เริ่มต่อได้: ทุกขั้นข้ามรายการที่มีผลใน cache แล้ว หยุดกลางทางแล้วรันใหม่ต้องไม่เรียก LLM ซ้ำ
- รันทีละขั้น ไม่โหลด e5, LLM และ Neo4j พร้อมกัน เพราะหน่วยความจำทั้งสองเครื่องจำกัด
- Neo4j: ตั้ง heap 1–2 GB และระบุเลข version ของ image ตายตัว
- Ollama: ตั้ง `num_ctx` ให้พอกับ prompt ยาวสุด ไม่ใช้ค่าสูงสุดของ model
- บน M3 Pro: ปิดโหมดพักเครื่องและเสียบสายชาร์จตอนรันนาน

### ไฟล์ที่ห้าม commit

ใส่ใน `.gitignore` ตั้งแต่ commit แรก: น้ำหนัก model, `.env`, `cache/`, `output/`, `runs/` และไฟล์ข้อมูลขนาดใหญ่ ถ้าต้องใช้ API key ใด ๆ ให้อ่านจาก `.env` บนแต่ละเครื่องเท่านั้น ห้ามใส่ใน config, โค้ด หรือ log

### Repository และการ push

โค้ดทั้งหมดของ pilot push ขึ้น [agentic-knowledge-management](https://github.com/munggonkbtg/agentic-knowledge-management.git) เครื่องพัฒนา push โค้ดที่ทดสอบผ่านแล้ว และเครื่องรันจริง clone จาก repository นี้

- ตั้ง remote: `git remote add origin https://github.com/munggonkbtg/agentic-knowledge-management.git` ถ้า repository มีไฟล์อยู่แล้ว ให้ pull ก่อน ห้าม force push
- ห้ามใส่ token หรือรหัสผ่านใน URL ของ remote ใช้ credential ของ Git ที่ตั้งไว้บนเครื่อง
- ก่อน push ทุกครั้ง ตรวจ `git status` ว่าไม่มีไฟล์ในรายการห้าม commit ด้านบน และไม่มี API key ในโค้ดหรือ config
- Push หลังแต่ละขั้น G0–G5 ทำงานครบบนชุดย่อยของเครื่องพัฒนา โดย commit message บอกขั้นที่ทำ เช่น `G1: structural nodes and edges`
- ผลจากเครื่องรันจริง push เฉพาะไฟล์รายงานขนาดเล็ก: `model_check/report.md`, `report/pilot_report.md`, `review/depends_sample.csv` และ `runs/<run_id>/config.json` ส่วน JSONL, cache และ embedding เก็บนอก Git
- kms-dataset ไม่ copy เข้า repository นี้ ให้อ้างด้วย path ใน config หรือเพิ่มเป็น git submodule ที่ล็อก commit

## ขั้น G0–G5

หกขั้นเรียงตามการพึ่งพา แต่ละขั้นอ่าน JSONL ของขั้นก่อนและเขียน JSONL ของตัวเอง ขั้น G3 และ G4 ต้องรอผลการทดสอบ model ในหัวข้อถัดไปก่อนรันบนเครื่องรันจริง

| ขั้น | งาน | Input | Output | ตัวชี้วัด |
| --- | --- | --- | --- | --- |
| G0 | สร้างชุดข้อมูล, ตั้ง Ollama, e5, Neo4j | kms-dataset | `stats/g0_corpus.json` | จำนวน section, การกระจายของ token ต่อ section, จำนวน section ที่เกิน 512 token, checksum ตรงกับ `MANIFEST.json` |
| G1 | node และ edge โครงสร้าง | `units.jsonl`, `edges.jsonl`, `link_masks.jsonl` | `nodes.jsonl`, `edges_structural.jsonl` | จำนวน node, `CONTAINS`, `REFERENCES` ภายในและข้ามเอกสาร, จำนวน link ที่ตัดออก |
| G2 | embed และ `RELATED` | `nodes.jsonl` | `embeddings.npy`, `edges_related.jsonl` | การกระจายของ cosine, edge ต่อ node ที่แต่ละเกณฑ์, ผลสุ่มตรวจ |
| G3 | `DEPENDS` ภายในเอกสาร | `nodes.jsonl` | `edges_depends_within.jsonl` | คู่ที่ตรวจ, edge ที่ผ่าน, token, เวลา |
| G4 | `DEPENDS` ข้ามเอกสาร | `nodes.jsonl`, `embeddings.npy` | `def_use.jsonl`, `candidates.jsonl`, `edges_depends_cross.jsonl` | candidate ต่อ section, reduction ratio, edge ที่ผ่าน, token, เวลา |
| G5 | โหลดเข้า Neo4j | ไฟล์ทั้งหมด | Neo4j พร้อม `run_id` | จำนวนใน Neo4j ตรงกับไฟล์, query ตรวจพื้นฐานผ่าน |

### รายละเอียดแต่ละขั้น

**G1 — node และ edge โครงสร้าง**

- เลือกเฉพาะ unit ชนิด document และ section ที่อยู่ใน `scope.doc_prefix`
- `CONTAINS`: ใช้ edge เดิมเฉพาะ document → section และ section → section
- `REFERENCES`: edge เดิมอาจเริ่มที่ unit ระดับ block ให้ยกขึ้นเป็น section ที่ครอบ block นั้น ทั้งต้นทางและปลายทาง รวม edge ซ้ำเป็นเส้นเดียวและเก็บจำนวน link ไว้ใน `count`
- ตัด link ที่อยู่ใน `link_masks.jsonl` ออกก่อนยก และบันทึกจำนวนที่ตัด
- Link ที่ชี้ออกนอกหมวด `concepts/` ให้เก็บแยกใน `edges_out_of_scope.jsonl` ไม่โหลดเข้ากราฟ

**G2 — embed และ `RELATED`**

- Embed ข้อความของแต่ละ section ด้วย prefix ` query:  ` ตาม model card ของ e5 สำหรับงานแบบสมมาตร ให้ตรวจ model card ก่อน implement
- Section ที่ยาวเกิน 512 token: ตัดที่ 512 ในรอบนี้ และบันทึกว่ามีกี่ section
- คำนวณ cosine ทุกคู่ (จำนวน section ของ pilot น่าจะคำนวณทุกคู่ได้) บันทึก histogram
- สร้าง edge ที่เกณฑ์ 0.70, 0.75, 0.80, 0.85, 0.90 แยกไฟล์หรือเก็บเกณฑ์ไว้ใน edge แล้วกรองตอนใช้
- สุ่มคู่ 20 คู่ต่อเกณฑ์ให้คนดูว่าใกล้กันจริงไหม เกณฑ์สุดท้ายยังไม่ล็อกใน pilot

**G3 — `DEPENDS` ภายในเอกสาร**

- เรียง section ตาม `order` ในแต่ละเอกสาร จับคู่ทุกคู่ที่ห่างกันไม่เกิน `depends.window`
- ส่งทั้งสองทิศแยกกัน: "A พึ่งพา B ไหม" และ "B พึ่งพา A ไหม"
- เก็บ edge เมื่อ LLM ตอบว่าใช่ และคำพูดที่ยกมาเป็นหลักฐานพบได้จริงในข้อความของทั้งสอง section (ตรวจด้วยโค้ด ไม่เชื่อ LLM)

**G4 — `DEPENDS` ข้ามเอกสาร**

1. Definition–usage extraction: LLM อ่านแต่ละ section หนึ่งครั้ง คืนรายการ "นิยามอะไร" และ "ใช้อะไรโดยไม่นิยาม" เป็นคำหรือวลีสั้น
2. สร้าง index สองชุด: index ของสิ่งที่นิยาม และ index ของสิ่งที่ใช้
3. จับคู่: section ที่ใช้คำ X กับ section ในเอกสารอื่นที่นิยาม X จับคู่ทั้งแบบตรงตัวหลัง normalize และแบบใกล้กันด้วย e5 บนตัวคำ
4. จำกัด `depends.candidates_per_section` คู่ต่อ section เรียงตามคะแนนการจับคู่
5. LLM ทดสอบ counterfactual เฉพาะทิศ ผู้ใช้ → ผู้นิยาม พร้อมตรวจหลักฐานแบบเดียวกับ G3

บันทึกจำนวนคู่ที่ตรวจเทียบกับจำนวนคู่ข้ามเอกสารทั้งหมด เพื่อคำนวณ reduction ratio (สัดส่วนคู่ที่ไม่ต้องตรวจ)

**G5 — Neo4j**

- ทุก node และ edge มี property `run_id` และ `edge_type` ตรงกับไฟล์
- Query ตรวจ: จำนวน node และ edge ต่อชนิดตรงกับไฟล์; ไม่มี `CONTAINS` วน; ทุก `DEPENDS` มี `evidence`; ตัวอย่าง query หา section ที่พึ่งพา section หนึ่งทั้งทางตรงและสองขั้น

## การทดสอบ model 30 คู่ก่อนรันเต็ม

ก่อน G3 และ G4 บนเครื่องรันจริง ให้เทียบสี่แบบบนคู่เดียวกัน 30 คู่ที่คนตัดสินไว้แล้ว เพื่อเลือก model และโหมด thinking ที่ถูกต้องพอและเสร็จในเวลาที่รับได้ ประมาณการเดิมคือ Qwen3.8-27B บน M3 Pro ได้ราว 5–8 token ต่อวินาที ถ้าเปิด thinking อาจใช้ 2–5 นาทีต่อคู่

### ชุดตรวจ

1. โค้ดสุ่ม 30 คู่ section จากหมวด `concepts/` ด้วย seed คงที่: 10 คู่จาก candidate ของ G4, 10 คู่จากหน้าต่างของ G3 และ 10 คู่สุ่มทั่วไป เพื่อให้มีทั้งคู่ที่น่าจะใช่และไม่ใช่
2. เขียนออกเป็น `model_check/sheet.csv` ให้คนกรอก: `pair_id`, ข้อความ A, ข้อความ B, คำถาม "A พึ่งพา B ไหม", ช่อง `label` (yes / no / unsure), ช่อง `note`
3. ถ้ามีคนตรวจสองคน ให้แยกไฟล์ต่อคน แล้วคำนวณ Cohen's κ (ค่าความเห็นตรงกันที่หักส่วนที่บังเอิญตรงออก)
4. ห้ามให้ LLM กรอกชุดนี้ คำตอบของคนเท่านั้นที่ใช้เป็นเฉลย

### สี่แบบที่เทียบ

| แบบ | Model | Thinking |
| --- | --- | --- |
| A | Qwen3.8-27B 4-bit | ปิด |
| B | Qwen3.8-27B 4-bit | เปิด, `reasoning_effort` low |
| C | Qwen3.6-35B-A3B 4-bit | ปิด |
| D | Qwen3.6-35B-A3B 4-bit | เปิด, `reasoning_effort` low |

Qwen3.6-35B-A3B เป็น model แบบ MoE ที่ใช้งานจริงราว 3B ต่อ token จึงน่าจะเร็วกว่า 27B มาก แต่ต้องตรวจก่อนว่าเครื่อง 36 GB โหลดได้

### สิ่งที่วัด

- Precision, recall และ accuracy เทียบคำตอบของคน (ไม่นับคู่ที่คนตอบ unsure)
- เวลาเฉลี่ยและค่ามัธยฐานต่อคู่ จำนวน token ขาเข้าและขาออก
- ความเสถียร: รันแบบที่ดีที่สุดซ้ำ 3 รอบ นับว่ากี่คู่ที่คำตอบเปลี่ยน
- อัตราที่ parse JSON ไม่ได้ และอัตราที่หลักฐานที่ยกมาไม่พบในข้อความจริง

### วิธีเลือก

คำนวณเวลาทั้งหมดของ G3 + G4 = เวลาต่อคู่ × จำนวนคู่จาก G0 แล้วเลือกแบบที่แม่นที่สุดในเวลาที่รับได้ ถ้าแบบปิด thinking แม่นใกล้แบบเปิด ให้ใช้แบบปิด การเลือกนี้ผู้วิจัยเป็นผู้ตัดสิน โค้ดแค่สรุปตัวเลขลง `model_check/report.md`

ค่า sampling เริ่มจากค่าที่ model card แนะนำ: ปิด thinking ใช้ temperature 0.7, top\_p 0.8, top\_k 20; เปิด thinking ใช้ temperature 1.0, top\_p 0.95, top\_k 20 ผลรันซ้ำได้จาก cache ไม่ใช่จากการตั้ง temperature เป็น 0

## รูปแบบไฟล์

ไฟล์ JSONL หนึ่งบรรทัดต่อหนึ่งรายการ เรียงตาม id เพื่อให้ diff ระหว่าง run ได้ ตรวจรูปแบบด้วย Pydantic schema ก่อนเขียน id ของ node ใช้ `unit_id` จากชุดข้อมูลตรง ๆ

### `nodes.jsonl`

```json
{"node_id": "<unit_id>", "node_type": "Section", "doc_id": "content/en/docs/concepts/...", "heading_path": ["..."], "order": 3, "text": "...", "content_hash": "...", "n_tokens": 412, "truncated_for_embedding": false}
```

Node `Document` มี `"text": null` ไม่เก็บข้อความทั้งหน้า (decision 73) แต่ยังมี `content_hash` และ `n_tokens` ของหน้านั้น

### Edge ทุกไฟล์

```json
{"edge_id": "<sha256 ของ type|source|target>", "edge_type": "DEPENDS", "source": "<node_id ผู้พึ่งพา>", "target": "<node_id ผู้ถูกพึ่งพา>", "cross_document": true, "directed": true, "method": "def_use+counterfactual", "run_id": "...", "attrs": {}}
```

ค่าใน `attrs` แยกตามชนิด:

| ชนิด | `attrs` |
| --- | --- |
| `CONTAINS` | ไม่มี |
| `NEXT_PASSAGE` | ไม่มี |
| `REFERENCES` | `count` จำนวน link หลังรวม, `source_unit_ids` |
| `RELATED` | `cosine`, `directed: false` และเก็บคู่เดียว (source < target) |
| `DEPENDS` | `evidence_source`, `evidence_target` (คำพูดที่ยกมา), `reason`, `matched_term` (เฉพาะข้ามเอกสาร), `llm_call_id` |

### `passages.jsonl` และ `edges_passage.jsonl`

G1 เขียน (decision 68–71, `docs/passage_plan.md`) Passage คือชิ้นข้อความของ Section หนึ่ง ไม่รวม subsection และไม่มีบรรทัดหัวข้อ

```json
{"node_id": "<section_id>#psg1", "node_type": "Passage", "doc_id": "...", "parent_id": "<section_id>", "heading_path": ["..."], "order": 1, "text": "...", "content_hash": "<sha256 ของ text>", "n_tokens": 166, "n_tokens_embed": 190, "unit_ids": ["<unit_id ของ block>"], "split_block": false, "passage_version": "passage-v1", "run_id": "..."}
```

`edges_passage.jsonl` เก็บ `CONTAINS` (Section → Passage) และ `NEXT_PASSAGE` (Passage k → k+1 ใน Section เดียวกัน)
ทั้งสองชนิดมี `method: "passage-v1"` และไม่มี `attrs`

### `versions.jsonl` และ `edges_version.jsonl`

(decision 77, `docs/upload_plan.md`) มีสองไฟล์ชื่อเดียวกัน:

- `data/_kb/versions.jsonl` ของ dataset (`dataset.versions`) เขียนโดย `depgraph-upload` หนึ่งบรรทัดต่อ version ของเอกสาร

```json
{"doc_id": "<doc_id>", "heading_path": ["<title>"], "order": 2, "content_hash": "<sha256 ของไฟล์>", "created_at": "2026-12-09T03:40:00Z", "job_id": "20261209T034000Z-0001", "upload_as": "existing_knowledge_update", "detected_as": "existing_knowledge_update", "is_current": true, "history_path": null, "sections_added": [], "sections_changed": ["..."], "sections_removed": [], "version_schema": "version-v1"}
```

- `output/<run_id>/versions.jsonl` เขียนโดย G1 field เดียวกันบวก `node_id` (`<doc_id>@v0002`), `node_type: "Version"`, `run_id`
  เฉพาะเอกสารที่อยู่ใน scope

`edges_version.jsonl` เก็บ `HAS_VERSION` (Document → Version ทุกฉบับ) และ `SUPERSEDES` (Version ใหม่ → ฉบับก่อนหน้า)
ทั้งสองชนิดมี `method: "version-v1"` และไม่มี `attrs` run ที่ไม่มีไฟล์ version ของ dataset ไม่มีสองไฟล์นี้

### `def_use.jsonl` และ `candidates.jsonl`

```json
{"node_id": "...", "defines": ["Pod", "restart policy"], "uses": ["container", "kubelet"], "llm_call_id": "..."}
{"source": "<ผู้ใช้>", "target": "<ผู้นิยาม>", "matched_term": "kubelet", "match": "exact", "score": 1.0}
```

### Cache และ log ของ LLM

เก็บใน SQLite ที่ `cache/llm.sqlite` key คือ sha256 ของ (prompt version, model tag, revision, ค่า sampling, thinking, ข้อความ prompt หลังเติมค่า) เก็บคำตอบดิบ, คำตอบหลัง parse, token ขาเข้าและขาออก, เวลา, ส่วนที่ model คิด (ถ้ามี) และเวลาที่เรียก

สรุปต่อขั้นเขียนลง `runs/<run_id>/stats_<ขั้น>.json`: จำนวนครั้งที่เรียก, cache hit, token รวม, เวลารวม, อัตรา parse ไม่ได้ และอัตราที่หลักฐานไม่พบในข้อความ

Cache เป็นผลที่แพงที่สุดของโครงการ ให้ backup แยกนอก Git หลังรันแต่ละขั้นบนเครื่องรันจริง

## Prompt ที่ต้องเขียน

มีสอง prompt เก็บเป็นไฟล์ใน `prompts/` ชื่อมีเลข version เช่น `depends_counterfactual_v1.md` แก้เมื่อไรให้เพิ่มเลข version ห้ามแก้ไฟล์เดิม เพราะเลข version อยู่ใน key ของ cache ทั้งสอง prompt ต้องขอคำตอบเป็น JSON และโค้ดต้องตัดส่วนที่ model คิด (ระหว่าง `<think>` กับ `</think>`) ออกก่อน parse

### 1. `def_use_extract`

**หน้าที่:** อ่าน section เดียว แล้วบอกว่านิยามอะไรและใช้อะไรโดยไม่นิยาม

- **Input:** ชื่อหน้า, `heading_path`, ข้อความของ section
- **นิยาม** คือ section อธิบายว่าสิ่งนั้นคืออะไรหรือทำงานอย่างไร ไม่ใช่แค่กล่าวถึง
- **ใช้โดยไม่นิยาม** คือ section อ้างถึงแนวคิดที่ผู้อ่านต้องรู้มาก่อน แต่ section นี้ไม่ได้อธิบาย
- **Output:** `{"defines": [...], "uses": [...]}` เป็นคำหรือวลีสั้นภาษาอังกฤษตามที่ปรากฏ ไม่เกิน 10 รายการต่อช่อง
- ไม่ต้องใส่คำทั่วไปที่ไม่ใช่แนวคิดของ Kubernetes เช่น "file" หรือ "command"

### 2. `depends_counterfactual`

**หน้าที่:** ตัดสินว่า section A พึ่งพา section B หรือไม่ ใช้ทั้งใน G3 และ G4

- **Input:** ข้อความของ A และ B พร้อมชื่อหน้าและ `heading_path` ของทั้งคู่, และ `matched_term` ถ้ามาจาก G4
- **คำถามหลัก:** ถ้าผู้อ่านเห็นแค่ A โดยไม่มี B ผู้อ่านจะเข้าใจหรือทำตาม A ได้ไม่ครบหรือไม่ เพราะ A ใช้นิยาม ข้อเท็จจริง ค่า หรือขั้นตอนที่อธิบายไว้ใน B
- **ไม่นับ:** หัวข้อคล้ายกัน, B เป็นแค่ข้อมูลเพิ่มเติมที่ดี, หรือ A ลิงก์ไป B โดยไม่จำเป็นต้องอ่าน
- **Output:** `{"depends": "yes" | "no" | "unsure", "reason": "<1–2 ประโยค>", "evidence_a": "<คำพูดจาก A>", "evidence_b": "<คำพูดจาก B>"}`
- คำพูดที่ยกมาต้องตรงตามต้นฉบับ โค้ดจะตรวจว่าพบในข้อความจริง ถ้าไม่พบให้ถือว่าไม่ผ่าน
- `unsure` ไม่สร้าง edge แต่เก็บไว้ในไฟล์แยกเพื่อให้คนดูภายหลัง

### ข้อควรระวัง

- ห้ามใส่ตัวอย่างจากชุดตรวจ 30 คู่ไว้ใน prompt เพราะจะทำให้ผลการทดสอบดีเกินจริง
- จูน prompt บนเครื่องพัฒนาได้เพื่อให้ parse ผ่าน แต่การตัดสินว่า prompt ดีพอต้องดูผลจาก Qwen3.8-27B บนเครื่องรันจริงเท่านั้น
- Thinking mode ของ Ollama และ Qwen แต่ละรุ่นอาจปิดด้วยวิธีต่างกัน ให้ทดสอบกับทั้งสองรุ่นและบันทึกวิธีที่ใช้ได้ลง README

## เกณฑ์หยุดและสิ่งที่ต้องส่งมอบ

เกณฑ์ด้านล่างเป็นข้อเสนอเริ่มต้น ผู้วิจัยปรับได้ก่อนเริ่ม เมื่อถึงจุดหยุด Claude Code ต้องหยุดรันขั้นถัดไปและรายงาน ไม่ปรับ prompt หรือเกณฑ์เองเพื่อให้ผ่าน

| จุดตรวจ | หยุดเมื่อ | เหตุผล |
| --- | --- | --- |
| หลัง G0 | checksum ไม่ตรงกับ `MANIFEST.json` | ชุดข้อมูลไม่ตรงกับที่ใช้ในงานวิจัย |
| ทดสอบ 30 คู่ | ทุกแบบได้ precision ต่ำกว่า 0.6 | ถ้ารันต่อ edge ส่วนใหญ่จะผิด ต้องแก้ prompt หรือเปลี่ยน model |
| ทดสอบ 30 คู่ | เวลาประมาณของ G3 + G4 เกิน 72 ชั่วโมงบน M3 Pro | ต้องลดขอบเขตหรือเปลี่ยนทาง เช่น ผู้ให้บริการ |
| ระหว่าง G3, G4 | parse ไม่ได้ หรือหลักฐานไม่พบ เกิน 10% ใน 100 ครั้งแรก | prompt หรือการตั้งค่ามีปัญหา |
| หลัง G4 | `DEPENDS` ข้ามเอกสารเฉลี่ยน้อยกว่า 0.1 edge ต่อ section | ต้องทบทวน RQ2 ก่อนรันทั้งคลัง |

### สิ่งที่ต้องส่งมอบ

- [ ] โค้ด pilot push ขึ้น repository agentic-knowledge-management พร้อม README ที่บอกวิธีรันบนทั้งสองเครื่อง
- [ ] `config/dev.yaml` และ `config/run.yaml`
- [ ] Prompt สองไฟล์ใน `prompts/`
- [ ] ไฟล์ JSONL ทุกขั้นของ run บนเครื่องรันจริง และ `runs/<run_id>/config.json`
- [ ] `model_check/report.md`: ผลสี่แบบ, เวลาต่อคู่, ความเสถียร
- [ ] `report/pilot_report.md`: ตัวชี้วัดทุกขั้นตามตาราง G0–G5, histogram ของ cosine, ต้นทุนต่อ section และประมาณการของทั้งคลัง 419 หน้า
- [ ] `review/depends_sample.csv`: สุ่ม `DEPENDS` 50 edge (ภายในเอกสาร 25, ข้ามเอกสาร 25) ให้คนตรวจว่าถูกหรือผิด
- [ ] Unit test ของการยก `REFERENCES` ขึ้นระดับ section, การตัด link ที่ซ่อน และการตรวจหลักฐาน

Pilot report ต้องแยกให้ชัดว่าตัวเลขใดวัดจริง ตัวเลขใดเป็นการประมาณ และไม่สรุปว่ากราฟดีหรือไม่ดี เพราะ pilot ไม่ได้วัดสิ่งนั้น

## ข้อมูลอ้างอิง

หน้าเว็บที่เปิดอ่านจริงระหว่างวางแผนนี้ และงานวิจัยที่เป็นที่มาของวิธี

| แหล่ง | ใช้ในส่วน | สิ่งที่อ่าน |
| --- | --- | --- |
| [Qwen/Qwen3.8-27B model card](https://huggingface.co/Qwen/Qwen3.8-27B) | model, thinking mode, ค่า sampling | ทั้งหน้า |
| [Qwen บน Hugging Face](https://huggingface.co/Qwen) และ [รายการ model](https://huggingface.co/Qwen/models) | รุ่นที่มีให้เลือก | สองหน้าแรกจาก 16 หน้า |
| [kms-dataset](https://github.com/Munggon221133/kms-dataset) | ชุดข้อมูล, schema ของ unit และ edge | README, DATASET\_CARD, `schemas.py`, `config/default.yaml` |
| [LEDGER: Scaling Agentic Document Editing with Dependency-aware Graph Retrieval](https://aclanthology.org/2026.findings-acl.515/), Wang, Garg, Davari, Jiao, Cheng, Peng, Chen, Ge; Findings of ACL 2026 | edge สี่ชนิด, หน้าต่าง, การทดสอบ counterfactual | Full text |
| [Agentic KMS: สรุปข้อตกลงของงานวิจัย](https://claude.ai/artifact/8wakBLmPiY3scgjRDp5kvA) | ข้อตกลงทั้งหมด | เอกสารของโครงการ |

ยังไม่ได้เปิดอ่าน: model card ของ multilingual-e5, Qwen3.5-4B และ Qwen3.6-35B-A3B ข้อมูลเรื่อง prefix และความยาวสูงสุดของ e5 มาจากความจำ ต้องตรวจก่อน implement ตัวเลขหน่วยความจำและความเร็วทั้งหมดเป็นการประมาณ
