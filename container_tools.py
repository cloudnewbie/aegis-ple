# Copyright 2026 AEGIS-PLE Contributors
# SPDX-License-Identifier: Apache-2.0

"""Task-container reconnaissance, binary file inspection, deliverable tracking, and multimodal CAD/PDF rendering."""

from __future__ import annotations

import base64
import json
import posixpath
import shlex
from typing import Any

import taskbridge

IMAGE_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)

RECON_SCRIPT = r"""
import os, sys, shutil, importlib.util

roots = []
for r in [os.getcwd(), "/app", "/filesystem"]:
    rp = os.path.abspath(r)
    if os.path.isdir(rp) and rp not in roots:
        roots.append(rp)

print("=== WORKSPACE FILES ===")
shown = 0
skip_dirs = {".git", "__pycache__", "node_modules", ".venv", "venv", ".cache", ".apps_data", ".helpers_cache"}
for root in roots:
    print(f"[{root}]")
    for cur, dirs, files in os.walk(root):
        rel_cur = os.path.relpath(cur, root)
        depth = 0 if rel_cur == "." else rel_cur.count(os.sep) + 1
        dirs[:] = sorted([d for d in dirs if d not in skip_dirs and not d.startswith(".ple")])
        if depth > 4:
            dirs[:] = []
            continue
        for f in sorted(files):
            if f.startswith("."):
                continue
            fp = os.path.join(cur, f)
            try:
                sz = os.path.getsize(fp)
            except OSError:
                sz = -1
            rel = os.path.relpath(fp, root)
            print(f"  {rel} ({sz} B)")
            shown += 1
            if shown >= 180:
                print("  ... [additional files omitted; use bash `find` for full list]")
                break
        if shown >= 180:
            break
    if shown >= 180:
        break

pkgs = [
    "numpy", "scipy", "pandas", "openpyxl", "docx", "pptx", "reportlab",
    "pypdf", "pdfplumber", "fitz", "pdf2image", "PIL", "matplotlib",
    "ifcopenshell", "ezdxf", "shapely", "networkx", "sympy", "pulp", "cv2",
]
avail_pkgs = [p for p in pkgs if importlib.util.find_spec(p) is not None]
bins = ["python3", "pdftoppm", "pdftotext", "libreoffice", "soffice", "tesseract", "zip", "unzip", "sqlite3", "jq"]
avail_bins = [b for b in bins if shutil.which(b) is not None]
print("=== INSTALLED PYTHON LIBS ===")
print(", ".join(avail_pkgs) if avail_pkgs else "(standard library only)")
print("=== INSTALLED CLI TOOLS ===")
print(", ".join(avail_bins))
"""

SNAPSHOT_SCRIPT = r"""
import os, json

roots = []
for r in [os.getcwd(), "/app", "/filesystem"]:
    rp = os.path.abspath(r)
    if os.path.isdir(rp) and rp not in roots:
        roots.append(rp)

skip_dirs = {".git", "__pycache__", "node_modules", ".venv", "venv", ".cache"}
snap = {}
for root in roots:
    for cur, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip_dirs and not d.startswith("_aegis")]
        if cur.startswith("/tmp"):
            continue
        for f in files:
            fp = os.path.join(cur, f)
            try:
                st = os.lstat(fp)
                snap[fp] = [round(st.st_mtime, 3), st.st_size]
            except OSError:
                pass
print(json.dumps(snap))
"""

