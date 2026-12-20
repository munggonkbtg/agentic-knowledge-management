# แผน: ตัววัดการหาผลกระทบ (impact finding) และ baseline

สถานะ (2026-12-11, รอบสาม): ขั้น 1–7 เสร็จ ผล dev ในหัวข้อ 8–9, ผล test ที่ตรึงค่าไว้ก่อนในหัวข้อ 10; DEPENDS รอ G3 / G4
decision 84 อยู่ใน `decisions.md` (รอนักวิจัยยืนยัน) ไฟล์ทั้งหมดของงานนี้ยังไม่ commit

## 1. ทำไมต้องมี

เป้าหมายหลักของงานวิจัยคือ "เมื่อมีเอกสารใหม่ ระบบหา section ที่ได้รับผลกระทบได้แม่นกว่าวิธีที่ไม่ใช้กราฟหรือไม่"
repo สร้างและอัปเดตกราฟได้ แต่ยังไม่มีโค้ดที่ตอบคำถามนี้ และยังไม่มี baseline ให้เทียบ งานนี้สร้างตัววัดกลางหนึ่งตัว
แล้วเสียบวิธีต่าง ๆ เข้าไป: BM25, embedding, ไล่กราฟ (REFERENCES / RELATED ก่อน, DEPENDS เมื่อมี LLM)

## 2. โจทย์และข้อมูล

- โจทย์: เอกสารที่ upload + คลังก่อน upload (T0) -> section ของ**เอกสารอื่น**ที่ต้องถูกแจ้งเตือน เรียงตามคะแนน
- ข้อมูล: `../kms-dataset/kubernetes/eval/incoming_documents/` (`index.jsonl`, และ `document.md` + `expected.json` ต่อเหตุการณ์)
  kms-dataset อ่านอย่างเดียว ห้ามเขียน
- เฉลย: `must_flag_units` ใน `expected.json` เป็น id ระดับ block (`<doc>#<section>#p1`) ต้องยกเป็น section
  (`audit_events.section_of`) section ของหน้าปลายทาง (`document_path_in_kb`) ไม่เป็น candidate
- ใช้คลังเต็ม 419 หน้า (4,158 section) ไม่จำกัดที่ `concepts/`: ใน 28 เหตุการณ์ dev ที่ปลายทางอยู่ใน `concepts/`
  เฉลยอยู่ใน `concepts/` เพียง 45%
- ใช้ split `dev` เท่านั้นในการเลือกวิธีและค่า **ห้ามรัน `test` จนกว่านักวิจัยจะสั่ง**

ข้อเท็จจริงจาก `audit_events.py` (dev, 130 เหตุการณ์):

| เรื่อง | ค่า |
|---|---|
| เหตุการณ์ที่มีเฉลย | 93 (ไม่มีเฉลย 37: additive 32, git 5) |
| เฉลยต่อเหตุการณ์ | มัธยฐาน 2 section ใน 2 เอกสาร, สูงสุด 26 section |
| เฉลยที่อยู่ในหน้าปลายทาง | 0 |
| section ในเฉลยที่มี `fact.old_value` ตรงตัว | 96% |
| ค้นด้วย `old_value` อย่างเดียว (ใช้คำตอบ ไม่ใช่วิธี) | recall เฉลี่ย 0.95, precision เฉลี่ย 0.41 |
| `old_value` อยู่ใน `document.md` | conflicting 1/29, superseding (เอกสารใหม่) 34/34, superseding (แก้หน้าเดิม) 22/26 |
| เฉลยที่คนตรวจ (`human-verified` / `gold`) | 17 จาก 93 เหตุการณ์ |

ข้อสังเกต: เฉลยคือ section ที่กล่าวถึงข้อเท็จจริงเดียวกัน ไม่ใช่ section ที่พึ่งพาโดยไม่กล่าวซ้ำ
จึงเป็นไปได้ว่า DEPENDS จะไม่ช่วยบนชุดนี้ ต้องวัด ไม่เดา (คำถามเปิดข้อ 1)

## 3. สิ่งที่มีแล้ว

