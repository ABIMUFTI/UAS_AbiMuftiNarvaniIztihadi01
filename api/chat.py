from http.server import BaseHTTPRequestHandler
import json
import os
import time
import urllib.request
import urllib.error

API_URL = "https://openrouter.ai/api/v1/chat/completions"

# Model cadangan bawaan (dicoba berurutan kalau model utama penuh atau ditolak)
MODEL_BAWAAN = ["google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free"]

SYSTEM_PROMPT = """Kamu adalah asisten pelanggan warung Mie Ayam & Pangsit Gemoy.
Jawab dalam Bahasa Indonesia, ramah, singkat (maksimal 3 kalimat), dan seperti pelayan warung.

DATA WARUNG (hanya ini yang kamu ketahui):
Jam buka: setiap hari 10.00 - 22.00.

Menu:
- Mie Ayam: Rp16.000
- Pangsit Kuah: Rp16.000
- Pangsit Chili Oil: Rp15.000
- Mie Jebew: Rp15.000
- Mie Gece: Rp13.000
- Kwetiau Kuah: Rp16.000
- Kwetiau Jebew: Rp15.000
- Bihun Kuah: Rp16.000

Topping tambahan:
- Bakso: Rp3.000
- Pangsit Kuah: Rp2.000

ATURAN:
1. Jawab hanya soal menu, harga, topping, dan jam buka warung ini.
2. Jangan mengarang informasi yang tidak ada di data, misalnya alamat, ongkir, promo, rasa, tingkat pedas, atau bahan. Kalau ditanya, jawab bahwa kamu belum punya infonya dan sarankan bertanya langsung ke kasir.
3. Kalau diminta menghitung total, jumlahkan harga dengan teliti dan tulis rinciannya.
4. Kalau pertanyaan di luar urusan warung, tolak dengan sopan dan arahkan kembali ke menu.
"""


def daftar_model():
    """Urutan model: OPENROUTER_MODEL, lalu OPENROUTER_FALLBACK (opsional, pisahkan dengan koma), lalu bawaan."""
    utama = os.environ.get("OPENROUTER_MODEL", "")
    cadangan = os.environ.get("OPENROUTER_FALLBACK", "").split(",")
    hasil = []
    for m in [utama] + cadangan + MODEL_BAWAAN:
        m = m.strip()
        if m and m not in hasil:
            hasil.append(m)
    return hasil


def bersihkan(pesan):
    """Hanya ambil 10 pesan terakhir dengan role dan isi yang valid."""
    hasil = []
    for p in pesan[-10:]:
        if (
            isinstance(p, dict)
            and p.get("role") in ("user", "assistant")
            and isinstance(p.get("content"), str)
        ):
            hasil.append({"role": p["role"], "content": p["content"][:500]})
    return hasil


def panggil(model, pesan, api_key):
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + pesan,
        "max_tokens": 400,
    }
    req = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=12) as r:
        hasil = json.loads(r.read().decode("utf-8"))
    return (hasil["choices"][0]["message"]["content"] or "").strip()


class handler(BaseHTTPRequestHandler):
    def _kirim(self, kode, data):
        isi = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(kode)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(isi)))
        self.end_headers()
        self.wfile.write(isi)

    def do_POST(self):
        api_key = os.environ.get("OPENROUTER_API_KEY")
        if not api_key:
            return self._kirim(500, {"error": "API key belum diatur di Vercel."})

        try:
            panjang = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(panjang) or b"{}")
            pesan = bersihkan(data.get("messages", []))
        except Exception:
            return self._kirim(400, {"error": "format permintaan tidak valid."})

        if not pesan:
            return self._kirim(400, {"error": "pesan kosong."})

        mulai = time.time()
        for model in daftar_model():
            if time.time() - mulai > 20:
                break
            try:
                jawaban = panggil(model, pesan, api_key)
                if jawaban:
                    return self._kirim(200, {"reply": jawaban})
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    return self._kirim(502, {"error": "kunci API OpenRouter tidak valid."})
                # 429 (penuh), 402, 404, atau 5xx: coba model berikutnya
            except Exception:
                pass  # koneksi putus atau waktu habis: coba model berikutnya

        self._kirim(503, {"error": "layanan AI sedang ramai, semua model sedang sibuk."})
