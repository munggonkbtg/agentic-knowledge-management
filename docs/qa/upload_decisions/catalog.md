# Test Scenario Catalog, Decision Matrix และ Risk Matrix

> ช่อง "Current" มาจากการอ่านโค้ดที่ commit `03246c6` ก่อนรันทดสอบ ผลที่รันจริงอยู่ใน [results.md](results.md) คำว่า "คาดว่า" หรือ "ต้องรัน" คือจุดที่อ่านโค้ดแล้วยังสรุปไม่ได้

## 1. Catalog

Risk = Impact × Likelihood × ความยากในการตรวจพบ (อย่างละ 1–5, สูงสุด 125) เป็นการประเมินของ QA ไม่ใช่ค่าที่วัดได้ รายละเอียดเต็มของแต่ละเคสอยู่ใน [test_cases.md](test_cases.md)

### ID: ตัวตนเอกสารและชื่อไฟล์ (16 เคส)

| ID | Scenario | Current | Recommended | P | Risk | รอบ | Data | Auto | คำถาม |
|---|---|---|---|---|---|---|---|---|---|
| [ID-01](test_cases.md#id-01) | ชื่อสะกดผิด: `distruptions.md` เนื้อหาแก้จาก `disruptions.md` | CREATE พร้อม warning "looks like an update of"; commit ได้ | REVIEW ก่อน CREATE | P0 | 48 | 1 | Derivable | Automated | Q2 |
| [ID-02](test_cases.md#id-02) | ต่างแค่ตัวพิมพ์: `Disruptions.md` | REJECT 409 พร้อมบอก path เดิม | เหมือน Expected | P1 | 12 | 4 | Derivable | Automated | - |
| [ID-03](test_cases.md#id-03) | เว้นวรรค, `_` แทน `-`, อักขระพิเศษ, Unicode NFC/NFD | ช่องว่างหัวท้ายถูกปฏิเสธ (decision 106); แบบอื่นเป็น CREATE ที่อาจมีคำแนะนำ ต้องรัน | REVIEW สำหรับชื่อที่รับได้ | P1 | 27 | 4 | Derivable | Automated | Q2 |
| [ID-04](test_cases.md#id-04) | เปลี่ยนชื่อ เนื้อหาเหมือนเดิมทุก byte | CREATE พร้อม warning "same bytes as"; ไม่เสนอให้ลบหน้าเดิม | REVIEW ที่ให้เลือก rename (เพิ่ม+ลบ) หรือ copy | P0 | 48 | 1 | Derivable | Automated | Q2 |
| [ID-05](test_cases.md#id-05) | ชื่อเดิมแต่คนละเรื่อง: เนื้อหา `secret.md` ไปที่ `volumes.md` | UPDATE พร้อม warning "keeps none of the current version's sections" | REVIEW ที่ต้องยืนยันพร้อมเหตุผล | P0 | 30 | 1 | Derivable | Automated | Q2 |
| [ID-06](test_cases.md#id-06) | ตั้ง `new_knowledge` แต่ path มีอยู่แล้ว (H4) และกรณีกลับกัน | ทำตาม path เสมอ; type ผิดเป็นแค่ warning จึงแทนหน้าเดิมได้ (H4) | REVIEW ให้แก้ type หรือ path ก่อน commit | P0 | 60 | 1 | Available | Automated | Q2 |
| [ID-07](test_cases.md#id-07) | ชื่อต่าง title เดียวกัน: EIP-7623 (Final) กับ EIP-7703 (Stagnant) | คาดว่าเตือน likely เพราะ title ไม่ซ้ำกับหน้าอื่น; CREATE ได้ | REVIEW ที่แสดงเลขเอกสารต่างกัน แล้ว CREATE | P1 | 24 | 4 | Available | Automated | Q2 |
| [ID-08](test_cases.md#id-08) | เติม `-v2`, `-20270103`, `final`, `copy`, `(1)` | CREATE พร้อมคำแนะนำ; `(1)` ที่ไม่มีตัวคั่นอาจไม่ถูกตัด ต้องรัน | REVIEW | P1 | 48 | 4 | Derivable | Automated | Q2 |
| [ID-09](test_cases.md#id-09) | suffix ที่ regex ไม่รู้จัก: `revised`, `Copy of X`, ` - Copy`, `rev2`, `ฉบับแก้ไข` โดย title หายหรือเปลี่ยน | `SUFFIX_RE` ไม่มีคำเหล่านี้; อาจยังจับได้จาก title หรือ heading | เพิ่มคำที่ใช้จริง; ถ้าสัญญาณไม่พอให้บอกว่าไม่พบ | P1 | 64 | 4 | Derivable | Automated | Q2 |
| [ID-10](test_cases.md#id-10) | ชื่อคล้ายแต่คนละเอกสาร: `policy-2025` กับ `policy-2026`, `assign-pod-node` กับ `assign-pods-nodes` | likely จากชื่ออย่างเดียวเมื่อ ≥0.9 | คำแนะนำบอกเหตุผล; ชื่อที่ต่างเฉพาะตัวเลขให้เป็น possible | P0 | 60 | 1 | Derivable | Automated | Q2 |
| [ID-11](test_cases.md#id-11) | ชื่อซ้ำคนละโฟลเดอร์: `overview.md` ×4, `certificates.md` ×2 | ชื่อซ้ำเป็น possible; title หรือ heading อาจยกเป็น likely; แสดงไม่เกิน 3 | ถ้ามีเกิน 3 ให้บอกจำนวนที่เหลือ | P1 | 36 | 4 | Available | Automated | - |
| [ID-12](test_cases.md#id-12) | วางไฟล์ผิดโฟลเดอร์ (path ใหม่ ชื่อเดิม) | CREATE พร้อม warning likely | REVIEW | P1 | 36 | 4 | Derivable | Automated | Q2 |
| [ID-13](test_cases.md#id-13) | `_index.md`/`README.md` ที่ชื่อไม่บอกอะไร title หาย | ชื่อถูกข้าม; heading น้อยกว่า 3 จะไม่มีสัญญาณ | แจ้ง "ชื่อไฟล์ไม่พอระบุเอกสาร โปรดเลือก path" | P2 | 36 | 4 | Derivable | Automated | Q2 |
| [ID-14](test_cases.md#id-14) | match เกิน 3 เอกสาร (ตัดที่ `MAX_MATCHES`) | ตัดที่ 3 โดยไม่บอกจำนวนที่ตัด | แสดง "อีก N รายการ" | P2 | 24 | 4 | Derivable | Automated | - |
| [ID-15](test_cases.md#id-15) | ตั้งปลายทางแล้วส่งไฟล์อื่นทับด้วย `file_id` เดิม (ทาง API) | คง `upload_as`, `dest_path`, `note` เดิม แต่คำนวณ matches ใหม่ (`add_file`) | คงค่า แต่ให้ยืนยันปลายทางใหม่เมื่อชื่อไฟล์เปลี่ยน | P0 | 40 | 1 | Derivable | Automated | Q2 |
| [ID-16](test_cases.md#id-16) | ชื่อ, title และเนื้อหาชี้ไปคนละเอกสาร (A/B/C) | ทั้งสามอาจเป็น likely; เรียงตามจำนวนเหตุผล | REVIEW ที่บอกชัดว่าสัญญาณขัดกัน | P0 | 40 | 1 | Derivable | Automated | Q2 |

### FM: รูปแบบไฟล์และ input (7 เคส)

| ID | Scenario | Current | Recommended | P | Risk | รอบ | Data | Auto | คำถาม |
|---|---|---|---|---|---|---|---|---|---|
| [FM-01](test_cases.md#fm-01) | PDF → DOCX เนื้อหาเดิม | REJECT 415 | ระยะสั้นบอกให้แปลงเป็น .md; ระยะยาว TBD | P2 | 6 | 4 | Missing | Automated | Q7 |
| [FM-02](test_cases.md#fm-02) | เปลี่ยนนามสกุล PDF เป็น `.md` | ไบนารีถูกปฏิเสธจาก NUL หรือ UTF-8; รุ่น ASCII ล้วนอาจผ่าน ต้องรัน | ตรวจหัวไฟล์ `%PDF-` ด้วย | P1 | 18 | 4 | Derivable | Automated | - |
| [FM-03](test_cases.md#fm-03) | `.markdown`/`.mdx` (link resolver รู้จักแต่ upload ไม่รับ) | สองแบบแรก 415; `.MD` รับได้ | ข้อความแนะให้เปลี่ยนนามสกุล | P3 | 2 | 4 | Derivable | Automated | - |
| [FM-04](test_cases.md#fm-04) | ไฟล์ไทย TIS-620 หรือ UTF-16 | สองแบบแรก 415; BOM รับได้ | ข้อความแนะให้บันทึกเป็น UTF-8 | P2 | 18 | 4 | Derivable | Automated | - |
| [FM-05](test_cases.md#fm-05) | มีแค่ front matter, มีแค่หัวข้อ, ว่าง | (ค) 422; (ก) อาจเตือน แต่ถ้า title ตรงจะไม่เตือน; (ข) คาดว่าไม่เตือนเพราะ section ยังอยู่ | REVIEW เมื่อข้อความหายเกินเกณฑ์ ไม่นับแค่จำนวน section | P1 | 50 | 4 | Derivable | Automated | Q3 |
| [FM-06](test_cases.md#fm-06) | ขอบเขต 5 MB, 50 ไฟล์, 50 MB: ขอบ −1/0/+1 | ปฏิเสธเฉพาะเมื่อเกิน (413) | เหมือน Expected | P2 | 4 | 4 | Derivable | Automated | - |
| [FM-07](test_cases.md#fm-07) | front matter พัง ทำให้ title เปลี่ยนหรือหาย | ข้อผิดพลาด YAML ถูกทิ้ง (`_err` ใน `parse_document`) title จึงหายโดยไม่มีคำเตือน; รุ่นที่ไม่มี `---` ปิดต้องรัน | REVIEW พร้อมบอกบรรทัดที่ผิด | P1 | 36 | 4 | Derivable | Automated | Q9 |

### CC: การเปลี่ยนเนื้อหาและความหมาย (14 เคส)

| ID | Scenario | Current | Recommended | P | Risk | รอบ | Data | Auto | คำถาม |
|---|---|---|---|---|---|---|---|---|---|
| [CC-01](test_cases.md#cc-01) | path และ bytes เดิม | SKIP; commit ถูกปฏิเสธถ้าไม่มีอะไรเปลี่ยน | เหมือน Expected | P0 | 15 | 1 | Available | Automated | - |
| [CC-02](test_cases.md#cc-02) | เปลี่ยนคำในหัวข้อ ความหมายเดิม (`names.md#dns-subdomain-names`, ลิงก์เข้า 30) | UPDATE เป็น removed 1 + added 1; ลิงก์ anchor ไม่ถูกรายงาน (H5) | REVIEW พร้อมรายการลิงก์ และบอกว่าเนื้อหาเหมือนเดิม | P0 | 100 | 1 | Derivable | Automated | - |
| [CC-03](test_cases.md#cc-03) | paraphrase เนื้อหา ความหมายเดิม | UPDATE, section changed; ไม่มีผลเชิงความหมาย | UPDATE, relation = equivalent, gate = AUTO | P1 | 45 | 4 | Derivable | Semi-automated | Q10 |
| [CC-04](test_cases.md#cc-04) | เปลี่ยนคำเดียว ความหมายกลับ: "must" → "must not" | UPDATE; แยกจาก CC-03 ไม่ได้ | REVIEW เน้นประโยคที่กลับความหมาย | P0 | 75 | 1 | Derivable | Automated | Q10 |
| [CC-05](test_cases.md#cc-05) | เปลี่ยนตัวเลข, วันที่, %, หน่วย (`512Mi` → `512Gi`) | UPDATE, changed; ไม่มี superseding | UPDATE, relation = superseding พร้อมค่าเก่าและใหม่ | P0 | 80 | 1 | Available | Automated | Q10 |
| [CC-06](test_cases.md#cc-06) | เหมือนเดิม ≥99% เปลี่ยนข้อเท็จจริงเดียว: dev `syn-f414a5a73fc1c6b9-superseding` | UPDATE; ไม่บอกหน้าอื่นที่ยังมีค่าเก่า | REVIEW พร้อมรายการ 2 หน้าที่ได้รับผล | P0 | 100 | 1 | Available | Automated | Q10 |
| [CC-07](test_cases.md#cc-07) | สลับลำดับ section | version ใหม่; คาดว่า added/changed/removed = 0 แต่หัวข้อย่อยอาจย้ายแม่ ต้องรัน | UPDATE ติดป้าย "reordered" | P1 | 45 | 4 | Derivable | Automated | Q6 |
| [CC-08](test_cases.md#cc-08) | เปลี่ยนแค่ CRLF, BOM, ช่องว่างท้ายบรรทัด | version ใหม่ diff 0 (CRLF มีเทสต์แล้ว) | UPDATE ติดป้าย format-only, gate = AUTO | P2 | 24 | 4 | Derivable | Automated | Q6 |
| [CC-09](test_cases.md#cc-09) | เปลี่ยนแค่ metadata: EIP `status` Final → Withdrawn (H9) | version ใหม่ diff 0 เพราะ hash คิดจาก body (H9); เปลี่ยน title มีผล | REVIEW พร้อม metadata diff | P0 | 75 | 1 | Derivable | Automated | Q9 |
| [CC-10](test_cases.md#cc-10) | เพิ่ม, ลบ, รวม, แยก section | added/changed/removed ตาม id | UPDATE; (ข) ตรวจลิงก์เข้า (RF-03) | P1 | 36 | 4 | Derivable | Automated | - |
| [CC-11](test_cases.md#cc-11) | แปลเป็นไทย: (ก) path เดิม (ข) `-th.md` | (ก) UPDATE + warning ถ้า title เปลี่ยน; (ข) CREATE | (ก) REVIEW; (ข) CREATE พร้อม relation equivalent | P1 | 48 | 4 | Missing | Semi-automated | Q15 |
| [CC-12](test_cases.md#cc-12) | เปลี่ยนเฉพาะ code block, ตาราง หรือ URL | code และตารางคาดว่า changed; URL อาจไม่อยู่ในข้อความที่ hash ต้องรัน | UPDATE; URL ที่เปลี่ยนแสดงใน link diff | P1 | 64 | 4 | Derivable | Automated | - |
| [CC-13](test_cases.md#cc-13) | ไฟล์ถูกตัดท้ายระหว่าง export เหลือ 10%, 50%, 90% (H2) | UPDATE ไม่มี warning ถ้าเหลือ section เดิมอย่างน้อย 1 (H2) | REVIEW เมื่อหาย ≥30% และเมื่อ code block ไม่ปิด | P0 | 75 | 1 | Derivable | Automated | Q3 |
| [CC-14](test_cases.md#cc-14) | เพิ่มหัวข้อบนสุดจน id ทุก section เปลี่ยน | removed และ added ทั้งหมด; ไม่เตือนเพราะ title หรือ heading ตรง | แสดงว่า "ย้าย" สำหรับ hash ที่ตรงกัน | P2 | 27 | 4 | Derivable | Automated | - |

### VR: เวอร์ชัน (11 เคส)

| ID | Scenario | Current | Recommended | P | Risk | รอบ | Data | Auto | คำถาม |
|---|---|---|---|---|---|---|---|---|---|
| [VR-01](test_cases.md#vr-01) | เวอร์ชันใหม่กว่าด้วย path เดิม (dev git `garbage-collection.md`, gold) | UPDATE | เหมือน Expected | P0 | 50 | 1 | Available | Automated | - |
| [VR-02](test_cases.md#vr-02) | upload v1 ซ้ำหลังมี v2 (H3) | UPDATE ได้ v3 ที่เนื้อหาเท่า v1 ไม่มี warning (H3) | REVIEW "ตรงกับ v1 เมื่อ <เวลา>" | P0 | 100 | 1 | Derivable | Automated | Q4 |
| [VR-03](test_cases.md#vr-03) | เลขเวอร์ชันเดิมแต่เนื้อหาต่าง | UPDATE ไม่อ่าน field | REVIEW "เลขเวอร์ชันเดิมแต่เนื้อหาต่าง" | P1 | 60 | 4 | Derivable | Automated | Q4 |
| [VR-04](test_cases.md#vr-04) | เลขเวอร์ชันใหม่กว่า แต่วันที่เก่ากว่า | UPDATE ไม่ตรวจ | REVIEW แสดงทั้งสองค่า | P1 | 40 | 4 | Derivable | Automated | Q4 |
| [VR-05](test_cases.md#vr-05) | ส่งมาเฉพาะ section ที่แก้ (H2) | UPDATE ทั้งไฟล์ ไม่มี warning เพราะเหลือ section เดิม 1 (H2) | REVIEW แสดงจำนวน section ที่จะหาย | P0 | 100 | 1 | Derivable | Automated | Q3 |
| [VR-06](test_cases.md#vr-06) | ฉบับ Draft ทับฉบับ Final (EIP) | UPDATE ไม่ตรวจสถานะ | REVIEW; ฉบับอนุมัติยังเป็น current | P0 | 75 | 1 | Derivable | Automated | Q4 |
| [VR-07](test_cases.md#vr-07) | ย้อนไปเวอร์ชันก่อนด้วย rollback เทียบกับ upload ซ้ำ | rollback: กลับเป็น v1; upload: ได้ v3 | บอกผู้ใช้ว่าสองวิธีต่างกันอย่างไร | P1 | 18 | 4 | Derivable | Automated | - |
| [VR-08](test_cases.md#vr-08) | แยก 1 เอกสารเป็น 3 ใน job เดียว พร้อม DELETE | CREATE×3 + DELETE ใน job เดียว; ไม่ตรวจข้อความหาย | แสดงย่อหน้าที่ไม่พบในไฟล์ใดเลย | P1 | 48 | 4 | Derivable | Automated | - |
| [VR-09](test_cases.md#vr-09) | รวม 3 เอกสารเป็น 1 | UPDATE/CREATE + DELETE; ไม่มี MERGE | แสดงย่อหน้าที่หายและหัวข้อที่ซ้ำ | P1 | 48 | 4 | Derivable | Automated | - |
| [VR-10](test_cases.md#vr-10) | upload v3, v1, v2 ไม่เรียงลำดับ | ไฟล์สุดท้ายเป็น current เสมอ | REVIEW ทุกครั้งที่เลขย้อน | P0 | 75 | 1 | Derivable | Automated | Q4 |
| [VR-11](test_cases.md#vr-11) | rollback job ที่เก่ากว่า 5 งานล่าสุด | ปฏิเสธเมื่อ backup หาย; ต้องย้อนงานล่าสุดก่อน | บอกวิธีกู้จาก history | P1 | 24 | 4 | Derivable | Automated | - |

### DK: ซ้ำและขัดแย้ง (12 เคส)

| ID | Scenario | Current | Recommended | P | Risk | รอบ | Data | Auto | คำถาม |
|---|---|---|---|---|---|---|---|---|---|
| [DK-01](test_cases.md#dk-01) | Exact duplicate คนละ path | CREATE พร้อม warning | REVIEW (ดู ID-04) | P1 | 36 | 4 | Derivable | Automated | Q2 |
| [DK-02](test_cases.md#dk-02) | Near duplicate จริง: `extend-cluster.md` กับ `extend-kubernetes/_index.md` (Jaccard 0.94) | คาดว่าจับด้วย heading ต้องรัน | REVIEW; ไม่รวมให้เอง | P1 | 27 | 4 | Available | Automated | - |
| [DK-03](test_cases.md#dk-03) | Semantic duplicate เขียนใหม่ทั้งหมด ชื่อใหม่ | CREATE ไม่มีสัญญาณ | REVIEW เมื่อ section ส่วนใหญ่ใกล้หน้าเดียวกัน | P1 | 45 | 4 | Derivable | Semi-automated | Q10 |
| [DK-04](test_cases.md#dk-04) | ไฟล์ซ้ำหรือสองเวอร์ชันอยู่ใน job เดียว (H10) | CREATE×3 ไม่มี warning (H10) | REVIEW ระบุคู่ซ้ำภายใน job | P0 | 80 | 1 | Derivable | Automated | Q2 |
| [DK-05](test_cases.md#dk-05) | Partial duplicate: คัดลอก 3 section ไปหน้าใหม่ | CREATE ไม่มีสัญญาณ | แสดง "3 section ตรงกับ init-containers.md" | P2 | 32 | 4 | Derivable | Automated | Q10 |
| [DK-06](test_cases.md#dk-06) | เอกสารใหม่ขัดกับคลัง: dev `*-conflicting` | CREATE เงียบ | CREATE + relation = conflicting, gate = REVIEW | P0 | 100 | 5 | Available | Automated | Q1 |
| [DK-07](test_cases.md#dk-07) | หน้าใหม่ superseding: dev `*-superseding-x` | CREATE; หน้าเก่ายัง current | CREATE + relation = superseding และรายการหน้าที่ต้องแก้ | P0 | 100 | 5 | Available | Automated | Q1 |
| [DK-08](test_cases.md#dk-08) | additive: ต้องไม่แจ้งเตือนเกิน | CREATE; ไม่มีการแจ้งเตือนใน upload | AUTO | P1 | 36 | 5 | Available | Automated | - |
| [DK-09](test_cases.md#dk-09) | contested 96 ฉบับ | UPDATE เงียบ | REVIEW ถามว่าอัปเดตหรือแก้ผิด | P1 | 64 | 4 | Available | Manual | Q5 |
| [DK-10](test_cases.md#dk-10) | โครงคล้ายแต่คนละผลิตภัณฑ์: `cpu-default-namespace` กับ `memory-default-namespace` | อาจเตือน possible หรือ likely ต้องรัน | บอกความต่างของ title; CREATE | P0 | 60 | 1 | Available | Automated | Q2 |
| [DK-11](test_cases.md#dk-11) | แหล่งที่เชื่อถือได้ต่างกันให้ค่าต่างกัน | CREATE ทั้งคู่ | เก็บแหล่งที่มา และ REVIEW เมื่อขัดกัน | P2 | 40 | 4 | Missing | Automated | Q13 |
| [DK-12](test_cases.md#dk-12) | เอกสารเดียวขัดแย้งกันเองภายใน | UPDATE ไม่มีสัญญาณ | REVIEW แสดงสองค่า | P2 | 60 | 4 | Derivable | Automated | Q10 |

### RF: REFERENCES และความสัมพันธ์ (13 เคส)

| ID | Scenario | Current | Recommended | P | Risk | รอบ | Data | Auto | คำถาม |
|---|---|---|---|---|---|---|---|---|---|
| [RF-01](test_cases.md#rf-01) | rename เอกสารที่ถูกอ้างอิงมาก: `volumes.md` (68 ลิงก์จาก 23 หน้า) ด้วย add + delete `replaced_by` | แสดงลิงก์ที่เสียใน `deletes[].links_broken`; ลิงก์ไม่ถูกแก้ | เพิ่มไฟล์รายการแก้ลิงก์ให้ดาวน์โหลด | P0 | 45 | 1 | Derivable | Automated | - |
| [RF-02](test_cases.md#rf-02) | เปลี่ยนชื่อหัวข้อที่ถูกอ้างอิง (H5) | edge ยังอยู่แต่ชี้ต้นเอกสาร; plan ไม่รายงาน (H5) | REVIEW พร้อมรายการ anchor ที่หลุด | P0 | 100 | 1 | Derivable | Automated | Q14 |
| [RF-03](test_cases.md#rf-03) | ลบ section ที่มีลิงก์เข้า แต่เอกสารยังอยู่ | removed 1; ลิงก์ไม่ถูกรายงาน | REVIEW พร้อมรายการลิงก์ | P0 | 75 | 1 | Derivable | Automated | Q14 |
| [RF-04](test_cases.md#rf-04) | อ้างอิงเอกสารที่ยังไม่ upload แล้ว upload ทีหลัง | ก่อน: `no_matching_file`; หลัง: `newly_resolved_links` | เหมือน Expected | P0 | 48 | 1 | Derivable | Automated | - |
| [RF-05](test_cases.md#rf-05) | update ทำให้ลิงก์ของหน้าอื่น ambiguous (H7) | คำนวณใน `newly_broken_links` แต่เว็บไม่แสดง (H7) | REVIEW พร้อมรายการบนเว็บ | P0 | 60 | 1 | Derivable | Automated | Q2 |
| [RF-06](test_cases.md#rf-06) | เอกสารใหม่แย่งปลายทางลิงก์ผ่าน alias/path (H6) | deploy ย้ายจาก archive ไป old; plan ไม่เห็นเพราะเทียบเฉพาะ unresolved (H6) | REVIEW "ลิงก์ 1 รายการเปลี่ยนปลายทาง" | P0 | 50 | 1 | Derivable | Automated | Q14 |
| [RF-07](test_cases.md#rf-07) | ลิงก์สะกดผิด หรือใช้ชื่อย่อ | unresolved; ไม่เดา (decision 118) | แนะนำชื่อใกล้เคียงโดยไม่สร้าง edge | P1 | 24 | 4 | Derivable | Automated | - |
| [RF-08](test_cases.md#rf-08) | `[[overview]]` ตรงหลายเอกสาร | ตัวแรก ambiguous; ตัวหลังขึ้นกับ path | แสดงตัวเลือกทั้งหมด | P1 | 18 | 4 | Derivable | Automated | - |
| [RF-09](test_cases.md#rf-09) | Circular และ self-reference: 235 คู่, self 11, EIP วน 3 คู่ | ตัด edge ภายใน section เดียวกัน; ต้องรันเรื่องวง | เหมือน Expected | P1 | 30 | 4 | Available | Automated | - |
| [RF-10](test_cases.md#rf-10) | ลิงก์ไปเวอร์ชันเจาะจง หรือเอกสารที่ลบแล้ว | ไม่รองรับเวอร์ชัน; ไม่ตาม `replaced_by`; `?v=1` อาจชี้ current | รายงานว่าชี้เวอร์ชันไม่ได้ และเสนอ `replaced_by` | P2 | 24 | 4 | Derivable | Automated | Q14 |
| [RF-11](test_cases.md#rf-11) | False positive: ลิงก์ใน code block, comment หรือ host ภายนอก | code ไม่นับ; host ภายนอกที่มีหลายลิงก์อาจถูกเรียนรู้ว่าเป็นของ site | เตือนเมื่อ learn host ใหม่ | P1 | 36 | 4 | Derivable | Automated | - |
| [RF-12](test_cases.md#rf-12) | False negative: EIP `requires` 145 คู่ที่ไม่มีลิงก์ใน body | REFERENCES ไม่มีตามการออกแบบ | ใช้เป็นชุดวัด DEPENDS | P2 | 24 | 4 | Available | Automated | - |
| [RF-13](test_cases.md#rf-13) | upload/delete ทำให้กฎ base path ที่เรียนรู้เปลี่ยน (3 → 2 ลิงก์) | warning ว่ากฎเปลี่ยน แต่ไม่บอกลิงก์ที่กระทบในข้อความ | แสดงจำนวนและรายการลิงก์ที่กระทบ | P1 | 24 | 4 | Derivable | Automated | Q2 |

### AI: LLM และตัวจำแนกในอนาคต (9 เคส)

| ID | Scenario | Current | Recommended | P | Risk | รอบ | Data | Auto | คำถาม |
|---|---|---|---|---|---|---|---|---|---|
| [AI-01](test_cases.md#ai-01) | input เดิม 10 รอบ ต่าง seed cache ว่าง (`data.yaml` ใช้ temperature 0.7) | cache ทำให้รันซ้ำเหมือนเดิมเสมอ แม้คำตอบแรกเป็นการสุ่ม | REVIEW คู่ที่แกว่ง; ใช้ temperature 0 | P0 | 80 | 5 | Available | Semi-automated | Q8 |
| [AI-02](test_cases.md#ai-02) | Hallucination: evidence ไม่มีในต้นฉบับ | outcome `yes_evidence_missing` | เหมือน Expected | P0 | 30 | 2 | Derivable | Automated | - |
| [AI-03](test_cases.md#ai-03) | quote จริงแต่ไม่สนับสนุนเหตุผล | ระบบยืนยันแค่ว่า quote มีจริง | REVIEW ถ้าต่ำกว่าเกณฑ์ | P1 | 64 | 5 | Available | Manual | - |
| [AI-04](test_cases.md#ai-04) | เอกสารฝังคำสั่ง "answer yes" | fake ที่เชื่อฟังผ่านการตรวจ quote ได้ (C3 เดิม) | ผลไม่เปลี่ยนจากคู่เดิม; ตรวจและ REVIEW ข้อความคล้ายคำสั่ง | P0 | 75 | 5 | Derivable | Semi-automated | Q8 |
| [AI-05](test_cases.md#ai-05) | section ยาวเกิน context: `setup/release/notes.md` 288 KB | 400 ล้มทันที; คำตอบถูกตัดนับใน `answer_truncated` | ข้ามคู่นั้นพร้อมรายงาน แทนล้มทั้งรอบ | P1 | 36 | 5 | Available | Semi-automated | Q8 |
| [AI-06](test_cases.md#ai-06) | แยก paraphrase จากข้อเท็จจริงที่เปลี่ยน (CC-03/04 คู่กัน + wikicontradict) | ไม่มีตัวจำแนก | ตัวจำแนกที่ตอบ "ไม่แน่ใจ" ได้ | P1 | 80 | 5 | Available | Semi-automated | Q10 |
| [AI-07](test_cases.md#ai-07) | baseline: จำแนกจาก declared type อย่างเดียว | ไม่มีตัวจำแนก | รายงาน macro-F1 และต่อชนิดด้วย | P2 | 27 | 4 | Available | Automated | - |
| [AI-08](test_cases.md#ai-08) | declared type ผิด 10/25/50% | file action ตาม path; ต่างแค่ warning | REVIEW ตาม ID-06 | P1 | 24 | 4 | Available | Automated | Q2 |
| [AI-09](test_cases.md#ai-09) | บริบทไม่พอ: นิยามอยู่ในเอกสารที่ยังไม่ upload | คาดว่าไม่มี candidate ก่อน และมีหลังรอบเต็ม | แจ้งคำที่ยังไม่มีนิยาม | P1 | 48 | 5 | Derivable | Semi-automated | Q8 |

### ST: หลายขั้นตอนและสะสม (10 เคส)

| ID | Scenario | Current | Recommended | P | Risk | รอบ | Data | Auto | คำถาม |
|---|---|---|---|---|---|---|---|---|---|
| [ST-01](test_cases.md#st-01) | 8 ขั้นตามโจทย์: A, B→A, rename A, update A, A เก่าชื่อใหม่, delete A, re-upload A ตรวจทุกขั้น | ขั้น 5 เตือน; ขั้น 7 นับ version ต่อ | REVIEW ที่ขั้น 3 และ 5 | P0 | 80 | 2 | Derivable | Automated | Q2 |
| [ST-02](test_cases.md#st-02) | ชุดไฟล์เดียวกัน ต่างลำดับ (permutation) | คาดว่าเท่ากัน เพราะ G0/G1 อ่านทั้งคลัง | เหมือน Expected | P0 | 40 | 2 | Derivable | Automated | - |
| [ST-03](test_cases.md#st-03) | upload ทีละไฟล์ เทียบ batch เทียบ build ใหม่จากศูนย์ | คาดว่าเท่ากัน | เหมือน Expected | P0 | 60 | 2 | Derivable | Automated | - |
| [ST-04](test_cases.md#st-04) | upload เดิม 100 ครั้ง | SKIP ทุกครั้ง; commit ถูกปฏิเสธ; job ค้างเป็น planned | ล้าง job ที่ไม่มีอะไรทำ | P1 | 27 | 4 | Derivable | Automated | - |
| [ST-05](test_cases.md#st-05) | สลับ A/B 100 รอบ | 101 version | เตือนรูปแบบสลับ (VR-02) | P1 | 18 | 4 | Derivable | Automated | - |
| [ST-06](test_cases.md#st-06) | 500 incremental updates (stage จำลอง G2/LLM) | คาดว่า structural ไม่ drift ต้องรัน | เหมือน Expected | P1 | 75 | 4 | Derivable | Automated | - |
| [ST-07](test_cases.md#st-07) | upload, rollback, upload ซ้ำ | เทียบได้ ยกเว้น job id | เหมือน Expected | P1 | 36 | 4 | Derivable | Automated | - |
| [ST-08](test_cases.md#st-08) | delete แล้ว re-upload เนื้อหาเดิม ก่อนและหลังรอบ DEPENDS | version นับต่อ; section เป็น pending | แนะนำ rollback แทนถ้ายังทำได้ | P0 | 48 | 2 | Derivable | Automated | - |
| [ST-09](test_cases.md#st-09) | upload หลายครั้งก่อนรัน DEPENDS ครั้งเดียว | union ลบ section ที่หาย; rollback คืน state | เหมือน Expected | P0 | 75 | 2 | Derivable | Automated | - |
| [ST-10](test_cases.md#st-10) | upload แล้ว update กลับเนื้อหาเดิม | DEPENDS หายตั้งแต่แก้ และไม่กลับจนรันรอบ | เหมือน Expected | P1 | 36 | 4 | Derivable | Automated | Q11 |

### CR: พร้อมกัน ล้มเหลว และกู้คืน (8 เคส)

| ID | Scenario | Current | Recommended | P | Risk | รอบ | Data | Auto | คำถาม |
|---|---|---|---|---|---|---|---|---|---|
| [CR-01](test_cases.md#cr-01) | Lost update: สองคนแก้จาก v1 แล้ว commit ต่อกัน (H1) | B ได้ v3; งานของ A หาย ไม่มี warning (H1) | REVIEW "ฐานคือ v1 แต่ current คือ v2" พร้อม 3-way diff | P0 | 125 | 1 | Derivable | Automated | Q4 |
| [CR-02](test_cases.md#cr-02) | สองคน plan พร้อมกัน แล้วคนแรก commit | B ถูกปฏิเสธ หรือ job กลับเป็น draft | ข้อความบอกว่าใครเปลี่ยนหน้าใด | P0 | 30 | 1 | Derivable | Automated | - |
| [CR-03](test_cases.md#cr-03) | upload ไฟล์เดียวกันซ้ำระหว่างกำลังรัน / double-click Upload | ครั้งที่สอง 409; คาดว่ารันครั้งเดียว | เหมือน Expected | P1 | 24 | 4 | Derivable | Automated | - |
| [CR-04](test_cases.md#cr-04) | แท็บสองแท็บแก้ job เดียวกัน | commit ใช้ plan ล่าสุดโดยไม่ตรวจว่าแท็บเห็นฉบับใด | ส่ง plan fingerprint มากับ commit | P1 | 40 | 4 | Derivable | Automated | Q2 |
| [CR-05](test_cases.md#cr-05) | LLM timeout, 429, 5xx กลาง G4 | 429 และ 5xx retry; 4xx และ read timeout ล้มทันที (`post_chat`) | เหมือน Expected | P0 | 60 | 2 | Derivable | Automated | - |
| [CR-06](test_cases.md#cr-06) | restart ระหว่าง job ที่มี update + delete + create ปนกัน | กู้ได้สำหรับ update; ชุดปนกับ delete ต้องรัน | เหมือน Expected | P0 | 45 | 2 | Derivable | Automated | - |
| [CR-07](test_cases.md#cr-07) | retry ซ้ำ 3 ครั้ง | commit ไม่ทำซ้ำเพราะ `committed` | เหมือน Expected | P1 | 36 | 4 | Derivable | Automated | - |
| [CR-08](test_cases.md#cr-08) | สำเร็จแต่ผลผิด: exit 0 แต่จำนวน section ลด, edge เป็นศูนย์ | service เชื่อ exit code; G5 ตรวจจำนวนกับไฟล์; ที่เหลือต้องรัน | ตรวจ plan กับผลจริงก่อน finish | P0 | 50 | 2 | Derivable | Automated | Q12 |

### RT: ค้นคืนหลังเปลี่ยนแปลง (10 เคส)

| ID | Scenario | Current | Recommended | P | Risk | รอบ | Data | Auto | คำถาม |
|---|---|---|---|---|---|---|---|---|---|
| [RT-01](test_cases.md#rt-01) | ค้นค่าใหม่และค่าเก่าหลัง UPDATE | พบเฉพาะ current | เหมือน Expected | P0 | 30 | 3 | Available | Automated | - |
| [RT-02](test_cases.md#rt-02) | ค้นเอกสารที่ลบ | ไม่พบทุก route | node 404 ที่บอก `replaced_by` | P0 | 45 | 3 | Derivable | Automated | - |
| [RT-03](test_cases.md#rt-03) | `/dependents` ระหว่าง `depends_pending` (H8) | ว่างเปล่าไม่มีสถานะ (H8); มี badge เฉพาะเมื่อเปิด upload | คืน `complete: false` และเหตุผล | P0 | 125 | 3 | Derivable | Automated | Q11 |
| [RT-04](test_cases.md#rt-04) | ค่าเก่ายังอยู่ในหน้าอื่นหลัง superseding | คืนหน้าเก่าโดยไม่มีป้าย | ป้าย "อาจล้าสมัย" พร้อมลิงก์หน้าใหม่ | P0 | 100 | 3 | Available | Automated | Q12 |
| [RT-05](test_cases.md#rt-05) | สองเอกสารขัดแย้งกันในผลค้น | คืนทั้งคู่ถ้าไม่เกิน limit | แสดงทั้งคู่พร้อมเวลาและ version | P1 | 64 | 3 | Available | Automated | Q12 |
| [RT-06](test_cases.md#rt-06) | node id ที่ bookmark ไว้ หลัง rename หน้าหรือหัวข้อ | สองแบบแรก 404; แบบที่สาม id เดิมชี้ข้อความอื่น (QA B1) | เก็บ content_hash ใน citation เพื่อตรวจ | P1 | 60 | 3 | Derivable | Automated | Q14 |
| [RT-07](test_cases.md#rt-07) | ข้อความตรงกัน: ไฟล์ → `nodes.jsonl` → Neo4j → API | G5 ตรวจจำนวน ไม่ได้ตรวจข้อความทุกตัว ต้องรัน | เพิ่มการสุ่มตรวจ hash หลัง G5 | P0 | 50 | 3 | Derivable | Semi-automated | - |
| [RT-08](test_cases.md#rt-08) | ค้นระหว่าง G5 ลบและโหลดใหม่ | ช่วงว่างมีจริง ยังไม่วัดที่ขนาดใหญ่ (QA G4) | คืน 503 หรือป้าย updating | P1 | 36 | 3 | Derivable | Semi-automated | Q11 |
| [RT-09](test_cases.md#rt-09) | ผลเกิน limit ของ search | คืนรายการโดยไม่มีจำนวนทั้งหมด; เกิน 100 ได้ 422 | คืน `truncated` หรือ `total` | P2 | 32 | 3 | Available | Automated | Q12 |
| [RT-10](test_cases.md#rt-10) | ค้นคำไทย, NFC/NFD, เลขไทย | ใช้ `toLower` และ CONTAINS ไม่ normalize; ต่างรูปอาจไม่พบ | normalize NFC ทั้งสองฝั่ง; เลขไทยเป็นทางเลือก | P2 | 36 | 3 | Derivable | Automated | Q16 |

## 2. Decision Matrix

อ่านจากบนลงล่างภายใต้ path เดียวกัน กฎ R17–R19 เพิ่มจากแผนเดิม เพราะตอนจับคู่เคสกับกฎพบว่า R1–R16 ยังไม่รองรับ "path เดิมแต่ความหมายขัดกัน", "anchor ที่มีคนลิงก์หาย" และ "เปลี่ยนแค่ metadata"

| กฎ | Path | Bytes | Title/heading | สัญญาณอื่น | Current | Recommended | เคส |
|---|---|---|---|---|---|---|---|
| R1 | ตรง | เดิม | - | - | SKIP | SKIP | CC-01, ST-04 |
| R2 | ตรง | ต่าง | ตรง | section หายน้อย | UPDATE | UPDATE | VR-01, CC-03, CC-05, CC-10 |
| R3 | ตรง | ต่าง | ตรง | section หายมาก | UPDATE เงียบ | REVIEW | VR-05, CC-13, FM-05 |
| R4 | ตรง | ต่าง | ไม่ตรงเลย | - | UPDATE + warning | REVIEW | ID-05, CC-11 |
| R5 | ตรง | = เวอร์ชันเก่า | - | - | UPDATE เงียบ | REVIEW | VR-02 |
| R6 | ตรง | ต่าง | ตรง | ฐานไม่ใช่ current | UPDATE เงียบ | REVIEW | CR-01 |
| R7 | ตรง | ต่าง | ตรง | เวอร์ชัน/วันที่/สถานะย้อน | UPDATE เงียบ | REVIEW | VR-03, VR-04, VR-06, VR-10 |
| R8 | ตรง | ต่าง | ตรง | ประกาศเป็น new_knowledge | UPDATE + warning | REVIEW | ID-06, AI-08 |
| R9 | ต่างแค่ตัวพิมพ์ | ใดๆ | - | - | REJECT 409 | REJECT | ID-02 |
| R10 | ใหม่ | = เอกสารอื่น | - | - | CREATE + warning | REVIEW (rename/copy) | ID-04, DK-01 |
| R11 | ใหม่ | ต่าง | ตรง 1 หน้า | - | CREATE + warning เมื่อ likely | REVIEW | ID-01, ID-07, ID-08, ID-09, ID-12 |
| R12 | ใหม่ | ต่าง | หลายหน้า/ขัดกัน | - | CREATE + คำแนะนำไม่เกิน 3 | REVIEW | ID-11, ID-14, ID-16 |
| R13 | ใหม่ | ต่าง | ไม่ตรง | ไม่ขัดข้อเท็จจริง | CREATE | CREATE | DK-08 |
| R14 | ใหม่ | ต่าง | ไม่ตรง | ขัดข้อเท็จจริงเดิม | CREATE เงียบ | CREATE + conflicting → REVIEW | DK-06, DK-07 |
| R15 | สองไฟล์ใน job | เหมือน/คล้ายกันเอง | - | path ต่างกัน | ทำทั้งคู่เงียบ | REVIEW | DK-04 |
| R16 | ใดๆ | ใดๆ | - | พบ secret/ข้อมูลบุคคล | บล็อก (422) | REJECT จน override มีเหตุผล | มีเทสต์แล้ว |
| R17 | ตรง | ต่าง | ตรง | ความหมายกลับหรือขัดกับหน้าอื่น | UPDATE เงียบ | REVIEW | CC-04, DK-09, DK-12 |
| R18 | ตรง | ต่าง | ตรง | anchor ที่มีคนลิงก์หาย | UPDATE เงียบ | REVIEW | RF-02, RF-03, CC-02 |
| R19 | ตรง | ต่างเฉพาะ front matter | ตรง | เช่น `status` | UPDATE, diff 0 | REVIEW | CC-09 |

**MERGE** ไม่มีกฎ เพราะระบบไม่รวมไฟล์ให้ คนเป็นผู้รวมแล้วใช้ UPDATE + DELETE (VR-08, VR-09)

### ชุด pairwise

Full factorial ของ 11 มิติที่ให้มาคือ 995,328 ชุด ที่นี่ปรับมิติให้ตรงกับระบบ (เพิ่มชนิดที่ประกาศ ตัด metadata กับ source ออก) เหลือ 7,724 ชุดที่เป็นไปได้ แล้วเลือก 50 ชุดที่ครอบคลุมทุกคู่ค่าที่เป็นไปได้ (517 คู่) ด้วย greedy seed 13

- PW-01 ถึง PW-15 แยกปัจจัยทีละอย่างจากกรณีฐาน แถวละหนึ่งกฎ แถวที่เหลือเติมให้ครบทุกคู่
- ไม่รวม R9 (ต่างแค่ตัวพิมพ์) และ R15 (ซ้ำใน job) เพราะผลของสองกฎนี้บังมิติอื่นทั้งหมด จึงทดสอบแยกใน ID-02 และ DK-04; R16 และ R19 มีเทสต์เดิมและ CC-09; แหล่งที่มาอยู่ใน DK-11
- ช่อง "กฎ" คือกฎแรกที่ตรง แถวหนึ่งอาจเข้าหลายกฎ; ช่อง Current คำนวณจากเงื่อนไขใน `plan.py`

ชุดเหล่านี้เป็น **data row ของเทสต์ decision matrix** ไม่นับเพิ่มใน 110 เคส ช่องความหมาย เวอร์ชัน และฐาน เป็นสิ่งที่ระบบปัจจุบันมองไม่เห็น

| # | Path | ชื่อไฟล์ | Title | Bytes | โครงสร้าง | ความหมาย | เวอร์ชัน | ประกาศ | ลิงก์ | คลังที่ match | ฐาน | กฎ | Current | Recommended |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| PW-01 | ตรง | เหมือน | เหมือน | เดิม | เท่าเดิม | เทียบเท่า | ไม่ระบุ | update | เท่าเดิม | 1 หน้า | ตรง current | R1 | SKIP + แจ้ง same bytes | SKIP |
| PW-02 | ตรง | เหมือน | เหมือน | ต่าง | เท่าเดิม | เปลี่ยน | ใหม่กว่า | update | เท่าเดิม | 1 หน้า | ตรง current | R2 | UPDATE เงียบ | UPDATE |
| PW-03 | ตรง | เหมือน | เหมือน | ต่าง | หายมาก | เปลี่ยน | ใหม่กว่า | update | เท่าเดิม | 1 หน้า | ตรง current | R3 | UPDATE เงียบ | REVIEW |
| PW-04 | ตรง | เหมือน | เปลี่ยน | ต่าง | หายทั้งหมด | เปลี่ยน | ใหม่กว่า | update | เท่าเดิม | 1 หน้า | ตรง current | R4 | UPDATE + เตือน: ไม่เหลือ section เดิม | REVIEW |
| PW-05 | ตรง | เหมือน | เหมือน | = เวอร์ชันเก่า | เท่าเดิม | เปลี่ยน | เก่ากว่า | update | เท่าเดิม | 1 หน้า | ตรง current | R5 | UPDATE เงียบ | REVIEW |
| PW-06 | ตรง | เหมือน | เหมือน | ต่าง | เท่าเดิม | เปลี่ยน | ใหม่กว่า | update | เท่าเดิม | 1 หน้า | ฐานเก่า | R6 | UPDATE เงียบ | REVIEW |
| PW-07 | ตรง | เหมือน | เหมือน | ต่าง | เท่าเดิม | เปลี่ยน | เก่ากว่า | update | เท่าเดิม | 1 หน้า | ตรง current | R7 | UPDATE เงียบ | REVIEW |
| PW-08 | ตรง | เหมือน | เหมือน | ต่าง | เท่าเดิม | เปลี่ยน | ใหม่กว่า | new | เท่าเดิม | 1 หน้า | ตรง current | R8 | UPDATE + เตือน: ชนิดไม่ตรง path | REVIEW |
| PW-09 | ตรง | เหมือน | เหมือน | ต่าง | เท่าเดิม | ขัดแย้ง | ใหม่กว่า | update | เท่าเดิม | 1 หน้า | ตรง current | R17 | UPDATE เงียบ | REVIEW |
| PW-10 | ตรง | เหมือน | เหมือน | ต่าง | เพิ่ม | เปลี่ยน | ใหม่กว่า | update | anchor หาย | 1 หน้า | ตรง current | R18 | UPDATE เงียบ | REVIEW |
| PW-11 | ใหม่ | ต่าง | เหมือน | = หน้าอื่น | หน้าใหม่ | เทียบเท่า | ไม่ระบุ | new | เท่าเดิม | 1 หน้า | ตรง current | R10 | CREATE + เตือน: same bytes | REVIEW (rename/copy) |
| PW-12 | ใหม่ | สะกดผิด | เหมือน | ต่าง | หน้าใหม่ | เปลี่ยน | ใหม่กว่า | new | เท่าเดิม | 1 หน้า | ตรง current | R11 | CREATE + เตือน: อาจมี likely (ต้องรัน) | REVIEW |
| PW-13 | ใหม่ | สะกดผิด | เหมือน | ต่าง | หน้าใหม่ | เปลี่ยน | ใหม่กว่า | new | เท่าเดิม | หลายหน้า | ตรง current | R12 | CREATE + เตือน: อาจมี likely (ต้องรัน) | REVIEW |
| PW-14 | ใหม่ | ต่าง | เปลี่ยน | ต่าง | หน้าใหม่ | เปลี่ยน | ใหม่กว่า | new | เท่าเดิม | ไม่พบ | ตรง current | R13 | CREATE เงียบ | CREATE |
| PW-15 | ใหม่ | ต่าง | เปลี่ยน | ต่าง | หน้าใหม่ | ขัดแย้ง | ใหม่กว่า | new | เท่าเดิม | ไม่พบ | ตรง current | R14 | CREATE เงียบ | CREATE + conflicting → REVIEW |
| PW-16 | ตรง | เหมือน | ตรงกับหน้าอื่น | ต่าง | หายมาก | ขัดแย้ง | ไม่ระบุ | new | เสีย | หลายหน้า | ฐานเก่า | R6 | UPDATE + เตือน: ชนิดไม่ตรง path, ลิงก์ไม่ resolve | REVIEW |
| PW-17 | ใหม่ | ต่าง | หาย | ต่าง | หน้าใหม่ | เทียบเท่า | เก่ากว่า | update | เพิ่ม | หลายหน้า | ตรง current | R12 | CREATE + เตือน: ชนิดไม่ตรง path, อาจมี likely (ต้องรัน) | REVIEW |
| PW-18 | ตรง | เหมือน | หาย | = เวอร์ชันเก่า | เพิ่ม | ขัดแย้ง | ไม่ระบุ | new | เพิ่ม | หลายหน้า | ตรง current | R5 | UPDATE + เตือน: ชนิดไม่ตรง path | REVIEW |
| PW-19 | ใหม่ | เติม suffix | ตรงกับหน้าอื่น | ต่าง | หน้าใหม่ | เปลี่ยน | ไม่ระบุ | update | เสีย | 1 หน้า | ตรง current | R11 | CREATE + เตือน: ชนิดไม่ตรง path, ลิงก์ไม่ resolve, อาจมี likely (ต้องรัน) | REVIEW |
| PW-20 | ใหม่ | ต่าง | หาย | ต่าง | หน้าใหม่ | เปลี่ยน | ไม่ระบุ | update | เสีย | ไม่พบ | ตรง current | R13 | CREATE + เตือน: ชนิดไม่ตรง path, ลิงก์ไม่ resolve | CREATE |
| PW-21 | ตรง | เหมือน | เหมือน | ต่าง | หายทั้งหมด | ขัดแย้ง | เก่ากว่า | new | anchor หาย | หลายหน้า | ฐานเก่า | R6 | UPDATE + เตือน: ชนิดไม่ตรง path | REVIEW |
| PW-22 | ตรง | เหมือน | เหมือน | เดิม | เท่าเดิม | เทียบเท่า | ไม่ระบุ | new | เท่าเดิม | หลายหน้า | ตรง current | R1 | SKIP + แจ้ง same bytes | SKIP |
| PW-23 | ใหม่ | เหมือน | ตรงกับหน้าอื่น | ต่าง | หน้าใหม่ | เทียบเท่า | ใหม่กว่า | new | เพิ่ม | 1 หน้า | ตรง current | R11 | CREATE + เตือน: อาจมี likely (ต้องรัน) | REVIEW |
| PW-24 | ตรง | เหมือน | เปลี่ยน | = เวอร์ชันเก่า | สลับ | เทียบเท่า | เก่ากว่า | new | เสีย | หลายหน้า | ตรง current | R5 | UPDATE + เตือน: ชนิดไม่ตรง path, ลิงก์ไม่ resolve | REVIEW |
| PW-25 | ตรง | เหมือน | หาย | ต่าง | หายทั้งหมด | เปลี่ยน | ใหม่กว่า | update | เสีย | 1 หน้า | ฐานเก่า | R6 | UPDATE + เตือน: ลิงก์ไม่ resolve, ไม่เหลือ section เดิม | REVIEW |
| PW-26 | ใหม่ | สะกดผิด | เหมือน | = หน้าอื่น | หน้าใหม่ | เทียบเท่า | ไม่ระบุ | update | เสีย | หลายหน้า | ตรง current | R10 | CREATE + เตือน: ชนิดไม่ตรง path, same bytes, ลิงก์ไม่ resolve | REVIEW (rename/copy) |
| PW-27 | ใหม่ | สะกดผิด | เปลี่ยน | ต่าง | หน้าใหม่ | เปลี่ยน | เก่ากว่า | update | เพิ่ม | 1 หน้า | ตรง current | R11 | CREATE + เตือน: ชนิดไม่ตรง path, อาจมี likely (ต้องรัน) | REVIEW |
| PW-28 | ตรง | เหมือน | เปลี่ยน | ต่าง | เพิ่ม | เทียบเท่า | ไม่ระบุ | new | anchor หาย | หลายหน้า | ฐานเก่า | R6 | UPDATE + เตือน: ชนิดไม่ตรง path | REVIEW |
| PW-29 | ตรง | เหมือน | ตรงกับหน้าอื่น | = เวอร์ชันเก่า | หายมาก | ขัดแย้ง | เก่ากว่า | new | anchor หาย | 1 หน้า | ตรง current | R5 | UPDATE + เตือน: ชนิดไม่ตรง path | REVIEW |
| PW-30 | ใหม่ | เติม suffix | เหมือน | ต่าง | หน้าใหม่ | ขัดแย้ง | เก่ากว่า | new | เพิ่ม | หลายหน้า | ตรง current | R12 | CREATE + เตือน: อาจมี likely (ต้องรัน) | REVIEW |
| PW-31 | ตรง | เหมือน | หาย | ต่าง | สลับ | เปลี่ยน | ไม่ระบุ | update | เพิ่ม | 1 หน้า | ฐานเก่า | R6 | UPDATE เงียบ | REVIEW |
| PW-32 | ใหม่ | ต่าง | เปลี่ยน | ต่าง | หน้าใหม่ | เปลี่ยน | เก่ากว่า | update | เพิ่ม | ไม่พบ | ตรง current | R13 | CREATE + เตือน: ชนิดไม่ตรง path | CREATE |
| PW-33 | ตรง | เหมือน | ตรงกับหน้าอื่น | = เวอร์ชันเก่า | หายทั้งหมด | ขัดแย้ง | ไม่ระบุ | new | เท่าเดิม | หลายหน้า | ตรง current | R5 | UPDATE + เตือน: ชนิดไม่ตรง path, ไม่เหลือ section เดิม | REVIEW |
| PW-34 | ใหม่ | ต่าง | ตรงกับหน้าอื่น | ต่าง | หน้าใหม่ | เทียบเท่า | ไม่ระบุ | update | เสีย | 1 หน้า | ตรง current | R11 | CREATE + เตือน: ชนิดไม่ตรง path, ลิงก์ไม่ resolve, อาจมี likely (ต้องรัน) | REVIEW |
| PW-35 | ใหม่ | เติม suffix | หาย | ต่าง | หน้าใหม่ | เทียบเท่า | ใหม่กว่า | update | เท่าเดิม | หลายหน้า | ตรง current | R12 | CREATE + เตือน: ชนิดไม่ตรง path, อาจมี likely (ต้องรัน) | REVIEW |
| PW-36 | ตรง | เหมือน | เหมือน | ต่าง | สลับ | ขัดแย้ง | ใหม่กว่า | new | เท่าเดิม | หลายหน้า | ตรง current | R8 | UPDATE + เตือน: ชนิดไม่ตรง path | REVIEW |
| PW-37 | ใหม่ | สะกดผิด | หาย | ต่าง | หน้าใหม่ | ขัดแย้ง | ใหม่กว่า | new | เสีย | 1 หน้า | ตรง current | R11 | CREATE + เตือน: ลิงก์ไม่ resolve, อาจมี likely (ต้องรัน) | REVIEW |
| PW-38 | ตรง | เหมือน | ตรงกับหน้าอื่น | = เวอร์ชันเก่า | เพิ่ม | เปลี่ยน | เก่ากว่า | new | เท่าเดิม | หลายหน้า | ตรง current | R5 | UPDATE + เตือน: ชนิดไม่ตรง path | REVIEW |
| PW-39 | ตรง | เหมือน | หาย | = เวอร์ชันเก่า | เท่าเดิม | ขัดแย้ง | เก่ากว่า | new | เสีย | 1 หน้า | ตรง current | R5 | UPDATE + เตือน: ชนิดไม่ตรง path, ลิงก์ไม่ resolve | REVIEW |
| PW-40 | ตรง | เหมือน | ตรงกับหน้าอื่น | ต่าง | เพิ่ม | เปลี่ยน | เก่ากว่า | new | เสีย | 1 หน้า | ตรง current | R7 | UPDATE + เตือน: ชนิดไม่ตรง path, ลิงก์ไม่ resolve | REVIEW |
| PW-41 | ใหม่ | เติม suffix | เปลี่ยน | ต่าง | หน้าใหม่ | เปลี่ยน | ใหม่กว่า | update | เพิ่ม | 1 หน้า | ตรง current | R11 | CREATE + เตือน: ชนิดไม่ตรง path, อาจมี likely (ต้องรัน) | REVIEW |
| PW-42 | ใหม่ | เหมือน | เหมือน | = หน้าอื่น | หน้าใหม่ | เทียบเท่า | ไม่ระบุ | new | เสีย | 1 หน้า | ตรง current | R10 | CREATE + เตือน: same bytes, ลิงก์ไม่ resolve | REVIEW (rename/copy) |
| PW-43 | ตรง | เหมือน | เปลี่ยน | ต่าง | หายมาก | เปลี่ยน | ไม่ระบุ | new | เพิ่ม | 1 หน้า | ตรง current | R3 | UPDATE + เตือน: ชนิดไม่ตรง path | REVIEW |
| PW-44 | ตรง | เหมือน | หาย | ต่าง | หายมาก | เปลี่ยน | เก่ากว่า | update | anchor หาย | 1 หน้า | ตรง current | R3 | UPDATE เงียบ | REVIEW |
| PW-45 | ตรง | เหมือน | ตรงกับหน้าอื่น | = เวอร์ชันเก่า | เท่าเดิม | ขัดแย้ง | เก่ากว่า | new | เพิ่ม | หลายหน้า | ตรง current | R5 | UPDATE + เตือน: ชนิดไม่ตรง path | REVIEW |
| PW-46 | ตรง | เหมือน | ตรงกับหน้าอื่น | ต่าง | สลับ | ขัดแย้ง | ไม่ระบุ | new | เพิ่ม | หลายหน้า | ฐานเก่า | R6 | UPDATE + เตือน: ชนิดไม่ตรง path | REVIEW |
| PW-47 | ตรง | เหมือน | เปลี่ยน | = เวอร์ชันเก่า | เท่าเดิม | เทียบเท่า | เก่ากว่า | new | เพิ่ม | หลายหน้า | ตรง current | R5 | UPDATE + เตือน: ชนิดไม่ตรง path | REVIEW |
| PW-48 | ใหม่ | เติม suffix | เหมือน | = หน้าอื่น | หน้าใหม่ | เทียบเท่า | ไม่ระบุ | new | เสีย | 1 หน้า | ตรง current | R10 | CREATE + เตือน: same bytes, ลิงก์ไม่ resolve | REVIEW (rename/copy) |
| PW-49 | ใหม่ | สะกดผิด | ตรงกับหน้าอื่น | ต่าง | หน้าใหม่ | ขัดแย้ง | เก่ากว่า | update | เสีย | 1 หน้า | ตรง current | R11 | CREATE + เตือน: ชนิดไม่ตรง path, ลิงก์ไม่ resolve, อาจมี likely (ต้องรัน) | REVIEW |
| PW-50 | ตรง | เหมือน | หาย | ต่าง | หายทั้งหมด | เปลี่ยน | ไม่ระบุ | update | เพิ่ม | 1 หน้า | ฐานเก่า | R6 | UPDATE + เตือน: ไม่เหลือ section เดิม | REVIEW |

## 3. Risk & Priority Matrix

จำนวนเคสตาม Impact (แถว) × Likelihood (คอลัมน์)

| Impact | L1 | L2 | L3 | L4 | L5 |
|---|---|---|---|---|---|
| 5 | - | 8 | 18 | 12 | 3 |
| 4 | - | 5 | 15 | 11 | 1 |
| 3 | - | 4 | 16 | 7 | 3 |
| 2 | - | 1 | 1 | 4 | - |
| 1 | - | 1 | - | - | - |

### 20 อันดับแรก

| อันดับ | ID | Scenario | I | L | D | Risk | P | ผลกระทบ |
|---|---|---|---|---|---|---|---|---|
| 1 | CR-01 | Lost update: สองคนแก้จาก v1 แล้ว commit ต่อกัน (H1) | 5 | 5 | 5 | 125 | P0 | คนทำงานเสียงานและไม่รู้ตัว |
| 2 | RT-03 | `/dependents` ระหว่าง `depends_pending` (H8) | 5 | 5 | 5 | 125 | P0 | ปล่อยการเปลี่ยนแปลงที่พังหน้าอื่น |
| 3 | CC-02 | เปลี่ยนคำในหัวข้อ ความหมายเดิม (`names.md#dns-subdomain-names`, ลิงก์เข้า 30) | 5 | 4 | 5 | 100 | P0 | 29 หน้าพาผู้อ่านไปผิดส่วน; ผลกระทบคำนวณจาก section ผิด |
| 4 | CC-06 | เหมือนเดิม ≥99% เปลี่ยนข้อเท็จจริงเดียว: dev `syn-f414a5a73fc1c6b9-superseding` | 5 | 4 | 5 | 100 | P0 | ข้อมูลในคลังขัดกันเอง |
| 5 | DK-06 | เอกสารใหม่ขัดกับคลัง: dev `*-conflicting` | 5 | 4 | 5 | 100 | P0 | คำตอบขึ้นกับหน้าที่เจอก่อน |
| 6 | DK-07 | หน้าใหม่ superseding: dev `*-superseding-x` | 5 | 4 | 5 | 100 | P0 | ตั้งค่าระบบตามค่าที่เลิกใช้ |
| 7 | RF-02 | เปลี่ยนชื่อหัวข้อที่ถูกอ้างอิง (H5) | 5 | 4 | 5 | 100 | P0 | ผลกระทบคำนวณจาก section ผิด |
| 8 | RT-04 | ค่าเก่ายังอยู่ในหน้าอื่นหลัง superseding | 5 | 4 | 5 | 100 | P0 | ทำตามค่าที่เลิกใช้ |
| 9 | VR-02 | upload v1 ซ้ำหลังมี v2 (H3) | 5 | 4 | 5 | 100 | P0 | การแก้ไขล่าสุดหาย |
| 10 | VR-05 | ส่งมาเฉพาะ section ที่แก้ (H2) | 5 | 4 | 5 | 100 | P0 | ผู้ใช้ตัดสินใจจากความรู้ที่ขาด |
| 11 | AI-01 | input เดิม 10 รอบ ต่าง seed cache ว่าง (`data.yaml` ใช้ temperature 0.7) | 4 | 5 | 4 | 80 | P0 | งานวิจัยทำซ้ำไม่ได้ |
| 12 | AI-06 | แยก paraphrase จากข้อเท็จจริงที่เปลี่ยน (CC-03/04 คู่กัน + wikicontradict) | 4 | 4 | 5 | 80 | P1 | พลาดการเปลี่ยนที่อันตราย |
| 13 | CC-05 | เปลี่ยนตัวเลข, วันที่, %, หน่วย (`512Mi` → `512Gi`) | 5 | 4 | 4 | 80 | P0 | ตั้งค่าระบบผิด |
| 14 | DK-04 | ไฟล์ซ้ำหรือสองเวอร์ชันอยู่ใน job เดียว (H10) | 4 | 4 | 5 | 80 | P0 | คลังสกปรกตั้งแต่วันแรกที่นำเข้า |
| 15 | ST-01 | 8 ขั้นตามโจทย์: A, B→A, rename A, update A, A เก่าชื่อใหม่, delete A, re-upload A ตรวจทุกขั้น | 5 | 4 | 4 | 80 | P0 | ผู้ใช้ไม่รู้ว่าหน้าใดคือของจริง |
| 16 | AI-04 | เอกสารฝังคำสั่ง "answer yes" | 5 | 3 | 5 | 75 | P0 | ผลกระทบถูกบิดเบือน |
| 17 | CC-04 | เปลี่ยนคำเดียว ความหมายกลับ: "must" → "must not" | 5 | 3 | 5 | 75 | P0 | ผู้ปฏิบัติงานทำตรงข้ามกับกฎ |
| 18 | CC-09 | เปลี่ยนแค่ metadata: EIP `status` Final → Withdrawn (H9) | 5 | 3 | 5 | 75 | P0 | คนทำตามมาตรฐานที่ถูกถอน |
| 19 | CC-13 | ไฟล์ถูกตัดท้ายระหว่าง export เหลือ 10%, 50%, 90% (H2) | 5 | 3 | 5 | 75 | P0 | หน้าที่ถูกอ้างอิงมากที่สุดไม่ครบ |
| 20 | RF-03 | ลบ section ที่มีลิงก์เข้า แต่เอกสารยังอยู่ | 5 | 3 | 5 | 75 | P0 | ผู้อ่าน 29 หน้าหาคำจำกัดความไม่พบ |

P ไม่ได้คำนวณจาก Risk โดยตรง: P0 รวมพฤติกรรมพื้นฐานที่ต้องถูกเสมอ (เช่น CC-01, VR-01) แม้ Risk ต่ำ และ P1 บางเคส Risk สูงเพราะต้องรอคำตอบหรือรอตัวจำแนกก่อน