| ไฟล์ | หน้าที่ |
|---|---|
| `experiments/impact/audit_events.py` | ตรวจข้อมูลเหตุการณ์; `Event`, `load_events`, `section_of` |
| `experiments/impact/bm25.py` | `tokenize`, `BM25(docs).scores(query)` ไม่มี dependency เพิ่ม |
| `experiments/impact/harness.py` | `KnowledgeBase`, `Case`, `build_cases`, `rank`, `score_ranking`, `evaluate`, `summarise_groups` |
| `experiments/run_impact.py` | คำสั่งรัน เขียน `rows.jsonl`, `summary.json` |
| `tests/test_impact_audit.py`, `tests/test_impact_harness.py` | 10 test |

Interface ของวิธี: `Method = Callable[[str, Sequence[str]], dict[str, float]]` รับ (ข้อความคำค้น, id ของ candidate)
คืนคะแนนต่อ section; harness เรียง (คะแนนมากก่อน, แล้ว section id), ตัด และให้คะแนน

คำค้นสองแบบต่อเหตุการณ์ (`Case.queries`): `full` = เอกสารทั้งฉบับ (ตัด front matter), `diff` = เฉพาะบรรทัดที่ไม่มีในหน้าเดิม
เมื่อเอกสารแทนหน้าที่มีอยู่ (32 จาก 130 เหตุการณ์) ไม่เช่นนั้นเท่ากับ `full`

ตัวชี้วัดต่อเหตุการณ์: recall@k, precision@k, doc_recall@k (k = 5, 10, 20, 50), reciprocal rank, `rank_all_found`
สรุปเป็นค่าเฉลี่ยต่อเหตุการณ์ พร้อมช่วง bootstrap 95% (seed 13) แยก `all`, `human_checked`, และตามชนิด

วิธีรัน:

```
uv run depgraph ingest --dataset ../kms-dataset/kubernetes --out output/impact-corpus
uv run python experiments/impact/audit_events.py --corpus output/impact-corpus \
    --incoming ../kms-dataset/kubernetes/eval/incoming_documents --split dev --scope content/en/docs/concepts/
uv run python experiments/run_impact.py --corpus output/impact-corpus --dataset ../kms-dataset/kubernetes \
    --split dev --out experiments/impact/results/<วันที่>
```

ผล BM25 (dev, 93 เหตุการณ์, k1 1.2, b 0.75 ไม่ได้ปรับ):

| วิธี / คำค้น | recall@10 (95%) | recall@50 | MRR | doc_recall@10 |
|---|---|---|---|---|
| bm25 / full | 0.509 (0.427–0.594) | 0.802 | 0.502 | 0.772 |
| bm25 / diff | 0.611 (0.532–0.689) | 0.871 | 0.591 | 0.812 |

แยกชนิด (recall@10, full -> diff): superseding แก้หน้าเดิม 0.500 -> 0.865; conflicting 0.569; superseding เอกสารใหม่ 0.495;
git 4 เหตุการณ์ (น้อยเกินจะสรุป)

ยืนยันแล้ว (ขั้น 4, 2026-12-11): ingest ด้วย tiktoken จริงบนเครื่อง Windows ได้ตัวเลขเท่าตารางนี้ทุกค่า

## 4. งานที่เหลือ

ทำตามลำดับ ทุกขั้นต้องผ่าน `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`
และ `uv run pytest` (`impact` อยู่ใน `[tool.mypy] packages` แล้ว)

### ขั้น 4: ยืนยันผลเดิมและตั้ง run ฐาน (ไม่ใช้ LLM)

- [x] รันสามคำสั่งในหัวข้อ 3 บนเครื่องจริง ตัวเลข BM25 ต้องเท่าตารางข้างบน ถ้าไม่เท่าให้หยุดและหาสาเหตุ
- [x] เพิ่ม `impact` ใน `pyproject.toml`: `[tool.mypy] packages` และ `known-first-party` ของ ruff (เหมือน `upload_modes`)
- [x] เพิ่ม `config/exp_impact.yaml` (คัดลอก `run.yaml`; `run_id: exp-impact-01`, `scope.include: ["**"]`, `holdout: null`)
      แล้วรัน `g0 --no-env`, `g1`, `g2` จดเวลาของ G2: `neighbour_ranks` เป็น loop ของ Python บนทุกคู่
      (4,158 section = 17 ล้านคู่) ถ้าช้าเกินใช้งานให้รายงานก่อนแก้ stage
