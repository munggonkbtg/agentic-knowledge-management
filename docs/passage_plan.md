# แผน implement node `Passage` ใน Document Dependency Graph

วันที่เขียน: 2026-12-08 สถานะ: **ระยะที่ 0–4 ทำแล้ว (2026-12-08) ยกเว้น deploy ขึ้น Vercel; ระยะที่ 5 พักไว้**

เอกสารนี้ต่อจาก `docs/pilot_plan.md` และ `docs/decisions.md` (ข้อล่าสุดคือ 67) ทุกตัวเลขในเอกสารนี้นับจาก
`output/dev-pods-01/` (6 หน้า, 69 sections) เว้นแต่จะบอกไว้เป็นอย่างอื่น

## 1. สรุป

เพิ่ม node ชนิดที่สามชื่อ `Passage` เก็บข้อความของแต่ละ Section ที่แบ่งเป็นชิ้นขนาดพอดีกับ embedding model
โดยแพ็ก block (paragraph, list, code_block, table) ที่ ingest แยกไว้แล้วใน `corpus/units.jsonl`
ไม่ใช้ LLM ไม่มี overlap และไม่ข้ามขอบ Section

สิ่งที่ตกลงกันแล้วในการคุยวันที่ 2026-12-08:

| เรื่อง | ข้อตกลง |
|---|---|
| ชื่อ node | `Passage` (label ใน Neo4j: `:DGNode:Passage`) |
| Edge จาก Section ไป Passage | ใช้ `CONTAINS` เดิม ไม่สร้าง `HAS_PASSAGE` |
| Edge ลำดับ | `NEXT_PASSAGE` (ชนิดใหม่) เฉพาะภายใน Section เดียวกัน |
| ระดับของ `DEPENDS`, `REFERENCES`, `RELATED` | อยู่ที่ Section เหมือนเดิม (ข้อตกลง 1 ธ.ค.) |

## 2. เหตุผลและหลักฐานจากข้อมูล

- 12 จาก 69 sections ยาวเกิน 512 tokens ของ multilingual-e5-large จึงถูกตัดท้ายตอนทำ embedding ใน G2
  (`truncated_for_embedding`) ส่วนท้ายของ sections เหล่านี้ไม่มีผลต่อ `RELATED` และการคัดคู่ใน G4
- ขนาด Section (tiktoken): มัธยฐาน 200, p90 647, สูงสุด 1,044
- มี block อยู่แล้ว 310 ชิ้น ทุกชิ้นมี parent เป็น section (มัธยฐาน 3 ชิ้นต่อ section, สูงสุด 23)
  มี 2 sections ที่ไม่มี block เลย (มีแต่หัวข้อ)
- block ที่ใหญ่กว่า 384 tokens มี 3 ชิ้น: list 695, list 556, code_block 401
- ข้อความของ Section คือบรรทัดหัวข้อ ตามด้วย block ของตัวเอง ไม่รวม subsection
  เมื่อลบ whitespace ออก การต่อ block ตามลำดับตรงกับท้ายข้อความ Section ครบ 69 จาก 69
  (ถ้าเทียบตรงตัวอักษรจะตรง 64 จาก 69 เพราะช่องว่างรอบ list ต่างกัน)

## 3. ขอบเขต

ทำในแผนนี้:

1. ตัวแบ่ง Passage (ฟังก์ชันล้วน ทดสอบได้โดยไม่ต้องมี model)
2. ต่อเข้า G1 เขียนไฟล์ใหม่ ตรวจความถูกต้อง และสถิติ
3. โหลดเข้า Neo4j ใน G5 พร้อม check
4. แสดงใน Graph viewer
5. การทดลองวัดว่า Passage ช่วยจริงหรือไม่ (ระยะที่ 5 พักไว้ก่อน)

ไม่ทำในแผนนี้:

- ไม่เปลี่ยน `nodes.jsonl`, `edges_structural.jsonl`, embeddings ของ Section, `RELATED`, G3, G4
  ดังนั้น run เดิมและ cache ของ LLM ยังใช้ได้ทั้งหมด
- ไม่สร้าง edge เชิงความหมายที่ระดับ Passage
- ไม่ใช้ semantic chunking, proposition, late chunking หรือ LLM เขียนบริบทให้ chunk

## 4. การออกแบบ

### 4.1 Schema ของ `Passage`

เพิ่ม class ใหม่ `Passage` ใน `src/depgraph/shared/schemas.py` (ไม่ยัดลง `Node` เพราะ `Node` ใช้ `extra="forbid"`
และมี field ที่ Passage ไม่มี เช่น `truncated_for_embedding`)

| Field | ชนิด | ความหมาย |
|---|---|---|
| `node_id` | str | `<section_id>#psg<k>` โดย k เริ่มที่ 1 |
| `node_type` | `"Passage"` | เท่ากับ label ใน Neo4j |
| `doc_id` | str | เอกสารต้นทาง |
| `parent_id` | str | `node_id` ของ Section |
| `heading_path` | list[str] | คัดลอกจาก Section |
| `order` | int | ลำดับภายใน Section เริ่มที่ 1 |
| `text` | str | ข้อความของ block ที่ต่อกันด้วยบรรทัดว่าง ไม่มีบรรทัดหัวข้อ ไม่มี prefix |
| `content_hash` | str | `sha256_text(text)` |
| `n_tokens` | int | tiktoken ตาม `dataset.yaml` นับจาก `text` |
| `n_tokens_embed` | int | tokens ที่ embedding model เห็น รวม prefix, heading path และ special tokens |
| `unit_ids` | list[str] | `unit_id` ของ block ต้นทาง ตามลำดับ |
| `split_block` | bool | จริงเมื่อ Passage นี้เป็นส่วนหนึ่งของ block ที่ถูกแบ่ง |
| `passage_version` | str | เช่น `passage-v1` |
| `run_id` | str | เหมือน node อื่น |

รูปแบบ id ใช้ `#psg<k>` ตามแบบ id ของ block ใน dataset (`#p1`, `#l5`, `#c11`)
แทน `#passage/<k>` ที่เสนอไว้ตอนคุย เพราะ `/` ถูกใช้คั่น section ซ้อนอยู่แล้ว

ข้อจำกัดที่รู้: id ผูกกับลำดับ ถ้ามีย่อหน้าแทรกต้น Section เนื้อหาใต้ id เดิมจะเปลี่ยน
การตรวจว่า Passage เปลี่ยนหรือไม่จึงต้องดู `content_hash` ไม่ใช่ id

### 4.2 Edge

| Edge | จาก → ไป | `method` | `attrs` | หมายเหตุ |
|---|---|---|---|---|
| `CONTAINS` | Section → Passage | `passage-v1` | ว่าง | `cross_document: false`, `directed: true` |
| `NEXT_PASSAGE` | Passage k → Passage k+1 | `passage-v1` | ว่าง | ภายใน Section เดียวกันเท่านั้น |

- `EdgeType` ใน `schemas.py` เพิ่ม `"NEXT_PASSAGE"` ต่อท้าย (ลำดับมีผลกับ `EDGE_TYPES` ใน `neo4j_store.py`)
- `method` เป็นตัวแยก `CONTAINS` ที่มาจากโครงสร้าง markdown ออกจาก `CONTAINS` ที่มาจากตัวแบ่ง
- กฎที่ต้องถือทุกที่: query หรือ check ใดที่ไล่ `CONTAINS` ต้องระบุ label ปลายทาง
- ตัวชี้วัดคุณภาพกราฟ (RQ4) และการเทียบกราฟอัปเดตกับกราฟสร้างใหม่ (RQ3) ต้องไม่นับ edge ที่ปลายทางเป็น Passage
  เพราะ edge เหล่านี้สร้างแบบกำหนดตายตัวและจะดันคะแนนให้สูงเกินจริง

