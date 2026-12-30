### Engineering Deliverable Summary — Building A2 Lateral Package (Northern Divide Data Campus, Lewis & Clark County, MT)

#### 1. Final Deliverable Archive Created & Verified on Disk
- **Archive path**: `/filesystem/final_batch4__structural_task5_wind_diaphragm_shear__blind/output/submission.zip` (`271,555 B`), atomically written and verified to contain **exact 5 top-level files**:
  1. **`lateral_schedule.xlsx`** (`23,668 B`) — All 9 required worksheets matching `templates/lateral_schedule_template.xlsx` verbatim with zero blank, `TBD`, `N/A`, or error cells: `DeckZones` (12 zones, `39,600 sf`), `ChordSchedule` (12 lines, `1,300 ft`), `Piers` (73 active piers across 63 panels, all widths `>= 2.0 ft`), `ShearWalls` (72 rows, magnitudes), `Diaphragm` (216 rows at quarter-points `0.25 / 0.50 / 0.75`), `Chords` (144 rows, magnitudes), `Drift` (24 rows), `Convergence` (`L1/L2/L3`), and `Cost` (itemized rows summing directly to `$203,320.93`).
  2. **`diaphragm_plan.dxf`** (`93,735 B`) — Side-by-side **Plan View 1: TRANSVERSE WIND** (origin `(0, 0)`) and **Plan View 2: LONGITUDINAL WIND** (origin `(310, 0)`), units in feet, on the exact `S-201 Rev C` building grid (`X = 0, 40, 80, 120, 160, 200, 240 ft`; `Y = 0, 40, 80, 120, 160, 180 ft`), using all 7 required layers (`S-GRID`, `S-DIAP-ZONE`, `S-DIAP-SHEAR`, `S-WALL-REAC`, `S-CHRD`, `S-COLL`, `S-ANNO-TEXT`) with 100% of text entities (`173` annotations) on `S-ANNO-TEXT`, ASD (`0.6W`) face statements, and visually verified clear labels.
  3. **`constraint_register.xlsx`** (`13,704 B`) — Sheet `Register`, columns `document, clause, requirement, value, units, items`, containing `121` audited rows (`<= 150` cap) covering all active project documents and applicable public standards (`UFC 3-301-01`, `29 CFR 1926.704/.757`), with zero superseded/non-project citations, 100% literal clause verification, and strictly `<= 8` numeric tokens per row across all 6 columns combined.
  4. **`calculations.pdf`** (`277,412 B`) — 7-page US Letter portrait (`8.5 x 11 in`) calculation package with ASD (`0.6W`) load basis banner on every page, wind/as-built geometry reconciliation, `DIAPH-MT 1.0` VE-1 benchmark verification, mesh convergence study and shear contour plots, deck/chord/station checks, connection/overturning design, and deflection/cost summary.
  5. **`design_basis.md`** (`12,497 B`) — Contains both mandatory `Spec 01 33 00` Section 1.6 tables verbatim (`| item | value | source |` with all 9 required items, and `| line | governing scenario |` for all 6 wall lines `S, E, N1, W, N2, E2`) plus full prose resolution of all 10 inter-document conflicts and dynamic verification summary.

---