- [x] ให้ `run_impact.py` รับ `--config` แทน `--corpus` ได้ (ใช้ `cfg.layout.corpus`)

### ขั้น 5: embedding top-k (ตัวแทนแนว ERASE)

- [x] `experiments/impact/embedding.py`: vector ของ section มาจาก `embeddings.npy` + `embeddings_ids.json` ของ run ฐาน
      (`depgraph.shared.embedding.load_section_embeddings`); คำค้นแบ่งเป็นส่วนตามหัวข้อ markdown (ส่วนที่ยาวเกิน
      `embedding.max_tokens` แบ่งต่อ) embed ด้วย `embed_texts` (ใช้ cache เดิม) คะแนนของ section = cosine สูงสุดกับส่วนใดส่วนหนึ่ง
- [x] เสียบเป็น method `e5` ใน `run_impact.py` รันทั้ง `full` และ `diff`
- [x] เพิ่ม method `rrf(bm25, e5)` (reciprocal rank fusion, k = 60) เป็น baseline ไม่ใช้กราฟที่แข็งที่สุด
- [x] test ด้วย vector ปลอม (ไม่โหลดโมเดล) ตามแบบ `tests/test_local_update.py`

### ขั้น 6: ไล่กราฟ

- [x] `experiments/impact/graph.py`: จุดตั้งต้น = n อันดับแรกของวิธีฐาน (bm25 / e5 / rrf); ขยาย 1 และ 2 hop ผ่านชนิด edge ที่เลือก;
      คะแนนของ section ที่ไปถึง = คะแนนจุดตั้งต้น × decay ต่อ hop (ค่าเริ่มต้น 0.5) รวมกับคะแนนฐานของมันเอง (เอาค่ามากสุด)
      n, จำนวน hop, decay และชนิด edge เป็นพารามิเตอร์ ปรับบน dev เท่านั้น
- [x] อ่าน edge จากไฟล์ของ run ฐานผ่าน `cfg.layout` (`edges_structural`, `edges_related` กรองด้วย `related.load_criterion`,
      `edges_depends_within`, `edges_depends_cross` ถ้ามี) ไม่อ่านจาก Neo4j
- [x] รายงานแยก: `+REFERENCES`, `+RELATED`, `+REFERENCES+RELATED`, และ `+DEPENDS` เมื่อมีไฟล์ (ยังไม่มีจนกว่าจะมี LLM:
      ต้องข้ามได้โดยไม่ error)
- [x] ทิศของ DEPENDS: A -DEPENDS-> B แปลว่า A พึ่ง B เมื่อ B ได้รับผลกระทบ ต้องไล่**ย้อน**ไปหา A; RELATED ไม่มีทิศ;
      REFERENCES ไล่ย้อนเช่นกัน (หน้าที่ลิงก์มาหา) มี test ตรวจทิศ
- [x] ข้อจำกัดที่ต้องเขียนในรายงาน: กราฟเป็นของคลังก่อน upload เอกสารใหม่ไม่อยู่ในกราฟ จึงเชื่อมผ่านจุดตั้งต้น
      ทางเลือก (upload จริงแล้วไล่จาก section ของเอกสารใหม่) เป็นงานถัดไป

### ขั้น 7: รายงาน

- [x] `run_impact.py report`: เขียน `report.md` (ตารางรวม, ตารางแยกชนิด, ช่วงเชื่อมั่น, 10 เหตุการณ์ที่แต่ละวิธีพลาดมากที่สุด
      พร้อม `fact` และ section ที่พลาด) ลง `experiments/impact/results/<วันที่>/`
