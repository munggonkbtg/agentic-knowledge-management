# ออกแบบการสร้าง `REFERENCES` ใหม่: path, ลิงก์ และการเอ่ยชื่อเอกสาร

วันที่เขียน: 2026-12-15 สถานะ: **ผู้วิจัยรับแนวทางแล้ว (REFERENCES = ลิงก์, การเอ่ยชื่อ = MENTIONS) ระยะ 1 เสร็จ (หัวข้อ 16) รอ label 50 คู่** ยังไม่แก้ `src/`

อ้างอิง: [`upload_plan.md`](upload_plan.md), [`impact_eval_plan.md`](impact_eval_plan.md), decision 7, 8, 70, 77, 78, 94
ตัวเลขทุกตัวนับจาก `output/exp-impact-01/corpus` (Kubernetes 419 หน้า) ด้วย probe ในภาคผนวก A

## 1. สรุปสั้น

| คำถาม | ข้อสรุป |
|---|---|
| ต้องระบุ path ไหม | ต้องมี path เพราะ path คือ id ของเอกสาร แต่**ไม่ต้องให้คนพิมพ์เอง** ระบบเสนอให้ได้ |
| เก็บทุกไฟล์ในโฟลเดอร์เดียวได้ไหม | ได้ถ้าเป็นคลังใหม่ที่ชื่อไฟล์ไม่ซ้ำกัน แต่ใช้กับคลัง Kubernetes ไม่ได้ เพราะชื่อไฟล์ชนกัน 8 กลุ่ม (`_index.md` ×75) และลิงก์ 2,344 ลิงก์จะเสีย |
| สร้าง `REFERENCES` จากการเอ่ยชื่อแทนลิงก์ได้ไหม | **ไม่ควรแทน** การจับชื่อแบบตรงตัวได้ precision ราว 13% และ recall ราว 46% เมื่อเทียบกับลิงก์จริง |
| แล้วการเอ่ยชื่อมีประโยชน์ไหม | มี ในฐานะ edge ชนิดใหม่ `MENTIONS` ที่แยกจาก `REFERENCES` สร้างแบบ deterministic และต้องผ่าน gate จากการวัดก่อนเข้า pipeline |
| Fuzzy / semantic / LLM | ยังไม่ทำ เพราะ semantic ซ้ำกับ `RELATED` และ LLM ซ้ำกับ `DEPENDS` ส่วน fuzzy เพิ่ม false positive |

## 2. Current System Analysis

### 2.1 `REFERENCES` สร้างอย่างไร

`REFERENCES` มาจากลิงก์ที่ผู้เขียนใส่ไว้จริงเท่านั้น ระบบไม่ได้เดา:

1. G0 ingest: `shared/ingest/markdown.py: build_edges` ดึงลิงก์ markdown, reference-style, HTML `<a>` และ shortcode
   ของ Hugo จากทุก block (และส่วน heading ของ section)
2. `dialect.resolve` แปลงลิงก์เป็นเอกสาร: commonmark ใช้ `commonmark.py: resolve_path` (path สัมพัทธ์จากไฟล์ต้นทาง)
   ส่วน hugo ใช้ `url_index` (URL `/docs/...`) ถ้าลิงก์มี `#anchor` ที่ตรงกับ section ใด ก็จะชี้ไปที่ section นั้น
3. G1: `g1_structural.py: _lift_references` ยกทั้งต้นทางและปลายทางขึ้นเป็น Section ลิงก์ที่ชี้ทั้งหน้าจะไปที่ `_intro`
   (decision 7) แล้วรวมลิงก์ซ้ำเป็น `count` ตัด masked links ของ RQ1 ออก (decision 8, 74)
4. evidence ที่เก็บไว้: `anchor_text`, `raw_link`, `resolution`, `dataset_edge_ids` ทำให้ย้อนกลับไปหาลิงก์ต้นฉบับได้ทุก edge

ตัวเลข (exp-impact-01): ลิงก์ markdown 5,843, HTML 26, shortcode 440 → resolve ได้ 2,344, ภายนอก 3,267,
resolve ไม่ได้ 698 (ส่วนใหญ่เป็น glossary tooltip ที่อยู่นอก scope) ได้ `REFERENCES` ระดับ corpus 2,307 edge
(ข้ามเอกสาร 1,943) ครอบคลุม 1,499 คู่เอกสาร

### 2.2 path ทำหน้าที่อะไรบ้าง

| หน้าที่ | ที่อยู่ในโค้ด | ถ้าไม่มี path จะเกิดอะไร |
|---|---|---|
| id ของเอกสาร = `id_prefix + dest_path` | `depgraph_upload/service.py`, `plan.py` | ต้องหา id แบบอื่นที่คงที่และไม่ซ้ำ |
| ฐานของ id ของ Section และ Passage | `markdown.py` (ส่วน document > section > block) | id เปลี่ยน → embedding cache, LLM cache และ label เก่าใช้ไม่ได้ |
| แยกอัปเดตกับเอกสารใหม่ | `store.py: detect`, `path_key` | ต้องจับคู่ด้วยชื่อไฟล์หรือเนื้อหาแทน |
| scope ของ run (`scope.include/exclude`) | `dataset.yaml`, `ingest/dataset.py: scope_reason` | glob ตามโฟลเดอร์ใช้ไม่ได้ |
| resolve ลิงก์สัมพัทธ์และ URL | `resolve_path`, hugo `url_index` | ลิงก์ 2,344 ลิงก์ resolve ไม่ได้ |
| history และ versions | `data/_kb/history/<path>/`, `versions.jsonl` | ต้องย้ายข้อมูล |

### 2.3 ข้อจำกัดของระบบปัจจุบัน

- ผู้ใช้ต้องกรอก `dest_path` เองทุกไฟล์ (`service.py: plan` ปฏิเสธถ้าไม่มี) ทั้งที่กรณีอัปเดตส่วนใหญ่ระบบเดาได้
- เอกสารที่เอ่ยชื่อเอกสารอื่นโดยไม่ใส่ลิงก์จะไม่มี edge เชื่อมกันเลย เว้นแต่ embedding (`RELATED`) หรือ LLM (`DEPENDS`) จะเจอเอง
- ลิงก์ไปยังเอกสารที่ไม่มีในคลังถูกนับไว้ใน `unresolved_links.jsonl` แต่ไม่เคยถูกใช้ต่อ