### 4.3 อัลกอริทึม `passage-v1`

ข้อมูลเข้าต่อหนึ่ง Section: block ลูกโดยตรง เรียงตาม `order` โดยใช้**ข้อความหลังลบ masked links แล้ว**
(decision 51; `masked_texts()` ใน `g1_structural.py` คืนข้อความของ unit ต้นทางซึ่งเป็น block อยู่แล้ว)

งบ token นับด้วย `embedding_token_count()` (`shared/embedding.py` บรรทัด 93) บนข้อความที่จะส่งเข้า model จริง คือ
`" > ".join(heading_path) + "\n\n" + text` เมื่อ `heading_prefix: true`

ขั้นตอน:

1. **จับกลุ่มนำ**: ย่อหน้าที่ลงท้ายด้วย `:` ถูกผูกกับ block ถัดไปเป็นกลุ่มเดียว
   (เช่น "Here is an example:" กับ code block)
2. **แบ่งกลุ่มที่ใหญ่เกิน `max_tokens`** ตามชนิดของ block:
   list ตามรายการระดับบนสุด, table ตามแถว, code_block ตามบรรทัด, paragraph ตามประโยค
   ถ้ายังเกิน ตัดตามจำนวน token เป็นทางสุดท้าย ชิ้นที่ได้ตั้ง `split_block: true`
   รุ่น v1 **ไม่ซ้ำหัวตาราง**ในแต่ละชิ้น เพื่อรักษากฎไม่มีข้อความซ้ำ (ใน dev ตารางใหญ่สุด 201 tokens)
3. **แพ็กแบบ greedy**: เพิ่มกลุ่มถัดไปเข้า Passage ปัจจุบันถ้ารวมแล้วไม่เกิน `target_tokens` ถ้าเกินให้ปิด Passage แล้วเริ่มใหม่
4. **รวมหางสั้น**: ถ้า Passage สุดท้ายสั้นกว่า `min_tokens` และรวมกับตัวก่อนหน้าแล้วไม่เกิน `max_tokens` ให้รวม
5. Section ที่ไม่มี block ไม่มี Passage; Section ที่สั้นกว่า `target_tokens` ได้ Passage เดียว

ผลต้องกำหนดตายตัว: ข้อมูลเข้าเดิมและ config เดิมให้ผลเดิมทุกครั้ง ไม่มีการสุ่ม

### 4.4 Config

เพิ่ม `PassageConfig` ใน `src/depgraph/core/config.py` โดยทุก field มีค่า default
เพื่อให้ `config/*.yaml` ทั้งสี่ไฟล์ใช้ต่อได้โดยไม่ต้องแก้

```yaml
passage:
  enabled: true
  target_tokens: 256     # งบที่ตั้งใจ นับด้วย tokenizer ของ embedding model
  max_tokens: null       # null = embedding.max_tokens (512)
  min_tokens: 40         # หางที่สั้นกว่านี้ถูกรวมกับตัวก่อนหน้า
  heading_prefix: true   # เติม heading path ตอนนับงบและตอน embed (ไม่เก็บใน text)
```

ค่า 256 ผู้วิจัยเลือกเป็นค่าเริ่มต้น (2026-12-08) ส่วน 40 ยังเป็นข้อเสนอ ทั้งสองค่ายังไม่มีผลวัดรองรับ ระยะที่ 5 จะทดลองค่าอื่น

ผลจำลองบน 69 sections (แพ็กอย่างง่าย นับด้วย tiktoken ยังไม่รวม heading prefix จึงต่ำกว่าของจริงเล็กน้อย):

| `target_tokens` | Passage | ต่อ Section | มัธยฐาน (tokens) |
|---|---|---|---|
| 128 | 182 | 2.64 | 95 |
| 256 | 109 | 1.58 | 166 |
| 384 | 85 | 1.23 | 215 |
| 512 | 78 | 1.13 | 215 |