- [x] เพิ่ม `experiments/impact/README.md` และ decision 84 ใน `docs/decisions.md` (สิ่งที่วัด, คลังเต็ม, dev เท่านั้น, ตัวชี้วัด)
- [ ] เหตุการณ์ที่ไม่มีเฉลย (additive 32): ยังไม่ให้คะแนน เมื่อมีเกณฑ์ตัดคะแนนค่อยวัดอัตราแจ้งเตือนเกิน

## 5. กติกาของ repo ที่ต้องรักษา

- โค้ดการทดลองอยู่ใน `experiments/` ไม่อยู่ใน `src/`; ไม่แก้ stage (G0–G5) ในงานนี้ ถ้าจำเป็นให้ถามก่อน
- test ไม่เรียก LLM, ไม่โหลดโมเดล, ไม่ต่อ Neo4j (ใช้ของปลอม)
- ค่าที่ปรับได้อยู่ใน config หรืออาร์กิวเมนต์ ไม่ฝังในโค้ด; ผลลัพธ์เรียงลำดับแน่นอนและใช้ seed
- ไม่เขียนใน `kms-dataset`; ไม่รัน G5 กับ Aura; ไม่ commit หรือ push จนกว่าผู้ใช้จะสั่ง
  (2026-12-11 นักวิจัยสั่งให้โหลด `exp-impact-01` ลง Aura ด้วย G5: Neo4j 5.27-aura ผ่าน HTTP Query API, Document 419,
  Section 4,158, CONTAINS 4,158, REFERENCES 2,272, RELATED `top_k:5` 15,996; จำนวนตรงกับไฟล์และผ่านการตรวจทุกข้อ,
  ใช้เวลา 21 วินาที การวัดยังอ่าน edge จากไฟล์ ไม่อ่านจาก Neo4j)
  (2026-12-11 ภายหลัง: นักวิจัยสั่งลบ `exp-impact-01` ออกจาก Aura แล้ว ลบ node 4,577 และ relationship 22,426; ไฟล์ใน
  `output/exp-impact-01/` ยังอยู่ โหลดใหม่ได้ด้วย `depgraph --config config/exp_impact.yaml g5`)
- ทุกการตัดสินใจที่เปลี่ยนผล บันทึกใน `docs/decisions.md`

## 6. คำถามเปิดสำหรับนักวิจัย

1. เฉลยปัจจุบันวัด "section ที่กล่าวถึงข้อเท็จจริงเดียวกัน" จะเพิ่มเฉลยชั้นที่สอง (section ที่พึ่งพาโดยไม่กล่าวซ้ำ) หรือไม่
   ตัดสินหลังเห็นผลขั้น 5–6
2. ตัวชี้วัดหลักที่จะรายงาน: recall@10 ระดับ section หรือระดับเอกสาร
3. เมื่อมี LLM: เพิ่มวิธี "สกัดข้อเท็จจริงที่เปลี่ยนจากเอกสาร แล้วค้น" เป็น baseline ที่ไม่ใช้กราฟอีกตัวหรือไม่
   (การค้นด้วย `old_value` ได้ recall 0.95 จึงน่าจะเป็นคู่แข่งที่แข็งที่สุดของกราฟ)

## 7. ของค้าง

- ~~ลบไฟล์ `.coverage`~~ ลบแล้ว
- ชั้น passage ของ G1 ไม่ผ่านการตรวจ coverage บนคลังเต็ม: 4 section ของ `tasks/` ที่มี Hugo shortcode
  (`{{< comment >}}` ใน `declarative-config.md` 2 แห่ง และ `imperative-command.md`, `{{<param "version">}}` ในเป้าลิงก์ของ
  `security-context.md`) run นี้ปิด passage ไว้ (`config/exp_impact.yaml`) การแก้เป็นงานของ stage ต้องถามก่อน
- `uv sync --extra embed` อย่างเดียวจะลบ extra `viz` (uvicorn) ทำให้ mypy ฟ้อง ใช้ `uv sync --extra embed --extra viz`
- DEPENDS: เมื่อมี G3 / G4 ของ `exp-impact-01` ให้รัน `run_impact.py --config config/exp_impact.yaml --methods graph` ซ้ำ
  (ชุด edge DEPENDS ถูกข้ามอัตโนมัติจนกว่าไฟล์จะมี)