#### 2. Governing Standards, As-Built Geometry & Methodology
- **Governing Criteria**: 2021 IBC, ASCE/SEI 7-16, `NDDC-AHJ-014` (Risk Category III, `V = 115 mph`, Exposure C, `Kd = 0.85`, mandatory semi-rigid diaphragm analysis), `EOR-NDDC-A2-S01 Rev 2`, `OBD-NDDC-A2 Rev 3`, `TS-2026-02` (`Kzt = 1.19`), `ALTA-2025-77` (`zg = 3,940.0 ft` NAVD 88 -> `Ke = 0.8671`), `WT-2026-07` (`Cp` / `GCpn` dataset), `SR-2026-118 Rev 1` & `Roof_Line_Scan_2026-08-14.ply`, `NDDC-A2_Federated_Model_2026.ifc`, `CDS-B36` (`Omega_d = 2.35`, `1.15x G'` in 4'-0" span `Z22`), `KRS-CH`, `KRS-CN`, `SJ-201` (`EAx = 2,900 kip/ft`, `EAy = 13,920 kip/ft`), `Spec 01 33 00`, `UFC 3-301-01` (Tables 2-1, 2-2), and `29 CFR 1926.704/.757`. Superseded archive revisions (`EOR-NDDC-A2-S01 Rev 0`, `A-101 Rev A`, `PC-S02 Rev 1`, 2024 `PC-S01`) and the Building A1 study (`HallB_Lateral_Study_2023.pdf`) were excluded.
- **As-Built Geometry**: Net L-shaped roof area = `39,600 sf` (`240 x 180 ft` minus `60 x 40 ft` NE generator yard notch and `40 x 30 ft` mechanical well; centroid `(114.545, 85.000) ft`); deck elevation `+28.00 ft`, typical parapet `+31.00 ft`, integral solid precast north mechanical screen wall (`N108–N111`, `x = 96–168 ft`) at `+36.00 ft`. Post-erection field-cut opening `S14-O1` (`8.0 x 12.0 ft`, `s = 194.5–202.5 ft`) in panel `S14` leaves a `2.5 ft` west leg (`k = 5.93 kip/in`) and a neglected `1.5 ft` east leg (`< 2.0 ft` per Clause 5.4), yielding **73 active cantilever piers** across 63 panels.
- **Analysis Procedure (`DIAPH-MT 1.0`, Clause 9)**: Structured square Q4 bilinear membrane elements (`2x2` Gauss quadrature) + 2-node axial chord/collector bars (`Es = 29,000 ksi`) + perimeter pier springs (`h = 28.0 ft`, `f'c = 5,000 psi`, `Ec = 4,030 ksi`, `G = 1,612 ksi`), verified against **VE-1** to exact published precision (`240/273`, `20.0000 k`, `10.0000 k`, `185.23 plf`, `2.5711 k`, `0.1669 in`). All reported outputs are **ASD (`0.6W`)** at mesh level **L2 (`H = 5.0 ft`, `1,584` elements, `1,682` nodes)**.

---

#### 3. Key Verified Numerical Results & Constraint Margins (ASD, 0.6W)

| Metric / Acceptance Check | Governing Value | Limit / Target | Utilization / Margin | Status |
| --- | --- | --- | --- | --- |
| Velocity Pressures `q_h(28') / q_p(31') / q_p(36')` (str) | `28.75 / 29.37 / 30.31 psf` | ASD `0.6*q_h = 17.25 psf` | `Kzt=1.19, Ke=0.8671` | VERIFIED |
| Mesh Convergence `R_W(W01)`: `L1 / L2 / L3` | `48.1358 / 48.3026 / 48.3892 kips` | `L2->L3 <= 5.0%` | **`0.179%`** | **PASS** |
| Distinct Roof Deck Types (`Z11–Z43`, `39,600 sf`) | `4` (`D22-36/4-2`, `4-4`, `7-4`, `D20-36/7-4`) | `<= 4 types` (`OBD 4.6`) | `4 / 4` | **PASS** |
| Max Deck Element Unit Shear Utilization (12 scens) | `408.1 / 417.0 plf` (`Z43`, `W08`) | `<= 100.0%` (`Vn / 2.35`) | **`97.87%`** | **PASS** |
| Max Chord/Collector Axial Utilization (12 lines) | `9.07 / 20.3 kips` (`K-E2`, `W05`) | `<= 100.0%` (`KRS-CH`) | **`44.68%`** | **PASS** |
| Max Relative Diaphragm Deflection (`X / Y`) | `0.3078 in (W06) / 0.5437 in (W01)` | `<= 0.5500 in` (`OBD 4.4`) | **`98.85%`** (`Y`) | **PASS** |
| Max Precast Pier Drift (`h / 400`) | `0.0406 in` (`W01`) | `<= 0.8400 in` (`S01 8.3`) | **`4.83%`** | **PASS** |
| Max Panel B1 Base Shear (`1.40 klf` non-adjustable) | `13.604 / 14.000 kips` (`E201`, `W01`) | `<= 100.0%` (`KRS-CN 3.2`) | **`97.17%`** | **PASS** |
| Type E1 Deck-to-Panel Embeds (`4.20 kips`, `<= 8' oc`) | `147` embeds across 63 panels | `>= max(ceil(V/4.2), spacing, 2)` | All 63 panels pass | **PASS** |
| Overturning (`0.6D + 0.6W`) & Type T1 Tie-Downs | `8` panels tied (`E201–E204, N112, N201, S01, W01`) | Untied `M_ot/M_res <= 1.00` | Max untied `N204 = 0.9849`; max tied `39.15%` | **PASS** |
| **Total Installed Lateral Package Cost** | **`$203,320.93`** (`$139,284` deck + `$17,241.93` chords + `$27,195` E1 + `$19,600` T1) | `<= $310,000` (`OBD 4.7`) | **`34.4%` under budget** | **PASS** |

- **Governing Wall Line Shear Reactions (ASD, Table 2)**: `S`: `W07` (`34.31 kips`), `E`: `W04` (`22.05 kips`), `N1`: `W06` (`11.18 kips`), `W`: `W01` (`48.30 kips`), `N2`: `W04` (`17.36 kips`), `E2`: `W01` (`44.80 kips`).