### 4.5 ไฟล์ใหม่ใน `output/<run_id>/`

| ไฟล์ | เนื้อหา | เขียนโดย | อ่านโดย |
|---|---|---|---|
| `passages.jsonl` | Passage หนึ่งบรรทัดต่อหนึ่ง node | G1 | G5, ระยะที่ 5 |
| `edges_passage.jsonl` | `CONTAINS` (Section → Passage) และ `NEXT_PASSAGE` | G1 | G5 |

แยกไฟล์ออกจาก `nodes.jsonl` และ `edges_structural.jsonl` เพื่อให้ fingerprint ของ G2–G4 ไม่เปลี่ยน
เพิ่ม property `passages` และ `edges_passage` ใน `RunLayout` (`src/depgraph/core/layout.py`)

## 5. ขั้นตอน implement

ทำทีละระยะ หยุดรายงานผู้วิจัยหลังระยะที่ 2 และก่อนระยะที่ 5 (ตามหลัก decision 6: ทำทีละขั้น)

### ระยะที่ 0: บันทึกข้อตกลง

- [x] เพิ่ม decision 68–71 ใน `docs/decisions.md`: ชื่อ `Passage`; ใช้ `CONTAINS` พร้อมกฎกรอง label และกฎไม่นับใน RQ3/RQ4;
      `NEXT_PASSAGE`; อัลกอริทึม `passage-v1` และค่า default
- [x] เพิ่มรูปแบบไฟล์ `passages.jsonl` ในหัวข้อ "รูปแบบไฟล์" ของ `docs/pilot_plan.md`

### ระยะที่ 1: ตัวแบ่ง (ยังไม่แตะ pipeline)

ไฟล์ใหม่ `src/depgraph/shared/passages.py`

- [x] `build_passages(section, blocks, count_tokens, cfg) -> list[Passage]` รับตัวนับ token เป็นพารามิเตอร์
      (แบบเดียวกับ `needs_truncation` ใน `build_structural`) เพื่อให้ทดสอบได้โดยไม่โหลด tokenizer
- [x] ฟังก์ชันย่อย: จับกลุ่มนำ, แบ่ง block ใหญ่ตามชนิด, แพ็ก, รวมหางสั้น
- [x] `passage_edges(passages, run_id) -> list[Edge]`
- [x] `PASSAGE_VERSION = "passage-v1"`
- [x] ตรวจกฎ import ใน `tests/test_architecture.py`: `shared/` ห้าม import stage หรือ CLI

ไฟล์ทดสอบใหม่ `tests/test_passages.py`

- [x] Section สั้นได้ Passage เดียว; Section ไม่มี block ได้ศูนย์
- [x] ไม่มี Passage ใดเกิน `max_tokens`
- [x] ย่อหน้านำอยู่กับ block ถัดไปเสมอ
- [x] block ใหญ่ถูกแบ่งตามชนิดและตั้ง `split_block`
- [x] หางสั้นถูกรวม
- [x] รันสองครั้งได้ผลเท่ากันทุก byte
- [x] กฎครอบคลุม: ต่อ `text` ของทุก Passage แล้วลบ whitespace ต้องเท่ากับข้อความ Section ที่ตัดบรรทัดหัวข้อออกและลบ whitespace
- [x] ทดสอบกฎครอบคลุมกับ fixture `tests/fixtures/golden/k8s/units.jsonl` ทุก section

### ระยะที่ 2: ต่อเข้า G1

แก้ `src/depgraph/g1_structural.py`

- [x] หลัง `_build_nodes` เรียก `build_passages` ต่อทุก Section ในขอบเขต ด้วยข้อความ block หลัง mask
- [x] เขียน `passages.jsonl` และ `edges_passage.jsonl`
- [x] เปลี่ยน `G1_VERSION` เป็น `g1-v3` และใส่ค่า `passage.*` ใน `_fingerprint`
      (G1 จะรันใหม่ แต่ `nodes.jsonl` ต้องออกมาเหมือนเดิมทุก byte)