## 8. ผล (dev, 2026-12-11)

เครื่อง: Windows ไม่มี GPU (e5 บน CPU) G0 24 วินาที, G1 56 วินาที, G2 83 นาที (encode 4,223 วินาที;
`neighbour_ranks` และส่วนอื่นประมาณ 2 นาที จึงไม่ต้องแก้ stage) encode คำค้น 722 ชิ้นใหม่ 12 นาที (ครั้งต่อไปมาจาก cache)
RELATED `top_k:5` = 15,996 edge, REFERENCES = 2,272 edge

ผลเต็ม: `experiments/impact/results/2026-12-11/report.md` (ทุกวิธี, ค่าเริ่มต้น n10 / d0.5) และ
`experiments/impact/results/2026-12-11-graph-grid/report.md` (grid: ฐาน bm25 / rrf, n 3,5,10,20, hop 1,2, decay 0.7–1.0)

| วิธี / คำค้น | recall@10 (95%) | recall@50 | MRR | doc_recall@10 |
|---|---|---|---|---|
| bm25 / diff | 0.611 (0.532–0.689) | 0.871 | 0.591 | 0.812 |
| e5 / diff | 0.527 (0.440–0.615) | 0.723 | 0.457 | 0.694 |
| **rrf / diff** | **0.641 (0.559–0.719)** | **0.917** | **0.605** | 0.808 |
| rrf / full | 0.604 (0.528–0.682) | 0.848 | 0.527 | 0.823 |
| ดีที่สุดของกราฟ / diff (rrf+REFERENCES/n5/h2/d0.7) | 0.641 | 0.912 | 0.605 | |
| ดีที่สุดของกราฟ / full (rrf+REFERENCES/n3/h2/d0.8) | 0.614 | 0.852 | 0.528 | |

ข้อสังเกต:
- baseline ไม่ใช้กราฟที่แข็งที่สุดคือ RRF(BM25, e5) บน `diff` e5 อย่างเดียวแพ้ BM25 ยกเว้น superseding เอกสารใหม่
  (0.605 เทียบ 0.495)
- ไล่กราฟของคลังก่อน upload **ไม่ช่วย** บน dev: ที่ decay 0.5 ไม่เปลี่ยน top 10 เลย (คะแนนส่งต่อต่ำกว่า top 10 เดิมเสมอ);
  decay สูงขึ้นทำให้แย่ลง โดยเฉพาะ RELATED (ที่ d1.0, n10, h2 recall@10 ตกเหลือ 0.14–0.16) REFERENCES ทำให้ full ดีขึ้น
  0.010 ซึ่งอยู่ในช่วงสุ่ม ค่า grid เลือกบน dev จึงมองโลกในแง่ดีอยู่แล้ว
- สอดคล้องกับข้อสังเกตในหัวข้อ 2: เฉลยคือ section ที่กล่าวข้อเท็จจริงเดียวกัน ซึ่งค้นด้วยข้อความเจอได้โดยตรง เพื่อนบ้านในกราฟ
  (ลิงก์ หรือ cosine ใกล้) ส่วนใหญ่ไม่ได้กล่าวข้อเท็จจริงนั้น
- เหตุการณ์ที่พลาดมากที่สุดเป็นแบบที่ข้อเท็จจริงสั้นมาก (flag, เลขเวอร์ชัน) ใน section ที่หัวข้อไม่เกี่ยว ดู report.md

ทางเลือกถัดไปที่เสนอ: (ก) seed จากหน้าปลายทาง (นักวิจัยเลือก 2026-12-11, ผลในหัวข้อ 9), (ข) upload จริงแล้วไล่จาก section
ของเอกสารใหม่, (ค) รอ DEPENDS, (ง) เฉลยชั้นที่สอง (คำถามเปิดข้อ 1)

