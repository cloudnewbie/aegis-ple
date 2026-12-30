# Engineering Deliverable Summary — DC-2 Helena Data Centre (Building A) Roof Deck Design

## 1. Deliverable Packaged on Disk

- **Final Archive:** `/filesystem/final_batch4__structural_task7_roof_deck_design__blind/output/submission.zip` (`38,185 bytes`, atomically written and independently re-verified directly from disk).
- **Files at Archive Root:**
  1. `deck_design.xlsx` — exact 6-sheet schema matching `templates/deck_design_TEMPLATE.xlsx` (`Zones`, `DesignBasis`, `Drifts`, `CalcSummary`, `Diaphragm`, `BOM`), zero formula/NaN errors.
  2. `roof_deck_plan.dxf` — feet, project grid coordinates (`x = 0..240 ft` Grids 1→9, `y = 0..180 ft` Grids A→G, origin 1-A), 14 closed `LWPOLYLINE` rectangles on `S-DECK-ZONE`, one `TEXT` label per zone strictly inside its rectangle on `S-DECK-TEXT`, framing on `S-FRAMING`, framed openings (`RO-1`, `RO-2`, `RO-3`) on `S-OPENING`, plus updated accurate `S-NOTES` schedule and visually verified via rendered plan inspection.
  3. `constraint_register.xlsx` — sheet `Register` (`109 rows <= 150`), exact 4-column schema (`document`, `clause`, `value`, `applies_to`), strictly 1 governing document per row, $\le 3$ clauses/tables per row, $\le 8$ numbers across every entire row ($\le 6$ in `value`), zero superseded/archived citations, and 100% verbatim-audited against raw governing project and library sources.
  4. `design_basis.md` — complete narrative documenting conflict resolution, gravity/snow/uplift/seismic bases, 2D in-plane diaphragm FEA and `semi-rigid` classification, zoning decisions, `CP-RD-2026` cost breakdown, and OSHA opening/erection safety compliance.

---

## 2. Resolution of All QA/QC Audit Findings