- [x] ขยาย `validate_graph`:
  - Passage ทุกตัวมี `CONTAINS` เข้าหนึ่งเส้นและต้นทางเป็น Section
  - ตัวนับ parent (บรรทัด 276–281) นับแยกตามชนิดปลายทาง
  - `NEXT_PASSAGE` เป็นสายเดียวต่อ Section ไม่แตกกิ่ง ไม่ข้าม Section
  - block ทุกชิ้นอยู่ใน Passage เดียว ยกเว้น block ที่ถูกแบ่ง
  - กฎครอบคลุม (ข้างบน) และไม่มี Passage เกิน `max_tokens`
  - `masked_links_in_text` ตรวจ Passage ด้วย
- [x] สถิติใน `stats/g1_structural.json`: จำนวน Passage, ต่อ Section (มัธยฐาน, สูงสุด), การกระจาย `n_tokens_embed`,
      จำนวน block ที่ถูกแบ่ง, จำนวน Section ที่ไม่มี Passage, และจำนวน `CONTAINS` แยกตามชนิดปลายทาง
- [x] อัปเดต `tests/test_g1.py`, `tests/test_stats.py`, `tests/test_masking.py`

**หยุดรายงาน**: จำนวน Passage จริงเทียบกับตารางในข้อ 4.4, ตัวอย่าง Passage 10 ตัว (รวม 3 block ใหญ่), ผล check ทุกข้อ
และยืนยันว่า `nodes.jsonl` กับ `edges_structural.jsonl` ไม่เปลี่ยน

### ระยะที่ 3: โหลดเข้า Neo4j (G5)

- [x] `src/depgraph/shared/neo4j_store.py`: เพิ่ม `"Passage"` ใน `LOAD_NODES` (บรรทัด 102–105)
- [x] `src/depgraph/g5_neo4j.py`:
  - `edge_files()` (บรรทัด 39–46): `CONTAINS` อ่านจาก `edges_structural` และ `edges_passage`; เพิ่ม `NEXT_PASSAGE`
    ลำดับ key ต้องตรงกับ `EDGE_TYPES` ไม่เช่นนั้น module จะ raise ตอน import
  - วนโหลด node (บรรทัด 174) และตารางนับ (บรรทัด 212) เพิ่ม `Passage` โดยอ่านจาก `passages.jsonl`
  - check ใหม่ใน `CHECKS`: `passages_without_one_section_parent`, `next_passage_across_sections`
  - นับ `CONTAINS` แยกตาม label ปลายทางในผล read-back
  - `sections_without_one_parent`, `EXAMPLE_TARGET`, `EXAMPLE_DEPENDENTS` ระบุ `:Section` อยู่แล้ว ไม่ต้องแก้
- [x] ถ้า `passages.jsonl` ไม่มี (run เก่า) G5 ต้องโหลดได้ตามเดิม
- [x] อัปเดต `tests/test_g5.py`, `tests/test_g5_run.py`, `tests/test_neo4j_store.py`

ข้อควรรู้: ข้อความจะถูกเก็บซ้ำใน Neo4j (ใน `Section.text` และ `Passage.text`) ที่ `concepts/` (1,254 sections)
คาดว่าจะเพิ่มราว 2,000 node ต้องตรวจโควตาของ Aura instance ที่ใช้ก่อนโหลดชุดเต็ม

### ระยะที่ 4: Graph viewer

- [x] `src/depgraph_viz/queries.py` บรรทัด 12: เพิ่ม `"Passage"` ใน `NODE_LABELS`
      (ชนิด edge มาจาก `EDGE_TYPES` จึงได้ `NEXT_PASSAGE` เอง)