## 9. Seed จากหน้าปลายทาง (method `dest`, dev, 2026-12-11)

วิธี: เหมือนการไล่กราฟเดิม แต่เพิ่ม section ของหน้าปลายทางเป็น seed ที่คะแนน `w` (`graph.dest_graph_method`)
section ของหน้าปลายทาง = section ทั้งหมดลบ candidate (harness ตัดหน้าปลายทางออกจาก candidate อยู่แล้ว) จึงไม่ต้องเปลี่ยน
interface `Method` หน้าใหม่ (ไม่อยู่ในคลัง) ไม่มี seed นี้ เพิ่มตัวเลือกรวมคะแนน `sum` (คะแนนฐาน + คะแนนทางเดินที่ดีที่สุด)
ข้างกฎ `max` ของแผน

ก่อนรัน: ใน 29 เหตุการณ์ที่หน้าปลายทางอยู่ในคลัง (มีเฉลย 65 section) จากหน้าปลายทาง 1 hop ไปถึงเฉลย: REFERENCES 5 section
(เฉลี่ย 9 section ต่อเหตุการณ์ที่ไปถึง), RELATED 27 (56), สองชนิดรวม 27 (61); 2 hop: RELATED 42 (300), รวม 45 (335)

Grid (คำค้น diff, ฐาน bm25 / rrf, edge REFERENCES / RELATED / ทั้งสอง, n 0,5, hop 1,2, decay 0.5,0.7,0.9, w 0.5,1.0,
max / sum = 288 แบบ, 7 นาที): `experiments/impact/results/2026-12-11-dest-grid/report.md`

| วิธี (diff) | recall@10 ทุกเหตุการณ์ (95%) | recall@10 แก้หน้าเดิม (29) | ต่างจากฐาน, จับคู่ (ทุกเหตุการณ์) |
|---|---|---|---|
| rrf | 0.641 (0.559–0.719) | 0.638 | |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum | 0.663 (0.590–0.737) | 0.708 | +0.022 (−0.016..+0.070), ดีขึ้น 5 แย่ลง 2 |
| rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum | **0.667** (0.589–0.745) | 0.639 | +0.026 (+0.005..+0.051), ดีขึ้น 9 แย่ลง 2 |
| bm25 | 0.611 (0.532–0.689) | 0.810 | |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum | 0.650 (0.574–0.728) | **0.830** | +0.039 (−0.016..+0.096), ดีขึ้น 16 แย่ลง 8 |

ข้อสังเกต:
- ด้วยกฎ `max` ไม่มีแบบใดเปลี่ยน top 10 ของ rrf (เหมือนหัวข้อ 8) ผลดีขึ้นทั้งหมดมาจาก `sum`
- seed จากหน้าปลายทางอย่างเดียว (n0) ช่วยเหตุการณ์แก้หน้าเดิม 0.638 → 0.708 แต่มีแค่ 7 เหตุการณ์ที่ผลเปลี่ยน ช่วงจับคู่คร่อม 0
- แบบที่ช่วยทุกเหตุการณ์ชัดที่สุด (ช่วงจับคู่ไม่คร่อม 0) คือ seed จากผลของ rrf 5 อันดับ + RELATED + `sum` ซึ่งได้ผลจาก
  **หน้าใหม่** ไม่ใช่จากหน้าปลายทาง (แก้หน้าเดิม +0.001)
- ทุกค่าเลือกจาก 288 แบบบน dev ตัวเดียวกับที่วัด จึงมองโลกในแง่ดี ต้องยืนยันบน test (เมื่อนักวิจัยอนุญาต) ด้วยค่าที่ตรึงไว้ก่อน
- ข้อสรุปชั่วคราว: กราฟของคลังก่อน upload ช่วยได้เล็กน้อยเมื่อรวมแบบ `sum` และไล่ RELATED; REFERENCES แทบไม่มีผล

## 10. ค่าที่ตรึงก่อนรัน test (2026-12-11, นักวิจัยสั่งให้รัน test)