1. **Exact `NORDECK B-36` Diaphragm Capacities & Stiffnesses (`Clause 5.2`, `Tables 5-0..5-3`, `EOR Cl. 10.1` $\phi_d = 0.70$):** Replaced all previous approximations with exact tabulated/formula values (`Z1`: `18 ga, 36/9, SCREW-10, ns=4` $\Rightarrow S_n = 1{,}485\text{ plf}$, $\phi_d S_n = 1{,}039.5\text{ plf}$, $G' = 37.8\text{ kip/in}$; `Z2`: `22 ga, 36/9, BP, ns=5` $\Rightarrow S_n = 800\text{ plf}$, $\phi_d S_n = 560.0\text{ plf}$, $G' = 19.2\text{ kip/in}$; `Z3`: `18 ga, 36/7, SCREW-10, ns=3` $\Rightarrow S_n = 1{,}061\text{ plf}$, $\phi_d S_n = 742.7\text{ plf}$, $G' = 26.8\text{ kip/in}$). Every cell across all zones passes diaphragm shear in `S05–S10` across all four torsional couple discretizations (`plan_polar`, `plan_dir_only`, `walls_parallel`, `walls_all4`).
2. **Hard In-Plane Deflection Limit (`EOR-DC-RD-01 Rev 2 Cl. 9.2 = 1.60 in`):** Corrected from `L/360` to `1.60 in` across `constraint_register.xlsx`, `design_basis.md`, and `roof_deck_plan.dxf`. Re-designed zoning satisfies $\delta_{\text{MDD}} \le 1.60\text{ in}$ with margin across all four torsional models and all four MDD definitions (standard `1.392 in`, max `1.399 in`; conservative absolute-minus-ADVE `1.543 in <= 1.60 in`).
3. **`CalcSummary` and `Diaphragm` Full Re-Computation:** All zone shear/gravity/uplift capacities, demands, and `governing_scenario` declarations (`Z1 = S08`, `Z2 = S04`, `Z3 = S02`) and all `Diaphragm` lateral results (`S05, S06, S07, S08, S10`) are computed directly from exact `NORDECK B-36` properties and verified to match across all torsional models.
4. **`constraint_register.xlsx` Ground-Up Verbatim Rebuild:** Eliminated every fabricated number (`Qf = 620 lb`, `Kg = 10.5 kip/in`, wrong `CP-RD-2026` rates), wrong clause citation, wrong `1926.754(e)(3)` summary, and $>8$-number row; added all governing clauses (`EOR Cl. 10.1`, `Cl. 9.2 = 1.60 in`, `Cl. 1.5` AHJ thermal exclusion, `Cl. 9.3` `0.015 h` drift, `NORDECK Cl. 5.2 / Tables 5-1, 5-3, 6-1, 6-2`, `CP-RD-2026 Rates / Indirects / Notes`, `29 CFR 1926.754(e)(2)/(3)/(5)` & `1910.28(b)(13)/1910.29(e)`).
5. **`roof_deck_plan.dxf` & `design_basis.md` Synchronization:** Updated all schedule notes, capacities, stiffnesses, deflections, and exact `CP-RD-2026` unit/indirect rates (`$218,488.52` total installed cost).

---

## 3. Governing Standards, Document Precedence & Design Basis

- **Precedence (`T-118`, `OBD-DC2-A Rev A`, `Model Note Rev C`):** `EOR-DC-RD-01 Rev 2` supersedes Rev 1; `DC2-A-STR Rev C` IFC model (`1 ft = 304.8 mm`) governs roof geometry (`RO-1`, `RO-2`, `RO-3`, `MEP-PH-1`, relocated `SCR-N` at $y = 163.67\text{–}164.33\text{ ft}$, `SCR-E` at $x = 215.67\text{–}216.33\text{ ft}$, `PARAPET-NORTH` inside face at $y = 179.33\text{ ft}$, `RTU-1..12`); `SNOW-2026-014` ($p_g = 63\text{ psf}$ RC II basis) governs over Canyon Ferry CSV; `USGS ASCE 7-22` (RC III, Site Class D) supersedes 2019 preliminary JSON; `Deck Stock Availability 2026-07` + `OBD Sec. 5` (9-week limit) excludes 16 ga (14 weeks); `UFC 3-301-01` (via `UFC 1-200-01`) sets $L_o = 20\text{ psf}$ and obstruction snow buildup; thermal forces excluded by AHJ agreement.
- **Design Basis (`DesignBasis` Sheet):** `PG_PSF = 63.0`, `CE = 0.90`, `CT = 1.0`, `IS = 1.10`, `PF_PSF = 43.66`, `GAMMA_PCF = 22.19`, `LR_PSF = 20.0`, `QH_PSF = 29.93`, `A_ZONE_FT = 12.8`, `SDS = 0.44`, `IE = 1.25`, `R = 3.25`, `W_SEISMIC_PSF = 26.73`, `FPX_KIP = 195.43`, `WIND_X_KIP = 118.0`, `WIND_Y_KIP = 152.0`, `DIAPHRAGM_CLASS = semi-rigid`.
- **Reported Snow Drifts (`Drifts` Sheet):**
  - `MEP-PH-1` face `W`: `104.28 psf`, band `60.00 ft` to `41.20 ft`
  - `SCR-N` face `S`: `89.46 psf`, band `163.67 ft` to `147.54 ft`
  - `PARAPET` face `N`: `34.01 psf`, band `179.33 ft` to `167.07 ft`
  - `RTU-1` face `E`: `98.17 psf`, band `36.00 ft` to `53.70 ft`

---

## 4. Key Verified Numerical Results & Constraint Margins

### Zone Summary (`Zones` & `CalcSummary` Sheets — 42,192 sf Net Area)

| Zone | Deck Specification | Area (sf) | Rects | Gov. Scenario | Shear Demand / Cap (plf) | Gravity Demand / Cap (psf) | Uplift Demand / Cap (psf) | Max DCR |
|---|---|---:|---:|:---:|---:|---:|---:|---:|
| **`Z1`** | `18 ga, 36/9, SCREW-10, ns=4` | 6,696 | 3 | **`S08`** | 966.7 / 1,039.5 | 160.94 / 177.0 | 94.90 / 119.75 | `0.930` |
| **`Z2`** | `22 ga, 36/9, BP, ns=5` | 14,976 | 4 | **`S04`** | 509.3 / 560.0 | 103.51 / 106.0 | 68.74 / 74.50 | `0.976` |
| **`Z3`** | `18 ga, 36/7, SCREW-10, ns=3` | 20,520 | 7 | **`S02`** | 636.4 / 742.7 | 160.94 / 177.0 | 67.93 / 93.14 | `0.909` |

### Lateral Diaphragm Analysis (`Diaphragm` Sheet — All Hard Limits Satisfied)

| Scenario | Dir | Max Shear (plf) | Max Defl. (in) | Limit (in) | MDD / ADVE | Class | Chord Force (kip) | Limit (kip) | Collector Force (kip) | Limit (kip) |
|---|:---:|---:|---:|---:|---:|:---:|---:|---:|---:|---:|
| `S05` | X | 354.4 | 0.509 | 1.60 | 0.46 | `semi-rigid` | 10.70 | 38.0 | 14.86 | 58.0 |
| `S06` | Y | 697.1 | 1.084 | 1.60 | 1.04 | `semi-rigid` | 24.21 | 38.0 | 17.09 | 58.0 |
| `S07` | X | 578.0 | 0.815 | 1.60 | 0.46 | `semi-rigid` | 17.98 | 38.0 | 28.58 | 58.0 |
| `S08` | Y | 966.7 | 1.392 | 1.60 | 1.04 | `semi-rigid` | 31.76 | 38.0 | 21.99 | 58.0 |
| `S10` | X | 578.0 | 0.815 | 1.60 | 0.46 | `semi-rigid` | 17.98 | 38.0 | 57.15 | 58.0 |

- **Additional Hard Constraint Margins:** Constructability: `2` gages ($\le 2$), `3` attachment patterns ($\le 3$), `3` zones ($\le 12$), `14` rectangles ($\le 14$), all on `6 ft` module; Perimeter/opening attachment: all boundary/opening zones $\ge 36/7$ and $n_s \ge 3$; `BP` used only on `22 ga` (`NORDECK Cl. 5.8`); Gravity deflection $\le 0.167\text{ in} \ll L/240 = 0.300\text{ in}$; Bearing reaction $\le 621 / 1{,}180\text{ lb/ft}$ (`22 ga`) and $\le 966 / 2{,}310\text{ lb/ft}$ (`18 ga`); Regularization load fraction $= 0.034\% \ll 2.0\%$.
- **Bill of Materials & Installed Cost (`CP-RD-2026`):** `27,216 sf` 18 ga (`$120,294.72`) + `14,976 sf` 22 ga (`$45,676.80`) + `18,816` `HX-12` support fasteners (`$25,401.60`) + `9,068` sidelap connectors (`4,908 SCREW-10 = $5,644.20` + `4,160 BP = $1,331.20`) + indirects (`3 zones = $2,700`, `14 rects = $3,640`, `2 gages = $9,600`, `3 patterns = $4,200`) = **`$218,488.52`**.