## 3. ทดสอบสมมติฐานของผู้ใช้กับข้อมูลจริง

### 3.1 "เก็บทุกไฟล์ในโฟลเดอร์เดียว ไม่ต้องใช้ path"

- ชื่อไฟล์ชนกัน 8 กลุ่ม: `_index.md` ×75, `overview.md` ×4, `certificates.md`, `kubernetes-api.md`, `namespaces.md`,
  `kubectl.md`, `kubeadm-certs.md`, `kubeadm-upgrade.md` อย่างละ 2 ไฟล์ ถ้ารวมไว้โฟลเดอร์เดียวต้องเปลี่ยนชื่ออย่างน้อย 83 ไฟล์ (เก็บชื่อเดิมไว้กลุ่มละหนึ่งไฟล์)
- ลิงก์ที่ผู้เขียนเขียนเป็น path หรือ URL (เช่น `/docs/concepts/workloads/pods/init-containers/`) จะ resolve ไม่ได้
  ต้องเขียน resolver ใหม่ที่จับคู่ด้วยชื่อไฟล์ ซึ่งก็จะเจอปัญหาชื่อชนกันข้อเดิม
- id ของ Section ทุกตัวเปลี่ยน → label ของ RQ1 (388 masks), batch label ของ DEPENDS และ gold ของ impact eval ใช้ไม่ได้

**ข้อสรุป**: ข้อเสนอนี้ถูกครึ่งหนึ่ง สิ่งที่สร้างภาระให้ผู้ใช้คือการต้อง*พิมพ์* path เอง ไม่ใช่การที่ระบบ*มี* path
จึงแก้ที่ UX: ให้ระบบเสนอ `dest_path` เอง (หัวข้อ 8.3) ส่วนคลังใหม่ที่ไม่มีโครงโฟลเดอร์จะเก็บแบบแบนก็ได้อยู่แล้ว
เพราะ commonmark dialect ไม่บังคับให้มีโฟลเดอร์ ขอเพียงชื่อไฟล์ไม่ซ้ำกัน ซึ่ง `detect` ตรวจให้อยู่แล้ว

### 3.2 "ตรวจว่าเนื้อหาเอ่ยชื่อเอกสารอื่นไหม แล้วสร้าง `REFERENCES` เอง"

ทดลองจับ `title` ของทุกเอกสารแบบตรงตัวทั้งคำ (ไม่สนตัวพิมพ์เล็กใหญ่) ในข้อความ paragraph/list/table ของเอกสารอื่น:

| วัด | ค่า |
|---|---|
| คู่เอกสารที่มีลิงก์จริง | 1,499 |
| คู่ที่ title ของปลายทางปรากฏในต้นทาง | 5,122 |
| คู่ที่ทั้งเอ่ยชื่อและมีลิงก์ | 685 |
| precision ถ้าถือลิงก์เป็นคำตอบ | 685 / 5,122 ≈ 13% |
| recall ของลิงก์ | 685 / 1,499 ≈ 46% |

title ที่ทำให้เกิดคู่ผิดมากที่สุดคือคำทั่วไป เช่น "Example" 534 คู่, "Configuration" 418, "Pods" 226, "Tasks" 219,
"Reference" 217 และมี title ซ้ำกัน 3 ชื่อ ("Configuration", "Service Catalog", "Example")

precision 13% ต่ำกว่าความแม่นยำจริง เพราะการเอ่ยชื่อบางครั้งก็ถูกต้องแม้ไม่มีลิงก์ แต่ตัวเลขก็พอบอกได้ว่า
**การเอาการเอ่ยชื่อมาแทนลิงก์จะทำให้ `REFERENCES` แย่ลงมาก** ส่วน recall 46% บอกว่าผู้เขียนมักใช้ anchor text
ที่ไม่ตรงกับ title (เช่น "init containers" ลิงก์ไป `init-containers.md` ได้ แต่ "this page", "here" หรือชื่อย่อจับไม่ได้)

**ข้อสรุป**: เก็บ `REFERENCES` จากลิงก์ไว้ตามเดิม การเอ่ยชื่อเป็นข้อมูลอีกชนิดหนึ่ง (อาจเป็นการอ้างถึงหรือแค่ใช้คำเดียวกัน)
จึงควรเป็น edge ชนิดใหม่ที่ระบุความไม่แน่นอนไว้ชัด ไม่ใช่เอามาปนกับลิงก์

## 4. Research Findings

