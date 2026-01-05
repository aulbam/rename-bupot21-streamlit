import io
import re
import zipfile
import streamlit as st
from PyPDF2 import PdfReader


# -----------------------------
# Helpers
# -----------------------------
def normalize_spaces(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def clean_name(raw_name: str) -> str:
    """
    Normalisasi nama:
    - buang karakter aneh
    - title case
    - kalau > 3 kata: 3 kata pertama + inisial sisanya
    """
    name = re.sub(r"[^A-Za-z0-9\s]", " ", raw_name)
    name = normalize_spaces(name).title()

    parts = name.split()
    if len(parts) > 3:
        first_three = parts[:3]
        initials = [p[0] for p in parts[3:] if p]
        name = " ".join(first_three + initials)

    return name


def make_safe_filename(filename: str) -> str:
    """
    Aman untuk file name: spasi -> underscore, buang karakter ilegal.
    """
    filename = filename.strip().replace(" ", "_")
    filename = re.sub(r"[^A-Za-z0-9_\-\.]", "", filename)
    return filename


def extract_text_from_pdf_bytes(pdf_bytes: bytes, max_pages: int = 80) -> str:
    """
    Extract text dari PDF (text-based).
    """
    reader = PdfReader(io.BytesIO(pdf_bytes))
    out = []
    for i, page in enumerate(reader.pages):
        if i >= max_pages:
            break
        t = page.extract_text()
        if t:
            out.append(t)
    return "\n".join(out)


# -----------------------------
# Field extraction
# -----------------------------
def extract_name(text: str):
    """
    Ambil Nama (toleran).
    """
    compact = text.replace("\r", "\n")

    # Pola spesifik "A.2 Nama : ..."
    m = re.search(
        r"A\.?\s*2\s*(Nama|NAMA)\s*[:\-]?\s*([^\n\r]+)",
        compact,
        flags=re.IGNORECASE
    )
    if m:
        return m.group(2).strip()

    # Pola umum "Nama : ...."
    m = re.search(r"\b(Nama|NAMA)\s*[:\-]\s*([^\n\r]+)", compact, flags=re.IGNORECASE)
    if m:
        return m.group(2).strip()

    # Nama pindah baris
    m = re.search(r"\b(Nama|NAMA)\s*[:\-]?\s*\n\s*([^\n\r]+)", compact, flags=re.IGNORECASE)
    if m:
        return m.group(2).strip()

    return None


def extract_bupot_9chars_under_anchor(text: str, lookahead_lines: int = 3):
    """
    Fokus: cari baris "NOMOR BUKTI PEMOTONGAN",
    lalu ambil token 9 karakter di baris bawahnya (atau 1-3 baris setelahnya sebagai fallback).

    Return:
      (bupot9, debug_info)
    """
    # Normalisasi newline
    compact = text.replace("\r", "\n")

    # Pecah per baris dan juga siapkan versi upper untuk matching anchor
    lines = compact.split("\n")
    lines_upper = [ln.upper() for ln in lines]

    anchor = "NOMOR BUKTI PEMOTONGAN"

    # Cari semua indeks baris yang mengandung anchor
    anchor_idxs = [i for i, ln in enumerate(lines_upper) if anchor in ln]

    debug_info = {
        "anchor_found": bool(anchor_idxs),
        "anchor_idxs": anchor_idxs[:20],
        "candidate_lines": [],
        "candidates_found": [],
        "chosen": None,
        "why": ""
    }

    if not anchor_idxs:
        debug_info["why"] = "Anchor 'NOMOR BUKTI PEMOTONGAN' tidak ditemukan di teks"
        return None, debug_info

    # Untuk setiap anchor, cek baris-baris sesudahnya
    token_pat = re.compile(r"\b[A-Z0-9]{9}\b")

    for idx in anchor_idxs:
        for step in range(1, lookahead_lines + 1):
            j = idx + step
            if j >= len(lines_upper):
                continue

            candidate_line_raw = lines[j].strip()
            candidate_line = lines_upper[j].strip()

            if not candidate_line:
                continue

            debug_info["candidate_lines"].append((idx, j, candidate_line_raw))

            hits = token_pat.findall(candidate_line)
            for h in hits:
                debug_info["candidates_found"].append((h, idx, j, candidate_line_raw))

            # Kalau nemu di baris terdekat, langsung pilih (prioritas step paling kecil)
            if hits:
                debug_info["chosen"] = hits[0]
                debug_info["why"] = f"Ditemukan token 9-char di baris +{step} setelah anchor (line {j+1})"
                return hits[0], debug_info

    # Kalau tidak ketemu token 9-char di baris bawah anchor
    debug_info["why"] = f"Anchor ditemukan, tapi tidak ada token 9-char pada {lookahead_lines} baris setelah anchor"
    return None, debug_info


def extract_fields(text: str, lookahead_lines: int, debug: bool):
    """
    Return: (safe_name, bupot9, reason, dbg)
    """
    if not text or not text.strip():
        return None, None, "Teks kosong (kemungkinan PDF scan/gambar atau text extraction gagal)", {"why": "empty_text"}

    raw_name = extract_name(text)
    if not raw_name:
        return None, None, "Tidak menemukan field Nama", {"why": "name_not_found"}

    safe_name = clean_name(raw_name)

    bupot9, dbg = extract_bupot_9chars_under_anchor(text, lookahead_lines=lookahead_lines)
    if not bupot9:
        return safe_name, None, "Tidak menemukan No. Bukti 9 karakter tepat di bawah 'NOMOR BUKTI PEMOTONGAN'", dbg

    return safe_name, bupot9, None, dbg


def process_uploaded_pdf(uploaded_file, lookahead_lines: int, debug: bool):
    pdf_bytes = uploaded_file.read()

    try:
        text = extract_text_from_pdf_bytes(pdf_bytes)
    except Exception as e:
        return {
            "file_asli": uploaded_file.name,
            "status": "SKIP",
            "nama_baru": "",
            "reason": f"Error baca PDF: {e}",
            "snippet": "",
            "dbg": {}
        }

    snippet = text[:3000] if text else ""

    name, bupot9, reason, dbg = extract_fields(text, lookahead_lines, debug)

    if reason:
        return {
            "file_asli": uploaded_file.name,
            "status": "SKIP",
            "nama_baru": "",
            "reason": reason,
            "snippet": snippet,
            "dbg": dbg
        }

    new_name = make_safe_filename(f"{name}_{bupot9}.pdf")

    return {
        "file_asli": uploaded_file.name,
        "status": "OK",
        "nama_baru": new_name,
        "reason": "",
        "snippet": snippet,
        "dbg": dbg,
        "pdf_bytes": pdf_bytes
    }


# -----------------------------
# UI
# -----------------------------
st.set_page_config(page_title="Rename Bupot 21 (Online)", layout="wide")
#st.title("📄 Rename Bupot 21 (Online)")
st.title("📄 Rename Bupot PPh Pasal 21 (Maul Punya)")
#st.caption("Rename jadi Nama_NoBupot.pdf (No Bupot 9 karakter tepat di bawah 'NOMOR BUKTI PEMOTONGAN').")
st.caption("Rename jadi Nama_NoBupot.pdf")

with st.sidebar:
    st.header("⚙️ Pengaturan")
    debug = st.checkbox("🔎 Debug (lihat baris kandidat & alasan gagal)", value=True)
    lookahead_lines = st.number_input(
        "Cek berapa baris di bawah anchor?",
        min_value=1,
        max_value=10,
        value=3,
        help="Default 3: cek baris 1-3 setelah 'NOMOR BUKTI PEMOTONGAN'. Kalau PDF kamu punya 1 baris kosong, naikkan jadi 4-5."
    )

uploaded_files = st.file_uploader(
    "Upload PDF (bisa banyak sekaligus)",
    type=["pdf"],
    accept_multiple_files=True
)

if not uploaded_files:
    st.info("Silakan upload PDF BP21 terlebih dahulu.")
    st.stop()

do_process = st.button("🚀 Proses Rename", type="primary")

if do_process:
    results = []
    renamed_count = 0
    skipped_count = 0

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in uploaded_files:
            res = process_uploaded_pdf(f, lookahead_lines=lookahead_lines, debug=debug)

            results.append({
                "file_asli": res["file_asli"],
                "status": res["status"],
                "nama_baru": res["nama_baru"],
                "alasan": res["reason"]
            })

            if res["status"] == "OK":
                renamed_count += 1
                zf.writestr(res["nama_baru"], res["pdf_bytes"])
            else:
                skipped_count += 1

            if debug:
                with st.expander(f"Debug: {res['file_asli']} ({res['status']})"):
                    if res["status"] == "OK":
                        st.success(f"OK → {res['nama_baru']}")
                    else:
                        st.error(res["reason"])

                    dbg = res.get("dbg", {}) or {}
                    st.write("**Info Anchor:**")
                    st.write(f"- Anchor ditemukan: {dbg.get('anchor_found')}")
                    st.write(f"- Anchor index (maks 20): {dbg.get('anchor_idxs')}")
                    st.write(f"- Alasan: {dbg.get('why')}")

                    cand_lines = dbg.get("candidate_lines", [])
                    if cand_lines:
                        st.write("**Baris kandidat yang dicek (anchor_idx, line_idx, isi):**")
                        for aidx, lidx, line_raw in cand_lines[:30]:
                            st.code(f"[anchor line {aidx+1}] -> [line {lidx+1}] {line_raw}")

                    cands = dbg.get("candidates_found", [])
                    if cands:
                        st.write("**Token 9-char yang ditemukan:**")
                        for tok, aidx, lidx, line_raw in cands[:30]:
                            st.write(f"- {tok} (anchor line {aidx+1} → line {lidx+1}) :: {line_raw}")

                    st.write("**Cuplikan teks awal:**")
                    st.text(res.get("snippet", "") or "(Tidak ada teks yang bisa dipreview)")

    zip_buffer.seek(0)

    st.subheader("✅ Ringkasan")
    st.write(f"Berhasil rename: **{renamed_count}** | SKIP: **{skipped_count}**")

    st.subheader("📋 Detail hasil")
    st.dataframe(results, use_container_width=True)

    st.download_button(
        label="⬇️ Download hasil (ZIP)",
        data=zip_buffer,
        file_name="renamed_bupot21.zip",
        mime="application/zip"
    )