- [x] ไล่ตรวจ query ทุกตัวใน `queries.py` ว่าตัวไหนถือว่าปลายทางของ `CONTAINS` เป็น Section (ตรวจแล้ว: ไม่มี query ใดถือว่าปลายทางเป็น Section เพราะทุกตัวกรองด้วย `node_type IN $labels` หรือ `:DEPENDS`; SEARCH ตัด Passage ออก)
- [x] `src/depgraph_viz/models.py` บรรทัด 12: แก้ comment ของ `label`
- [x] `web/src/graph/style.ts`: สีของ node `Passage` และ edge `NEXT_PASSAGE`
- [x] `web/src/graph/layouts.ts`: `EDGE_LENGTH`, `EDGE_ELASTICITY` สำหรับ `NEXT_PASSAGE`; แก้ hint ของ layout hierarchical
- [x] `web/src/components/FilterPanel.tsx`: ซ่อน `Passage` เป็นค่าเริ่มต้น เพื่อให้ภาพรวมระดับ Section อ่านได้เหมือนเดิม
- [x] อัปเดต `tests/test_viz.py`, `web/src/graph/merge.test.ts`, `web/src/api/types.ts`
- [ ] deploy ขึ้น Vercel แล้วเปิดดู Section ที่มี Passage มากที่สุด

### ระยะที่ 5: การทดลอง (พักไว้ก่อน ตามการตัดสิน 2026-12-08)

คำถาม: embedding ระดับ Passage หาปลายทางของลิงก์ที่ซ่อนไว้ได้ดีกว่า embedding ระดับ Section ที่ถูกตัดหรือไม่

- ข้อมูล: `kubernetes/eval/rq1/link_masks.jsonl` (388 ลิงก์; ใน `concepts/` ใช้ได้ 150 ลิงก์, ใน dev มีเพียง 9 จึงใช้ dev วัดไม่ได้)
- วิธี: สำหรับแต่ละลิงก์ที่ซ่อน จัดอันดับ Section ทั้งหมดตามความคล้ายกับ Section ต้นทาง สองแบบ
  - A (เดิม): cosine ของ embedding ระดับ Section
  - B: ค่าสูงสุดของ cosine ระหว่างคู่ Passage ของสอง Section
- ตัวชี้วัด: recall@5, recall@10, MRR ของ Section ปลายทางจริง รายงานรวมและแยกกลุ่ม Section ที่ `truncated_for_embedding`
- Ablation: `target_tokens` 128 / 256 / 384 / 512 และ `heading_prefix` เปิด / ปิด
- ต้นทุน: จำนวน embedding, เวลา, หน่วยความจำ GPU
- ผลลัพธ์: ไฟล์ใหม่ `passage_embeddings.npy`, `passage_embedding_ids.json` และรายงานใน `output/<run_id>/stats/`
- การตัดสินใจหลังทดลอง: ถ้า B ดีกว่า A ชัดเจน จึงเสนอเปลี่ยน G2 ไปใช้คะแนนระดับ Passage ซึ่งทำให้ `RELATED` เปลี่ยน
  และต้องรันใหม่ตั้งแต่ G2 ถ้าไม่ดีกว่า เก็บ Passage ไว้ใช้เป็นหน่วยหลักฐานและหน่วยแสดงผลเท่านั้น

ข้อสังเกตจากงานวิจัยที่ควรคุมในการทดลอง (อ่านเฉพาะ abstract): Kuehlkamp และคณะ (2026) พบว่าการค้นสองขั้น
(Section ก่อนแล้วค่อยลงหน่วยย่อย) ทำให้ผลแย่ลง จึงใช้การค้นที่ Passage แล้วรวมขึ้นเป็น Section ตามแบบ B

## 6. เกณฑ์ยอมรับ