| ประเด็น | สิ่งที่งานวิจัยพบ | นำมาใช้อย่างไร |
|---|---|---|
| Link probability หรือ keyphraseness | Mihalcea & Csomai (2007) วัดว่า n-gram หนึ่ง "มักเป็นลิงก์" แค่ไหนจากสัดส่วนครั้งที่มันเป็น anchor ส่วน Milne & Witten (2008) นิยาม link probability = จำนวนบทความที่ใช้วลีนั้นเป็น anchor หารด้วยจำนวนบทความที่เอ่ยวลีนั้น ใช้ตัดวลีทั่วไปทิ้งก่อน disambiguate และได้ทั้ง precision และ recall เกือบ 75% บน Wikipedia | คำนวณจากลิงก์ที่คลังมีอยู่แล้ว ไม่ต้องเขียน stoplist |
| Entity linking pipeline | Shen, Wang & Han (2015) สรุปว่า entity linking มี 3 ขั้น: สร้าง candidate จากพจนานุกรม alias, จัดอันดับ candidate (ใช้ prior, บริบท, ความสัมพันธ์) และตัดสินว่า mention นั้นไม่มีคำตอบในฐานความรู้ (NIL) | ออกแบบเป็น alias index → filter → ทิ้ง alias ที่กำกวม |
| Dense / zero-shot linking | Wu et al. (2020, BLINK) ใช้ bi-encoder ดึง candidate แล้วใช้ cross-encoder จัดอันดับ เหมาะกับฐานความรู้ระดับล้าน entity ที่มี alias ไม่ครบ | คลังนี้มีระดับพันเอกสาร และ G2 มี embedding อยู่แล้ว จึงยังไม่คุ้ม |
| Fuzzy matching | Navarro (2001) สำรวจ approximate string matching ที่ใช้ edit distance ซึ่งเหมาะกับ typo ในสตริงยาว แต่กับคำสั้นจะได้คู่ผิดเยอะ (เช่น "Pod" กับ "Pods" ห่างกันแค่ 1) | ไม่ทำในรอบแรก |
| Multi-pattern matching | Aho & Corasick (1975) จับ pattern หลายพันตัวในรอบเดียว ใช้เวลาเชิงเส้นตามความยาวข้อความ | คลังระดับพันเอกสาร ใช้ regex หรือ dict ของ n-gram จาก stdlib ก็พอ ถ้า alias เกินหมื่นตัวค่อยพิจารณาใหม่ |
| Rank fusion | Cormack, Clarke & Büttcher (2009) เสนอ RRF ที่รวมหลาย ranking โดยไม่ต้องปรับน้ำหนัก ซึ่ง impact eval ใช้อยู่แล้ว | ถ้าจะใช้ `MENTIONS` ใน impact ก็เพิ่มเป็นอีกหนึ่ง graph expansion |
| แนวปฏิบัติในเครื่องมือจริง | Obsidian แยก "Linked mentions" ออกจาก "Unlinked mentions" ในหน้า Backlinks แสดง unlinked เป็นข้อเสนอให้คนกดเปลี่ยนเป็นลิงก์ และเตือนว่าชื่อซ้ำอาจชี้ผิดโน้ต ในฟอรัมผู้ใช้คลังใหญ่บ่นเรื่อง false positive จนมี plugin ไว้ซ่อนส่วนนี้ | ยืนยันการแยก edge เป็น 2 ชนิด และว่าต้องมีตัวกรอง |

ผลจากคลังของเราเอง ตรงกับงานวิจัยว่า link probability แยกคำทั่วไปออกได้ (probe ภาคผนวก A นับเฉพาะ anchor ที่ตรงกับ title เป๊ะ):

| alias → เอกสาร | anchor ตรง / ปรากฏทั้งหมด | link prob |
|---|---|---|
| "Example" → `hugo-shortcodes/example1.md` | 0 / 1,446 | 0.000 |
| "Configuration" → `concepts/configuration/_index.md` | 1 / 1,080 | 0.001 |
| "Pods" → `workloads/pods/_index.md` | 12 / 2,256 | 0.005 |
| "Ephemeral Containers" → `ephemeral-containers.md` | 1 / 25 | 0.040 |
| "Init Containers" → `init-containers.md` | 5 / 60 | 0.083 |
| "Pod Lifecycle" → `pod-lifecycle.md` | 3 / 4 | 0.750 |
| "Namespaces" → `working-with-objects/namespaces.md` | 0 / 180 | 0.000 |

ข้อสังเกตที่ต้องบอกตรง ๆ: คำทั่วไปอยู่ที่ ≤ 0.005 ส่วนชื่อเฉพาะอยู่ที่ ≥ 0.04 ห่างกันราว 10 เท่า แต่ "Namespaces"
ซึ่งเป็นหน้าแนวคิดจริงได้ 0 เพราะ anchor ในคลังมักเป็น "namespace" หรือ glossary tooltip
**link probability จึงใช้ได้ดีในฐานะสัญญาณ แต่ต้องทำ normalization (เอกพจน์/พหูพจน์ และนับ glossary shortcode ด้วย)
และตั้ง threshold จาก gold ไม่ใช่เดาเอา** (หัวข้อ 10)

## 5. Solution Comparison Matrix

คะแนน 1–5 (5 = ดีที่สุดสำหรับคลังนี้) ส่วน Cost คือค่าใช้จ่ายต่อการ rebuild ทั้งคลัง

| แนวทาง | Accuracy | Performance | Scalability | Maintainability | Complexity (5 = ง่าย) | Cost | เหตุผลหลัก |
|---|---|---|---|---|---|---|---|
| ลิงก์ (ปัจจุบัน) | 5 (precision) / 2 (coverage) | 5 | 5 | 5 | 5 | 0 | มาจากเจตนาของผู้เขียน แต่ได้เฉพาะที่มีลิงก์ |
| Exact title match | 1 | 5 | 5 | 5 | 5 | 0 | precision ≈ 13% ตามหัวข้อ 3.2 |
| Exact + alias + link prob + กรองชื่อกำกวม | 3–4 (ต้องวัด) | 5 | 4 | 4 | 4 | 0 | deterministic อธิบายได้ทุก edge และใช้ข้อมูลที่มีอยู่แล้ว |
| Fuzzy (edit distance) | 2 | 3 | 3 | 3 | 3 | 0 | จับ typo ได้ แต่คำสั้นจะได้คู่ผิดเพิ่ม และต้องเพิ่ม dependency หรือเขียนเอง |
| Semantic (embedding) | 3 | 3 | 3 | 4 | 4 | GPU | ทำแล้วในชื่อ `RELATED` (G2) ถ้าทำซ้ำจะได้ edge ซ้อนกัน |
| LLM extraction | 4 | 1 | 2 | 2 | 2 | LLM ทุกคู่ | `DEPENDS` (G3/G4) เป็น LLM judge อยู่แล้ว ช้า ต้องเปิด server และผลขึ้นกับ prompt |
| Hybrid ครบทุกชั้น | 4 | 2 | 2 | 1 | 1 | สูง | ระบบนี้ก็เป็น hybrid อยู่แล้ว (ลิงก์ + `RELATED` + `DEPENDS`) ถ้าเพิ่มทุกชั้นใน `REFERENCES` จะซ้ำซ้อน |

**แนวทางที่แนะนำ**: เก็บลิงก์ไว้เป็น `REFERENCES` ตามเดิม แล้วเพิ่ม `MENTIONS` จาก exact + alias + link prob
ส่วน fuzzy, semantic และ LLM ให้เป็นทางเลือกหลังจากวัดแล้วเห็นว่า recall ยังขาด

## 6. Recommended Architecture