ตรึงก่อนรัน test split ซึ่งมี 315 เหตุการณ์ และจะไม่ปรับค่าใดหลังเห็นผล วิธีหลักคือ rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum
บนคำค้น diff เพราะได้ recall@10 สูงสุดบน dev และเป็นแบบเดียวที่ช่วงจับคู่ไม่คร่อม 0 ส่วนวิธีอื่นใช้เป็นตัวเทียบ

| ชื่อ | บทบาท |
|---|---|
| `bm25`, `e5`, `rrf` (full และ diff) | baseline ไม่ใช้กราฟ, ค่าเดิม (BM25 k1 1.2 b 0.75, RRF k 60) |
| `rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum` (diff) | **วิธีหลัก** |
| `rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum` (diff) | seed จากหน้าปลายทางอย่างเดียว |
| `bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum` (diff) | ดีที่สุดบนเหตุการณ์แก้หน้าเดิมบน dev |

การเทียบหลัก: วิธีหลักเทียบกับ `rrf` / diff ด้วยความต่างของ recall@10 แบบจับคู่ต่อเหตุการณ์ (bootstrap 2,000 รอบ, seed 13)
ใช้คลัง `exp-impact-01` เดิม (T0) ไม่สร้างกราฟใหม่

### ผล test (2026-12-11, รันครั้งเดียวด้วยค่าที่ตรึงข้างบน)

315 เหตุการณ์ มีเฉลย 230 (เป็น synthetic ทั้งหมด ไม่มี git) มีคำค้น diff ต่างจาก full 69 เหตุการณ์ ใช้เวลา 23 นาที
ส่วนใหญ่เป็นการ encode คำค้นด้วย CPU ผลเต็มอยู่ที่ `experiments/impact/results/2026-12-11-test/report.md`
(`--only` ทำให้ test รันเฉพาะชื่อที่ตรึงไว้ วิธี dest ถูกรันบน full ด้วยแต่ไม่ใช่การเทียบหลัก)

| วิธี (diff) | recall@10 (95%) | recall@50 | MRR | doc_recall@10 | แก้หน้าเดิม (69) |
|---|---|---|---|---|---|
| bm25 | 0.685 (0.640–0.729) | 0.869 | 0.603 | 0.881 | **0.913** |
| e5 | 0.626 (0.579–0.676) | 0.836 | 0.541 | 0.845 | 0.678 |
| rrf | 0.739 (0.698–0.778) | **0.925** | 0.673 | 0.903 | 0.826 |
| **วิธีหลัก** rrf+dest:RELATED/n5/h2/d0.9/w1.0/sum | **0.744** (0.702–0.784) | 0.906 | 0.673 | **0.917** | 0.855 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum | 0.727 (0.688–0.767) | 0.887 | **0.680** | 0.895 | 0.788 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum | 0.670 (0.625–0.717) | 0.898 | 0.574 | 0.886 | 0.854 |

การเทียบหลัก (recall@10 วิธีหลัก − rrf, จับคู่): **+0.005 (−0.013..+0.024)** ดีขึ้น 14 แย่ลง 13 → **ไม่ต่างอย่างมีนัย**
แยกย่อย: แก้หน้าเดิม +0.029 (−0.002..+0.070), หน้าใหม่ −0.005, เฉลยที่คนตรวจ (30) −0.022, MRR ±0.000
recall@50 ลดลง 0.925 → 0.906

ตัวเทียบอื่น: seed จากหน้าปลายทางอย่างเดียวเทียบ rrf −0.011 (แก้หน้าเดิม −0.038, ดีขึ้น 6 แย่ลง 11) ซึ่งกลับทิศจาก dev
(+0.070); bm25+dest เทียบ bm25 −0.015 (แก้หน้าเดิม −0.059, ดีขึ้น 1 แย่ลง 9)

ข้อสรุป:
- ผลที่ดีขึ้นบน dev (+0.026) **ไม่เกิดซ้ำบน test** ผลบน dev มาจากการเลือกค่าจาก 288 แบบ (overfit กับ 93 เหตุการณ์)
- บนชุดนี้ กราฟของคลังก่อน upload (REFERENCES, RELATED) ไม่ได้ทำให้การหา section ที่ได้รับผลกระทบดีกว่า RRF(BM25, e5) บน diff
  ซึ่งเป็น baseline ไม่ใช้กราฟที่แข็งที่สุด (recall@10 0.739, recall@50 0.925)