1. `uv run pytest`, `ruff` และ `mypy` ผ่านทั้งหมด
2. `nodes.jsonl` และ `edges_structural.jsonl` ของ `dev-pods-01` เหมือนเดิมทุก byte เทียบก่อนและหลัง
3. กฎครอบคลุมผ่านทุก Section ใน `dev-pods-01` และใน `concepts/` — ผ่านแล้ว (2026-12-08, decisions 74-75: 1,997 passages, ทุกการตรวจเป็น 0)
4. ไม่มี Passage ใดที่ `n_tokens_embed` เกิน `embedding.max_tokens`
5. ไม่มี masked link เหลือในข้อความ Passage
6. จำนวน node และ edge ที่อ่านกลับจาก Neo4j เท่ากับในไฟล์ และ check ของ G5 ผ่านทั้งหมด
7. G2, G3, G4 รันซ้ำได้โดยไม่ embed ใหม่และไม่เรียก LLM ใหม่
8. Graph viewer แสดง Passage ใต้ Section และซ่อนได้

## 7. ความเสี่ยง

| ความเสี่ยง | ผล | การกัน |
|---|---|---|
| query ที่ไล่ `CONTAINS` ได้ Passage ปนมา | ผลการหาผลกระทบผิด | กฎกรอง label; test สำหรับ query ใน viewer และ G5 |
| สถิติ `CONTAINS` เทียบกับ run เก่าไม่ได้ | อ่านผลผิด | รายงานแยกตามชนิดปลายทางเสมอ |
| กฎครอบคลุมไม่ผ่านกับ dataset แบบ CommonMark | G1 หยุด | ทดสอบกับ fixture `mini-commonmark` ตั้งแต่ระยะที่ 1 |
| block ใหญ่ที่แบ่งตามชนิดไม่ได้ (เช่น ประโยคเดียวยาวมาก) | Passage เกินงบ | ทางสุดท้ายตัดตาม token และนับใน stats |
| ตารางใหญ่ถูกแบ่งโดยไม่มีหัวตาราง | embedding ของชิ้นหลังขาดบริบท | นับจำนวนใน stats; ถ้าพบใน `concepts/` ให้ออกแบบ v2 |
| id ผูกกับลำดับ | การอัปเดตทีละเอกสารเทียบ id ตรง ๆ ไม่ได้ | ใช้ `content_hash` ตรวจการเปลี่ยน; บันทึกเป็นข้อจำกัด |
| โควตา Aura | โหลดชุดเต็มไม่ได้ | ตรวจโควตาก่อนระยะที่ 3 บน `concepts/` |

## 8. การตัดสินของผู้วิจัย

ตัดสินแล้ว (2026-12-08):

1. ใช้ `target_tokens: 256` เป็นค่าเริ่มต้น
2. สร้าง Passage ภายใน G1 ไม่เพิ่ม stage
3. ซ่อน Passage เป็นค่าเริ่มต้นใน viewer

4. ระยะที่ 5 (การทดลอง) **พักไว้ก่อน** ยังไม่ทำจนกว่าผู้วิจัยจะสั่ง

## 9. อ้างอิง

อ่านเฉพาะ abstract หรือส่วนที่ค้นพบ ไม่ได้อ่าน full text

- Qu, Tu, Bao (2025). *Is Semantic Chunking Worth the Computational Cost?* https://aclanthology.org/2025.findings-naacl.114
- Shaukat, Adnan, Kuhn (2026). *A Systematic Investigation of Document Chunking Strategies and Embedding Sensitivity.* https://arxiv.org/abs/2603.06976
- Kuehlkamp, Moreira, Rund (2026). *Does Document Structure Help Dense Retrieval? A Placebo-Controlled Ablation of Four Mechanisms Across Two Corpora.* https://arxiv.org/abs/2610.10170
- Yang (2026). *Structure-Aware Semantic Chunking with Title-Chain Prefixes.* https://arxiv.org/abs/2608.00824
- Jimeno Yepes, You, Milczek, Laverde, Li (2024). *Financial Report Chunking for Effective Retrieval Augmented Generation.* https://arxiv.org/abs/2402.05131
- Neo4j, *Lexical Graph with Sibling Structure* (เอกสารอ้างอิง ไม่ใช่ paper). https://graphrag.com/reference/knowledge-graph/lexical-graph-sibling-structure/