```mermaid
flowchart LR
    U[Upload .md<br/>dest_path เสนอโดยระบบ] --> D[(data/docs/)]
    D --> G0[G0 ingest<br/>units + links]
    G0 --> G1
    subgraph G1[G1 structural - deterministic]
        L[REFERENCES<br/>จากลิงก์ - ไม่เปลี่ยน]
        A[alias index<br/>title / linktitle / aliases / filename]
        P[link probability<br/>จากลิงก์ที่มีอยู่]
        M[MENTIONS<br/>scan + filter + lift]
        A --> M
        P --> M
        L -. คู่ที่มีลิงก์แล้วข้าม .-> M
    end
    G1 --> G2[G2 RELATED<br/>embedding]
    G2 --> G34[G3/G4 DEPENDS<br/>LLM]
    G34 --> G5[(G5 Neo4j)]
    G1 --> G5
```

Separation of concerns:
- `REFERENCES` = ผู้เขียนตั้งใจลิงก์ (ข้อเท็จจริง) ไม่เปลี่ยนโค้ด ไม่เปลี่ยน id
- `MENTIONS` = ข้อความเอ่ยชื่อเอกสารอื่น (สัญญาณที่มีความไม่แน่นอน) ใช้ method version ของตัวเอง
- `RELATED` = เนื้อหาคล้ายกัน, `DEPENDS` = LLM ตัดสินว่าต้องอ่านอีกหน้าก่อน
- ผู้ใช้กราฟ (impact eval, viewer, RQ4) เลือกได้ว่าจะรวม edge ชนิดใด

`MENTIONS` อยู่ใน G1 เพราะไม่ต้องใช้ GPU หรือ LLM ได้ fingerprint ของ stage เดิม และใช้ข้อความ Section
ที่ mask แล้ว (decision 74) จึงไม่เอาลิงก์ที่ถูก mask กลับเข้ากราฟ

## 7. Data Model

`REFERENCES` ไม่เปลี่ยน (`ReferencesAttrs`: `count`, `source_unit_ids`, `dataset_edge_ids`, `target_kind`)

edge ใหม่ต่อท้าย `EdgeType` (`shared/schemas.py`) ตามแบบของ decision 70 และ 77:

| Field | ค่า |
|---|---|
| `edge_type` | `MENTIONS` |
| `source` → `target` | Section → Section (ปลายทางคือ `_intro` ของหน้า ตามกฎของ decision 7) |
| `directed` | `true` |
| `method` | `mention-v1` |
| `cross_document` | `true` เสมอ (ไม่สร้างการเอ่ยชื่อตัวเอง) |
| `attrs.alias` | ข้อความที่จับได้ (normalize แล้ว) |
| `attrs.alias_source` | `title` / `linktitle` / `alias` / `filename` |
| `attrs.link_prob` | ค่าของ alias → เอกสารนั้น |
| `attrs.count` | จำนวนครั้งใน section ต้นทาง |
| `attrs.source_unit_ids` | block ที่เจอ (เหมือน `REFERENCES`) |

ไฟล์ของ run: `edges_mention.jsonl` (เพิ่มใน `core/layout.py` ที่เดียว ตาม `tests/test_architecture.py`)
G5 โหลดด้วยการเพิ่ม `"MENTIONS": [lay.edges_mention]` ใน `g5_neo4j.py: edge_files` และใน `stats/g1_structural.json`
ให้นับ `mentions_dropped_ambiguous`, `mentions_dropped_low_prob`, `mentions_skipped_has_link`

ตัวอย่าง record:

```json
{"edge_id": "<sha256(MENTIONS|src|dst)>", "edge_type": "MENTIONS",
 "source": "content/en/docs/tasks/debug-application-cluster/debug-running-pod.md#debugging-with-an-ephemeral-debug-container/example-debugging-using-ephemeral-containers",
 "target": "content/en/docs/concepts/workloads/pods/ephemeral-containers.md#_intro",
 "cross_document": true, "directed": true, "method": "mention-v1", "run_id": "exp-impact-01",
 "attrs": {"alias": "ephemeral containers", "alias_source": "title", "link_prob": 0.04, "count": 1,
           "source_unit_ids": [".../example-debugging-using-ephemeral-containers#p2"]}}
```

## 8. Processing Workflow

### 8.1 ขั้นตอน

```mermaid
flowchart TD
    A[documents.jsonl<br/>title, front_matter] --> B[build_alias_index<br/>normalize: NFC, lower, singular]
    E[REFERENCES edges<br/>anchor_text] --> C[link_prob alias→doc]
    B --> C
    C --> F{alias ชี้หลายเอกสาร?}
    F -- ใช่ --> F2[ทิ้ง เว้นแต่มีหนึ่งเอกสารที่อยู่<br/>โฟลเดอร์เดียวกันหรือบรรพบุรุษ]
    F -- ไม่ --> G
    F2 --> G[scan masked block text<br/>ข้าม code / ลิงก์ / heading ของตัวเอง]
    G --> H{link_prob ≥ τ<br/>และ len ≥ 2 คำ หรือมาจาก aliases?}
    H -- ไม่ --> X[นับใน stats]
    H -- ใช่ --> I{คู่ section นี้มี REFERENCES แล้ว?}
    I -- ใช่ --> X
    I -- ไม่ --> J[lift ขึ้นเป็น Section → _intro<br/>รวม count]
```

### 8.2 Pseudocode