BINARY_SUMMARY_SCRIPT = r"""
import sys, os, zipfile

path = sys.argv[1]
ext = os.path.splitext(path)[1].lower()
sz = os.path.getsize(path)
print(f"Binary/Structured File Summary: {path} ({sz} bytes, ext={ext})")

try:
    if ext == ".zip" or (zipfile.is_zipfile(path) and ext not in (".xlsx", ".docx", ".pptx")):
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            print(f"ZIP archive with {len(infos)} entries:")
            for info in infos[:80]:
                print(f"  {info.filename} ({info.file_size} B)")
    elif ext == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        print(f"Excel workbook sheets ({len(wb.sheetnames)}): {wb.sheetnames}")
        for name in wb.sheetnames[:12]:
            ws = wb[name]
            print(f"  [Sheet: {name}] rows~{ws.max_row}, cols~{ws.max_column}")
            for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                if r_idx >= 5:
                    break
                vals = [str(v)[:40] if v is not None else "" for v in list(row)[:12]]
                if any(vals):
                    print(f"    row {r_idx+1}: {vals}")
        wb.close()
    elif ext == ".docx":
        import docx
        doc = docx.Document(path)
        paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        print(f"Word document: {len(paras)} non-empty paragraphs, {len(doc.tables)} tables")
        for i, p in enumerate(paras[:25]):
            print(f"  P{i+1}: {p[:160]}")
        for t_i, tbl in enumerate(doc.tables[:8]):
            r0 = [c.text.strip().replace("\n", " ")[:35] for c in tbl.rows[0].cells[:10]] if tbl.rows else []
            print(f"  Table {t_i+1}: {len(tbl.rows)} rows x {len(tbl.columns)} cols | header={r0}")
    elif ext == ".pdf":
        try:
            import fitz
            doc = fitz.open(path)
            print(f"PDF document: {len(doc)} pages (use `view_image` with page=1..{len(doc)} to inspect drawings/layouts visually)")
            for i in range(min(3, len(doc))):
                txt = doc[i].get_text("text").strip().replace("\n", " ")
                print(f"  Page {i+1} text preview ({len(txt)} chars): {txt[:300]}")
        except ImportError:
            import pypdf
            reader = pypdf.PdfReader(path)
            print(f"PDF document: {len(reader.pages)} pages (use `view_image` with page=1..{len(reader.pages)} to inspect visually)")
            for i in range(min(3, len(reader.pages))):
                txt = (reader.pages[i].extract_text() or "").strip().replace("\n", " ")
                print(f"  Page {i+1} text preview ({len(txt)} chars): {txt[:300]}")
    else:
        print("Use `bash` with python3 or appropriate tools ( or `view_image` for images/PDFs ) to inspect full contents.")
except Exception as exc:
    print(f"(Structured preview fallback note: {type(exc).__name__}: {exc}; inspect further via `bash`.)")
"""