- บนเหตุการณ์แก้หน้าเดิม BM25 / diff (0.913) ดีกว่าทุกวิธีที่มีกราฟหรือ e5: เมื่อมีหน้าเดิมให้เทียบ บรรทัดที่เปลี่ยนคือคำค้นที่ดีที่สุด
- จากนี้ห้ามใช้ test ปรับค่า ถ้าจะลองวิธีใหม่ (DEPENDS, upload จริงแล้วไล่จากเอกสารใหม่, เฉลยชั้นที่สอง) ต้องเลือกค่าบน dev
  แล้วตรึงก่อนรัน test ใหม่

## 11. ลำดับความสำคัญของ edge แบบ LEDGER (method `ledger`, dev, 2026-12-20, decision 134)

ทำตาม LEDGER (Wang et al., Findings ACL 2026) Alg. 2 ขั้น 3: target ได้ 100, เพื่อนบ้าน 1 hop ได้น้ำหนักตามชนิด edge
(REFERENCES 50, DEPENDS 30, RELATED 10) บวกคะแนนฐานที่ normalise แล้ว (≤ 1) ไว้ตัดสินเสมอ ไม่ใช้ CONTAINS
`--ledger-weights` เลือกชุดน้ำหนักตาม Table 10 ของ paper (`default`, `scaled`, `boost_ref`, `boost_dep`, `uniform`)
คลัง `exp-impact-01` (embed = Qwen3-Embedding-8B, DEPENDS ยังเป็น 0) ผล: `experiments/impact/results/2026-12-20-ledger`
และ `2026-12-20-ledger-weights`

| วิธี (diff) | recall@10 | recall@50 | MRR | จับคู่กับ rrf: recall@10 / MRR |
|---|---|---|---|---|
| rrf | **0.698** | **0.915** | **0.635** | |
| rrf+ledger/n3 (ทั้ง 4 ชุดที่รักษาลำดับ) | 0.657 | 0.871 | 0.588 | −0.042 (−0.106..+0.019) / −0.047 (−0.083..−0.013) |
| rrf+ledger:uniform/n3 | 0.660 | 0.871 | 0.591 | −0.039 / −0.044 |
| rrf+ledger/n10 (ทั้ง 4 ชุด) | 0.698 | 0.848 | 0.523 | ±0.000 / −0.112 (−0.176..−0.051) |
| rrf+ledger:uniform/n10 | 0.697 | 0.858 | 0.551 | −0.002 / −0.084 |

ข้อสรุป:
- ledger ไม่ดีกว่า rrf ในค่าใดเลย และ MRR แย่ลงอย่างมีนัย
- ชุดน้ำหนักที่รักษาลำดับให้ ranking เดียวกันทุกชุด ส่วน uniform ไม่ได้แย่ลงอย่างที่ paper พบ แต่กลับใกล้ rrf กว่าเล็กน้อย
  ข้ออ้างของ LEDGER ว่า "ลำดับของ edge สำคัญ" จึงไม่เห็นผลบนข้อมูลชุดนี้ เมื่อยังไม่มี DEPENDS
- สาเหตุ: target (100) ครองอันดับต้น n อันดับ (n 10 → recall@10 เท่ากับ rrf พอดี) ถัดมาเพื่อนบ้าน 1 hop ทุกตัวแซง section
  ที่คะแนนฐานดีกว่า จึงเสีย recall@50 และ MRR; LEDGER ใช้ลำดับนี้เพื่อ pack context ใน token budget ไม่ใช่เพื่อจัดอันดับ
- ต้องรันใหม่เมื่อ `exp-impact-01` มี G3 / G4 (`boost_dep` จะต่างจาก `default` ได้เมื่อมี DEPENDS เท่านั้น) ไม่ได้รัน test