```python
def build_mentions(docs, units, references, tau):
    # 1. alias -> set(doc_id)
    aliases = defaultdict(set)
    for d in docs:
        for src, text in alias_candidates(d):          # title, linktitle, front matter aliases, filename stem (not _index)
            aliases[norm(text)].add((d.doc_id, src))

    # 2. link probability from links the authors already wrote
    linked = Counter((norm(e.anchor_text), doc_of(e.target)) for e in references)
    seen = count_occurrences(aliases, masked_text_of(units))   # whole-word, outside code and existing links
    prob = {(a, d): linked[(a, d)] / seen[a] for a, ds in aliases.items() for d, _ in ds if seen[a]}

    # 3. scan and filter
    have_ref = {(section_of(e.source), section_of(e.target)) for e in references}
    out = defaultdict(lambda: {"count": 0, "units": []})
    for b in blocks(units):
        for a in find_aliases(b.masked_text, aliases):          # one compiled regex, longest alias first
            target = pick_target(aliases[a], b.doc_id)           # None if ambiguous
            if target is None or target == b.doc_id:
                stats["dropped_ambiguous_or_self"] += 1; continue
            if prob.get((a, target), 0) < tau and not from_front_matter_aliases(a, target):
                stats["dropped_low_prob"] += 1; continue
            pair = (section_of(b), intro_of(target))
            if pair in have_ref:
                stats["skipped_has_link"] += 1; continue
            out[pair]["count"] += 1; out[pair]["units"].append(b.unit_id); out[pair]["alias"] = a
    return [to_edge("MENTIONS", s, t, v) for (s, t), v in sorted(out.items())]
```

`alias_candidates`, `norm` และ `find_aliases` เป็นฟังก์ชันเล็ก ๆ ที่ใช้ stdlib (`re`, `unicodedata`) เท่านั้น
ส่วน `masked_text_of` และ `section_of` ใช้ของที่ G1 มีอยู่แล้ว

### 8.3 เสนอ `dest_path` อัตโนมัติ (แก้ปัญหาข้อ 1 ของผู้ใช้)

ใน `service.add_file` ถ้าผู้ใช้ไม่ได้ส่ง `dest_path` มา:

1. sha256 ตรงกับไฟล์ใน `docs/` → ใช้ path นั้น (`detect` จะบอก unchanged เอง)
2. ชื่อไฟล์ (`path_key`) ตรงกับเอกสารเดียวใน `docs/` → ใช้ path นั้นและเสนอ `existing_knowledge_update`
3. ตรงกับหลายเอกสาร (เช่น `_index.md`) → ไม่เดา ให้ผู้ใช้เลือกจากรายการ path ที่ตรงกัน
4. ไม่ตรงกับเอกสารใด → `<ชื่อไฟล์>` ที่ราก `docs/` และเสนอ `new_knowledge`

ผู้ใช้ยังแก้ได้ตามเดิม (`PATCH .../files/{id}`) และ decision 78 ยังอยู่ คือผู้ใช้เป็นคนยืนยัน `upload_as`

ทำแล้วในรูปที่ต่างออกไป (decision 95): ระบบไม่ตั้ง path ให้ แต่เสนอเอกสารเดิมที่น่าจะตรงกันจากชื่อไฟล์ (ตัด `-v2`/วันที่,
ชื่อคล้ายกันสำหรับคำที่พิมพ์ผิด), title และ heading พร้อมปุ่ม "Use as update" ดู `depgraph_upload/match.py`

## 9. ตัวอย่าง Input และ Expected Output

Input (block `#p2` ของ `debug-running-pod.md` ใต้หัวข้อ "Example debugging using ephemeral containers"):

```
You can use the `kubectl debug` command to add ephemeral containers to a
running Pod. First, create a pod for the example:
```

| alias ที่จับได้ | ปลายทาง | link prob | ผล | เหตุผล |
|---|---|---|---|---|
| "ephemeral containers" | `concepts/workloads/pods/ephemeral-containers.md` | 0.040 | **`MENTIONS`** | ชื่อเฉพาะ ชี้เอกสารเดียว ไม่มีลิงก์ในคู่นี้ (ถ้า τ ≤ 0.04) |
| "example" | `hugo-shortcodes/example1.md`, `example2.md` | 0.000 | ทิ้ง | ชี้หลายเอกสารและ link prob = 0 |
| "pod" / "pods" | `workloads/pods/_index.md` | 0.005 | ทิ้ง | link prob ต่ำ เป็นคำทั่วไป |
| "kubectl" (ใน code span) | — | — | ไม่จับ | อยู่ใน code span |

Expected output: `MENTIONS` หนึ่ง edge ตามตัวอย่าง record ในหัวข้อ 7 และ stats `dropped_ambiguous_or_self += 1`, `dropped_low_prob += 1`

## 10. Edge Cases

| กรณี | วิธีจัดการ |
|---|---|
| ชื่อเอกสารซ้ำกัน ("Configuration" ×2) | ทิ้ง เว้นแต่มีหนึ่งเอกสารที่อยู่โฟลเดอร์เดียวกันหรือเป็นบรรพบุรุษของต้นทาง แล้วนับใน stats |
| ชื่อย่อ (PDB, HPA) | จับจาก front matter `aliases` เท่านั้น ไม่เดาชื่อย่อเอง เพราะชื่อย่อ 2–4 ตัวอักษรชนกันง่าย |
| เอกพจน์/พหูพจน์ ("Namespace"/"Namespaces") | `norm` ตัด `s` ท้ายคำสุดท้ายแบบง่าย (shortcut: ภาษาอังกฤษเท่านั้น ถ้าคลังมีภาษาไทยค่อยเพิ่มกฎ) |
| สะกดผิด | ไม่จับ ถือเป็นข้อจำกัดที่บอกไว้ ถ้าวัดแล้วพบว่า recall ขาดเพราะเรื่องนี้จริงค่อยพิจารณา fuzzy |
| เปลี่ยนชื่อเอกสาร (title) | alias คำนวณใหม่ทุก run และ id ผูกกับ path จึงไม่เสีย ถ้าเปลี่ยน path ก็เป็นเอกสารใหม่ (upload_plan ไม่รองรับการย้าย) |
| อ้างข้ามเวอร์ชัน ("ใน v1.18 ...") | `MENTIONS` ชี้ฉบับปัจจุบันเสมอ เพราะ Section เป็นของฉบับปัจจุบันเท่านั้น (decision 77) ฉบับเก่าดูผ่าน `HAS_VERSION` |
| อ้างเอกสารที่ไม่มีในคลัง | ไม่สร้าง edge เพราะไม่มี alias ส่วนลิงก์ที่ resolve ไม่ได้ยังอยู่ใน `unresolved_links.jsonl` ตามเดิม |
| เอ่ยชื่อตัวเอง | ข้าม (`target == doc_id`) |
| ข้อความใน code block / code span / URL | ข้าม เหมือนที่ `markdown_and_html_links` ข้าม `<a>` ใน code |
| masked links ของ RQ1 | scan บนข้อความที่ mask แล้ว ซึ่ง anchor text ยังอยู่ ดังนั้น `MENTIONS` อาจหาคู่ที่ถูก mask เจอ จึงต้องไม่เอา `MENTIONS` ไปใช้ตอนวัด RQ1 กับ `REFERENCES` (ดูหัวข้อ 11 ข้อ 3) |
| alias ซ้อนกัน ("Pod" อยู่ใน "Pod Lifecycle") | regex เรียง alias ยาวก่อน และใช้ช่วงที่ไม่ทับกัน |
| คลังโตขึ้น | regex เดียวที่มี alias ราวพันตัวใช้เวลาเชิงเส้นตามความยาวข้อความ ถ้าเกินราวหมื่น alias ค่อยเปลี่ยนเป็นจับ n-gram ผ่าน dict |