RENDER_IMAGE_SCRIPT = r"""
import sys, os, json, subprocess, tempfile

src = sys.argv[1]
page = max(1, int(sys.argv[2]))
crop_json = sys.argv[3]
max_dim = max(512, int(sys.argv[4]))
out_png = sys.argv[5]

if not os.path.isfile(src):
    print(json.dumps({"ok": False, "error": f"file not found: {src}"}))
    sys.exit(0)

ext = os.path.splitext(src)[1].lower()
crop = json.loads(crop_json) if crop_json and crop_json != "null" else None
tmp_img = None
total_pages = 1

try:
    if ext == ".pdf":
        rendered = False
        try:
            import fitz
            doc = fitz.open(src)
            total_pages = len(doc)
            if page > total_pages:
                print(json.dumps({"ok": False, "error": f"PDF has {total_pages} page(s); requested page {page}"}))
                sys.exit(0)
            pg = doc[page - 1]
            dpi = 220 if crop else 150
            pix = pg.get_pixmap(dpi=dpi, alpha=False)
            tmp_img = out_png + ".raw.png"
            pix.save(tmp_img)
            rendered = True
        except ImportError:
            pass
        if not rendered:
            try:
                import pypdfium2 as pdfium
                pdf = pdfium.PdfDocument(src)
                total_pages = len(pdf)
                if page > total_pages:
                    print(json.dumps({"ok": False, "error": f"PDF has {total_pages} page(s); requested page {page}"}))
                    sys.exit(0)
                scale = 3.0 if crop else 2.0
                bitmap = pdf[page - 1].render(scale=scale)
                pil_img = bitmap.to_pil()
                tmp_img = out_png + ".raw.png"
                pil_img.save(tmp_img)
                rendered = True
            except ImportError:
                pass
        if not rendered:
            dpi = "220" if crop else "150"
            prefix = out_png + ".ppm"
            r = subprocess.run(
                ["pdftoppm", "-png", "-r", dpi, "-f", str(page), "-l", str(page), "-singlefile", src, prefix],
                capture_output=True, text=True
            )
            cand = prefix + ".png"
            if r.returncode == 0 and os.path.isfile(cand):
                tmp_img = cand
                rendered = True
            else:
                print(json.dumps({"ok": False, "error": f"Could not render PDF (no PyMuPDF/pypdfium2/pdftoppm): {r.stderr[:200]}"}))
                sys.exit(0)
    elif ext == ".dxf":
        try:
            import ezdxf
            from ezdxf.addons.drawing import RenderContext, Frontend
            from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
            import matplotlib.pyplot as plt
            doc = ezdxf.readfile(src)
            msp = doc.modelspace()
            fig = plt.figure(figsize=(14, 10), dpi=180)
            ax = fig.add_axes([0, 0, 1, 1])
            ctx = RenderContext(doc)
            out_backend = MatplotlibBackend(ax)
            Frontend(ctx, out_backend).draw_layout(msp, finalize=True)
            tmp_img = out_png + ".raw.png"
            fig.savefig(tmp_img, dpi=180)
            plt.close(fig)
        except Exception as exc:
            print(json.dumps({"ok": False, "error": f"DXF render failed ({exc}); inspect entities via python3 ezdxf"}))
            sys.exit(0)
    else:
        tmp_img = src

    try:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = 250_000_000
        with Image.open(tmp_img) as im:
            im = im.convert("RGB")
            orig_w, orig_h = im.size
            crop_note = "full"
            if crop and isinstance(crop, list) and len(crop) == 4:
                x0, y0, x1, y1 = [max(0.0, min(100.0, float(v))) for v in crop]
                if x1 > x0 + 0.5 and y1 > y0 + 0.5:
                    box = (
                        int(orig_w * x0 / 100.0),
                        int(orig_h * y0 / 100.0),
                        int(orig_w * x1 / 100.0),
                        int(orig_h * y1 / 100.0),
                    )
                    im = im.crop(box)
                    crop_note = f"crop=[{x0:.1f},{y0:.1f},{x1:.1f},{y1:.1f}]%"
            w, h = im.size
            if max(w, h) > max_dim:
                scale = max_dim / float(max(w, h))
                im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
            im.save(out_png, format="PNG", optimize=True)
            fw, fh = im.size
        if tmp_img != src and tmp_img and os.path.isfile(tmp_img):
            os.remove(tmp_img)
        print(json.dumps({
            "ok": True,
            "orig_size": [orig_w, orig_h],
            "final_size": [fw, fh],
            "page": page,
            "total_pages": total_pages,
            "view": crop_note,
            "bytes": os.path.getsize(out_png),
        }))
    except ImportError:
        # PIL unavailable: return raw PNG/JPEG if small enough
        if tmp_img != out_png:
            import shutil
            shutil.copyfile(tmp_img, out_png)
        if tmp_img != src and tmp_img and os.path.isfile(tmp_img):
            os.remove(tmp_img)
        print(json.dumps({
            "ok": True,
            "orig_size": [0, 0],
            "final_size": [0, 0],
            "page": page,
            "total_pages": total_pages,
            "view": "raw (PIL not installed)",
            "bytes": os.path.getsize(out_png),
        }))
except Exception as exc:
    print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
"""


def resolve_container_path(workdir: str, path: str) -> str:
  """Resolves `path` against `workdir` as a normalized POSIX path."""
  raw = path if path.startswith("/") else posixpath.join(workdir, path)
  return posixpath.normpath(raw)


def detect_image_mime(data: bytes) -> str | None:
  """Detects standard web image MIME types from magic bytes."""
  for magic, mime in IMAGE_MAGIC:
    if data.startswith(magic):
      return mime
  if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
    return "image/webp"
  return None


async def run_preflight_recon(session: taskbridge.Session) -> str:
  """Runs a fast 1-shot workspace and library reconnaissance inside the container."""
  cmd = f"python3 - <<'__AEGIS_RECON__'\n{RECON_SCRIPT}\n__AEGIS_RECON__"
  try:
    res = await session.exec(cmd, timeout_sec=25)
    if res.get("exit_code") == 0 and res.get("output"):
      return res["output"].strip()[:14000]
  except (taskbridge.TaskError, taskbridge.Cancelled):
    raise
  except Exception:
    pass
  return ""