## 11. ลด False Positive และ False Negative

False positive (จับเกิน):
1. link probability ต่ำกว่า τ → ทิ้ง (ตัดคำทั่วไป)
2. alias ที่ชี้หลายเอกสาร → ทิ้ง
3. alias คำเดียวต้องมี link prob ≥ τ เสมอ ส่วน alias หลายคำใช้ τ ที่ต่ำกว่าได้ (ตั้งค่าจากข้อมูล)
4. ข้าม code, ลิงก์และ heading ของเอกสารตัวเอง
5. ระบุทุก edge ว่าเป็น `MENTIONS` จึงไม่ปนกับลิงก์ และแต่ละการใช้งานเลือกเองว่าจะใช้หรือไม่

False negative (จับไม่ครบ):
1. alias หลายแหล่ง (`title`, `linktitle`, `aliases`, ชื่อไฟล์)
2. normalization ของเอกพจน์/พหูพจน์และ Unicode NFC
3. นับ anchor ของ glossary shortcode เข้าไปใน link prob ด้วย (กรณี "Namespaces")
4. ส่วนที่ยังขาดหลังจากนี้ปล่อยให้ `RELATED` / `DEPENDS` จัดการ ไม่ต้องแก้ใน `MENTIONS`

## 12. Testing และ Evaluation Strategy

| ระดับ | ชุดข้อมูล | วัด | เกณฑ์ |
|---|---|---|---|
| Unit test | fixture เล็ก: title ซ้ำ, alias ซ้อนกัน, code span, เอ่ยชื่อตัวเอง, คู่ที่มีลิงก์แล้ว | ผลตรงตามที่คาด | ผ่านทุกข้อ |
| Recall ของ matcher | 388 masks ของ RQ1: ลิงก์ถูกแทนด้วย anchor text แล้ว ปลายทางจริงจึงรู้อยู่ | สัดส่วนของ mask ที่ `MENTIONS` หาปลายทางถูก | รายงานพร้อม interval เพื่อใช้ตั้ง τ |
| Precision | สุ่ม 50 คู่ที่มีแต่ `MENTIONS` แล้ว label ด้วยมือตาม flow ของ batch label เดิม | yes / no / unsure | precision ≥ 0.8 (Wilson interval) |
| ผลต่องานจริง | `exp-impact-01`, harness ของ decision 94 | impact recall@10 ของ bm25+REFERENCES เทียบกับ bm25+REFERENCES+MENTIONS แบบ paired | interval ของผลต่างต้องไม่คร่อม 0 |
| Regression | run เดิมที่ปิด `mentions` | `nodes.jsonl`, `edges_structural.jsonl` ต้อง byte เดิม | เหมือนเดิมทุก byte |

Gate: ต้องผ่านทั้ง precision และผลต่องานจริง จึงจะเปิด `mentions.enabled` ใน config หลัก ถ้าไม่ผ่านก็เก็บผลไว้เป็น observation ใน `decisions.md`

ข้อระวัง: mask ของ RQ1 จะใช้วัด recall ของ `MENTIONS` ได้ แต่ห้ามใช้ `MENTIONS` ตอนรายงาน RQ1 ของ `REFERENCES` / `DEPENDS`
เพราะ anchor text ที่เหลืออยู่จะทำให้ข้อมูลที่ซ่อนรั่วกลับเข้าไป (ตรงกับเหตุผลของ decision 74)

## 13. Implementation Plan และ Migration

| ระยะ | งาน | ไฟล์ | แตะ pipeline? |
|---|---|---|---|
| 1. วัด | script ที่อ่าน `output/<run>/corpus` แล้วสร้าง `MENTIONS` ลงไฟล์ใน `experiments/mentions/results/` และรายงาน recall บน masks พร้อมส่งออก 50 คู่ไป label | `experiments/mentions/` (ใช้ `read_jsonl`, `load_gold` จาก `experiments/judge_check.py`) | ไม่ |
| 2. ตัดสิน | label 50 คู่, รัน impact harness, เขียน decision | `docs/decisions.md` | ไม่ |
| 3. pipeline (ถ้าผ่าน gate) | `MENTIONS` ใน `EdgeType`, `edges_mention` ใน `core/layout.py`, ขั้นใหม่ใน G1 ที่มี config `mentions.enabled` (ค่าเริ่มต้นปิด), G5 `edge_files`, สีใน `TYPE_COLORS` ของ `web/src/graph/style.ts`, unit test | `shared/schemas.py`, `core/layout.py`, `g1_structural.py`, `g5_neo4j.py`, `web/src/graph/style.ts`, `tests/` | ใช่ |
| 4. upload UX (ทำแยกได้ ไม่ขึ้นกับระยะ 1–3) | เสนอ `dest_path` ตามหัวข้อ 8.3, แสดงในหน้า Upload ว่าระบบเดาจากอะไร | `depgraph_upload/service.py`, `web/src/upload/FileTable.tsx`, test | ใช่ (upload เท่านั้น) |