async def capture_workspace_snapshot(
    session: taskbridge.Session,
) -> dict[str, list[Any]]:
  """Captures `{filepath: [mtime, size]}` across `/app`, `/filesystem`, and `workdir`."""
  cmd = f"python3 - <<'__AEGIS_SNAP__'\n{SNAPSHOT_SCRIPT}\n__AEGIS_SNAP__"
  try:
    res = await session.exec(cmd, timeout_sec=20)
    if res.get("exit_code") == 0 and res.get("output"):
      lines = [ln.strip() for ln in res["output"].splitlines() if ln.strip()]
      if lines:
        parsed = json.loads(lines[-1])
        if isinstance(parsed, dict):
          return parsed
  except (taskbridge.TaskError, taskbridge.Cancelled):
    raise
  except Exception:
    pass
  return {}


def diff_snapshots(
    before: dict[str, list[Any]], after: dict[str, list[Any]]
) -> list[str]:
  """Returns sorted list of files created or modified between `before` and `after`."""
  changed = []
  for path, meta in after.items():
    if "/.helpers_cache/" in path or "/__pycache__/" in path:
      continue
    prev = before.get(path)
    if prev is None or prev != meta:
      changed.append(path)
  return sorted(changed)


async def summarize_binary_file(
    session: taskbridge.Session, full_path: str
) -> str:
  """Extracts a rich structural summary of `.zip`, `.xlsx`, `.docx`, or `.pdf` files."""
  qpath = shlex.quote(full_path)
  cmd = (
      f"python3 - {qpath} <<'__AEGIS_BIN__'\n"
      f"{BINARY_SUMMARY_SCRIPT}\n"
      "__AEGIS_BIN__"
  )
  try:
    res = await session.exec(cmd, timeout_sec=30)
    out = (res.get("output") or "").strip()
    if out:
      return out[:20000]
  except (taskbridge.TaskError, taskbridge.Cancelled):
    raise
  except Exception:
    pass
  return f"{full_path} is a binary file; inspect it with `bash` or `view_image`."


async def render_visual_view(
    session: taskbridge.Session,
    full_path: str,
    page: int = 1,
    crop: list[float] | None = None,
    max_dim: int = 1800,
) -> tuple[str | None, str]:
  """Renders an image, PDF page, or DXF layout (with optional zoom crop) to a base64 data URL.

  Returns:
    `(data_url_or_None, status_description)`
  """
  out_png = f"/tmp/_aegis_view_{abs(hash((full_path, page, str(crop)))) % 1000000}.png"
  crop_arg = json.dumps(crop) if crop else "null"
  cmd = (
      f"python3 - {shlex.quote(full_path)} {int(max(1, page))} "
      f"{shlex.quote(crop_arg)} {int(max_dim)} {shlex.quote(out_png)} "
      f"<<'__AEGIS_IMG__'\n{RENDER_IMAGE_SCRIPT}\n__AEGIS_IMG__"
  )
  res = await session.exec(cmd, timeout_sec=60)
  raw_out = (res.get("output") or "").strip()
  lines = [ln.strip() for ln in raw_out.splitlines() if ln.strip()]
  info: dict[str, Any] = {}
  if lines:
    try:
      info = json.loads(lines[-1])
    except ValueError:
      info = {"ok": False, "error": raw_out[:300]}
  if not info.get("ok"):
    return None, f"error rendering {full_path}: {info.get('error') or raw_out[:300]}"

  try:
    img_bytes = await session.read_file(out_png)
  finally:
    try:
      await session.exec(f"rm -f {shlex.quote(out_png)}", timeout_sec=10)
    except Exception:
      pass

  if len(img_bytes) > 6_000_000:
    return (
        None,
        f"rendered image for {full_path} is {len(img_bytes)} bytes (>6 MB); retry with a tighter `crop` box",
    )
  mime = detect_image_mime(img_bytes) or "image/png"
  b64 = base64.b64encode(img_bytes).decode("ascii")
  desc = (
      f"Visual view of {full_path} (page {info.get('page', 1)}/{info.get('total_pages', 1)}, "
      f"{info.get('view', 'full')}, orig={info.get('orig_size')}, rendered={info.get('final_size')}, "
      f"{len(img_bytes)} bytes)"
  )
  return f"data:{mime};base64,{b64}", desc