Migration:
- เป็นการเพิ่มอย่างเดียว: id ของ Document, Section และ Passage เดิม, `REFERENCES` และ edge id เดิมไม่เปลี่ยน
- ถ้าปิด `mentions.enabled` ไว้ fingerprint ของ G1 ก็เดิม run เก่าไม่ต้อง rebuild
- ถ้าเปิด G1 จะ rebuild (fingerprint เปลี่ยนตาม config) แต่ embedding cache ของ G2 และ LLM cache ของ G3/G4 ยังใช้ได้
  เพราะ id และข้อความของ Section ไม่เปลี่ยน
- viewer ที่ไม่รู้จัก `MENTIONS` จะได้สีเริ่มต้น (`typeColor` fallback) จึงไม่พัง

## 14. ข้อสมมติและสิ่งที่ต้องตัดสิน

ข้อสมมติ:
- คลังเป้าหมายยังเป็น markdown ที่ผู้เขียนใส่ลิงก์ไว้บ้าง (เช่น Kubernetes) ถ้าคลังจริงแทบไม่มีลิงก์เลย link prob จะคำนวณไม่ได้
  และต้องพึ่ง document frequency กับ front matter `aliases` แทน ซึ่ง precision จะต่ำลง
- ตัวเลข precision 13% ในหัวข้อ 3.2 ถือลิงก์เป็นคำตอบ จึงต่ำกว่าความจริง ตัวเลขจริงต้องได้จากการ label ในระยะ 2

ต้องตัดสิน (ผู้วิจัย):
1. ยอมรับให้ `REFERENCES` เป็นลิงก์เท่านั้น และให้การเอ่ยชื่อเป็น `MENTIONS` แยกต่างหากหรือไม่
2. ทำระยะ 4 (เสนอ `dest_path` อัตโนมัติ) ก่อนหรือพร้อมกับระยะ 1
3. RQ4 (คุณภาพกราฟ) จะนับ `MENTIONS` หรือไม่ (ข้อเสนอ: นับแยก เพราะเป็น deterministic เหมือน `REFERENCES`)
4. ค่า gate: precision ≥ 0.8 และ impact recall ดีขึ้นอย่างมีนัยสำคัญ

## 15. แหล่งอ้างอิง

- Mihalcea, R., & Csomai, A. (2007). Wikify!: Linking documents to encyclopedic knowledge. *CIKM '07*, 233–242. doi:10.1145/1321440.1321475 — [dblp](https://dblp.org/rec/conf/cikm/MihalceaC07)
- Milne, D., & Witten, I. H. (2008). Learning to link with Wikipedia. *CIKM '08*, 509–518. doi:10.1145/1458082.1458150 — [Webis IR anthology](https://ir.webis.de/anthology/2008.cikm_conference-2008.53/)
- Shen, W., Wang, J., & Han, J. (2015). Entity linking with a knowledge base: Issues, techniques, and solutions. *IEEE TKDE*, 27(2), 443–460. doi:10.1109/TKDE.2014.2327028 — [IEEE Xplore](https://ieeexplore.ieee.org/document/6823700)
- Wu, L., Petroni, F., Josifoski, M., Riedel, S., & Zettlemoyer, L. (2020). Scalable zero-shot entity linking with dense entity retrieval (BLINK). *EMNLP 2020*.
- Navarro, G. (2001). A guided tour to approximate string matching. *ACM Computing Surveys*, 33(1), 31–88.
- Aho, A. V., & Corasick, M. J. (1975). Efficient string matching: An aid to bibliographic search. *CACM*, 18(6), 333–340.
- Cormack, G. V., Clarke, C. L. A., & Büttcher, S. (2009). Reciprocal rank fusion outperforms Condorcet and individual rank learning methods. *SIGIR '09*.
- Obsidian Help: Backlinks (linked / unlinked mentions) — [obsidian.md/help/plugins/backlinks](https://obsidian.md/help/plugins/backlinks)

(สามรายการแรกและ Obsidian ตรวจบรรณานุกรมกับแหล่งต้นทางแล้วเมื่อ 2026-12-15 ส่วนรายการอื่นอ้างจากบรรณานุกรมมาตรฐานและยังไม่ได้เปิดดูต้นฉบับ)

## ภาคผนวก A: probe ที่ใช้นับตัวเลข (อ่านอย่างเดียว)

รันด้วย `python -I probe.py output/exp-impact-01/corpus`

```python
"""Read-only probe: how unique are file names / titles, and how often are titles mentioned without a link."""
import json, re, sys, collections, posixpath
d = sys.argv[1]
docs = [json.loads(l) for l in open(f"{d}/documents.jsonl", encoding="utf-8")]
units = [json.loads(l) for l in open(f"{d}/units.jsonl", encoding="utf-8")]
edges = [json.loads(l) for l in open(f"{d}/edges.jsonl", encoding="utf-8") if '"REFERENCES"' in l]
base = collections.Counter(posixpath.basename(x["doc_id"]) for x in docs)
titles = collections.Counter(x["title"].lower() for x in docs)
print("docs", len(docs))
print("basename dup groups", {k: v for k, v in base.items() if v > 1})
print("title dup groups", {k: v for k, v in titles.items() if v > 1})
linked = collections.defaultdict(set)
unit_doc = {u["unit_id"]: u["doc_id"] for u in units}
for e in edges:
    t = e["target"].split("#")[0]
    linked[unit_doc.get(e["source"], "")].add(t)
text = collections.defaultdict(str)
for u in units:
    if u["unit_type"] in ("paragraph", "list", "table"):
        text[u["doc_id"]] += "\n" + u.get("text", u.get("raw_text", ""))
title_of = {x["doc_id"]: x["title"] for x in docs}
pairs = mentioned_linked = 0
short = collections.Counter()
for src, body in text.items():
    low = body.lower()
    for tid, title in title_of.items():
        if tid == src or len(title) < 4:
            continue
        if re.search(r"\b" + re.escape(title.lower()) + r"\b", low):
            pairs += 1
            mentioned_linked += tid in linked[src]
            short[title] += 1
link_pairs = sum(len(v - {k}) for k, v in linked.items())
print("doc pairs linked", link_pairs)
print("doc pairs where target title appears in source text", pairs, "of which also linked", mentioned_linked)
print("most-mentioned titles", short.most_common(15))

# link probability per title alias: anchors that equal the title and point at that doc / all occurrences of the title
anchor = collections.Counter()
for e in edges:
    a = e["evidence"].get("anchor_text", "").strip().lower()
    anchor[(a, e["target"].split("#")[0])] += 1
occ = collections.Counter()
raw_all = "\n".join(u.get("raw_text", "") for u in units if u["unit_type"] in ("paragraph", "list", "table")).lower()
for tid, title in title_of.items():
    occ[tid] = len(re.findall(r"\b" + re.escape(title.lower()) + r"\b", raw_all))
lp = {tid: (anchor[(title_of[tid].lower(), tid)], occ[tid]) for tid in title_of if occ[tid]}
for name in ("Example", "Configuration", "Pods", "Ephemeral Containers", "Init Containers", "Pod Lifecycle", "Namespaces"):
    for tid, (a, o) in lp.items():
        if title_of[tid] == name:
            print(f"link_prob {name!r} -> {tid}: {a}/{o} = {a/o:.3f}")
```

ข้อจำกัดของ probe: ใช้ title อย่างเดียว ข้าม title ที่สั้นกว่า 4 ตัวอักษร นับในระดับคู่เอกสาร ไม่ได้ข้าม code span
และนับ anchor ที่ตรงกับ title เป๊ะเท่านั้น จึงเป็นตัวเลขหยาบสำหรับตัดสินแนวทาง ไม่ใช่ผลการประเมิน

## 16. ผลระยะ 1 (2026-12-15)

script: `experiments/mentions.py` (test: `tests/test_mentions.py`) ผลอยู่ใน `experiments/results/mentions/2026-12-15/`
(`summary.json`, `mentions.jsonl`, `sheet.csv`)

```
uv run python experiments/mentions.py run --run output/dev-concepts-01 \
    --masks ../kms-dataset/kubernetes/eval/rq1/link_masks.jsonl --tau 0.02 --out experiments/results/mentions/2026-12-15
uv run python experiments/mentions.py sheet --out experiments/results/mentions/2026-12-15 --n 50
```

ใช้ run `dev-concepts-01` (109 หน้า, 1,254 sections, ใช้ mask ไป 150 จาก 388 ตัว) เพราะเป็น run ที่ build ด้วย holdout
ส่วน `exp-impact-01` ไม่มี mask จึงใช้วัด recall ไม่ได้ alias มี 148 ตัว และเจอในข้อความที่ไม่ใช่ code ลิงก์ หรือ heading 10,375 ครั้ง
ที่ทิ้งไป: เอ่ยชื่อหน้าตัวเอง 2,516 ครั้ง, คู่ section → หน้าที่มีลิงก์แล้ว 293 ครั้ง, ชื่อกำกวม 6 ครั้ง

ตัวเลขนี้มาจากการรันหลัง review: (1) link prob ไม่นับลิงก์ sibling ของ mask (ลิงก์ URL เดียวกันใน section บรรพบุรุษ
ที่ G1 ลบออกจากข้อความด้วย ใช้ `masked_sibling_edge_ids` ของ G1) เพื่อกันไม่ให้ข้อมูล hold-out รั่ว และ (2) section ที่เอ่ยถึงหน้าเดียวกัน
ด้วยหลายชื่อจะใช้ชื่อที่ link prob สูงสุด ไม่ใช่ชื่อที่เจอก่อน ผลคือ recall ไม่เปลี่ยน และมี edge เพิ่มขึ้น 2–3 edge ต่อ τ

| τ | MENTIONS edges | recall บนทุก mask (n = 150) | recall บน mask ที่ anchor เป็นชื่อหน้า (n = 35) |
|---|---|---|---|
| 0 | 2,935 | 43 (0.287) | 30 (0.857) |
| 0.005 | 1,542 | 34 | 26 |
| 0.01 | 861 | 34 | 26 |
| **0.02** | **726** | **32 (0.213, 0.155–0.286)** | **24 (0.686, 0.52–0.81)** |
| 0.05 | 209 | 21 | 16 |
| 0.1 | 86 | 14 | 10 |
| 0.2 | 39 | 10 | 7 |

สิ่งที่เห็น:
- มีเพียง 35 จาก 150 mask (23%) ที่ anchor text เป็นชื่อหน้าปลายทาง ที่เหลือเป็น "these instructions", "here" ฯลฯ
  **การจับชื่อจึงหาลิงก์ที่หายไปได้ไม่เกินราวหนึ่งในสี่** ซึ่งตรงกับข้อสรุปในหัวข้อ 3.2 ว่าแทน `REFERENCES` ไม่ได้
- ที่ τ = 0.02 จำนวน edge ลดลงจาก 2,935 เหลือ 726 (−75%) แต่ recall บน mask ที่เป็นชื่อหน้าลดจาก 30 เหลือ 24
  link prob จึงตัดได้มากโดยเสีย recall น้อย ส่วนที่ τ ≥ 0.05 recall ลดเร็ว
- alias ที่ยังผ่านมามาก ("service", "label", "component", "deployment") เป็นทั้งชื่อหน้าและคำทั่วไป precision จริงจึงต้องรอ label
- recall บนทุก mask ที่ τ = 0 (43) มากกว่าบน mask ที่เป็นชื่อ (30) เพราะ section เดียวกันบางครั้งเอ่ยชื่อหน้าปลายทางไว้ที่อื่นด้วย

ขั้นถัดไป (ระยะ 2): ผู้วิจัย label `sheet.csv` (50 คู่ที่ τ = 0.02, seed 19, yes / no / unsure) แล้วรัน
`uv run python experiments/mentions.py score --out experiments/results/mentions/2026-12-15`
ถ้า precision ≥ 0.8 ก็ไปวัด impact recall บน `exp-impact-01` ต่อ ถ้าไม่ถึงให้ลอง τ = 0.05 ก่อนตัดสิน

ข้อจำกัดของระยะ 1: ไม่จับใน heading, ไม่รวม anchor ของ glossary shortcode ใน link prob (กรณี "Namespaces"),
คอลัมน์ `alias` ใน sheet เป็นรูป normalize แล้ว (เช่น "kubernete scheduler") ให้ดูชื่อจริงที่ `b_page`
