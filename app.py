"""EcoTech - jalankan: pip install flask google-genai  lalu  python app.py  -> http://localhost:5000"""
import json
from google import genai
from google.genai import types
import os, sqlite3, smtplib, secrets, uuid
from email.message import EmailMessage
from urllib.parse import quote
from flask import Flask, request, session, redirect, url_for, flash, abort, g, send_from_directory, render_template
from jinja2 import DictLoader
from werkzeug.security import generate_password_hash, check_password_hash
from PIL import Image, UnidentifiedImageError

BASE = os.path.dirname(os.path.abspath(__file__))
UPLOAD, DB = os.path.join(BASE, "uploads"), os.path.join(BASE, "ecotech.db")
os.makedirs(UPLOAD, exist_ok=True)
app = Flask(__name__)

app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
# Untuk penggunaan lokal, kunci dibuat otomatis. Untuk hosting, atur SECRET_KEY sendiri.
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
ADMIN_WA = os.getenv("ADMIN_WA", "6281365205109")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin865@gmail.com")

PRICES = {"Botol Plastik PET": (4500, "kg"), "Kardus": (2500, "kg"), "Kertas & Arsip": (3000, "kg"),
          "Kaleng Aluminium": (14000, "kg"), "Minyak Jelantah": (7500, "liter")}
BANKS = [
    (
        "Bank Sampah Simulasi 1",
        "Lokasi simulasi - Batam Centre, Batam",
        "6281234567890",
        "Senin-Sabtu 08.00-15.00"
    ),
    (
        "Bank Sampah Simulasi 2",
        "Lokasi simulasi - Bengkong, Batam",
        "6282198765432",
        "Senin-Jumat 09.00-16.00"
    ),
    (
        "Bank Sampah Simulasi 3",
        "Lokasi simulasi - Nongsa, Batam",
        "6285711223344",
        "Sabtu 08.00-12.00"
    )
]

POINTS = [
    (
        "Titik Pengangkutan Simulasi 1",
        "Batam Centre, Batam",
        "Senin & Kamis 07.30-10.00"
    ),
    (
        "Titik Pengangkutan Simulasi 2",
        "Bengkong, Batam",
        "Selasa & Jumat 08.00-11.30"
    ),
    (
        "Titik Pengangkutan Simulasi 3",
        "Nongsa, Batam",
        "Setiap hari 08.00-16.00"
    )
]
GUIDE = {"Organik": ("Hijau", "Tiriskan, lalu komposkan.", "#006b2f"),
         "Anorganik": ("Kuning", "Kosongkan, bersihkan, pipihkan, setor ke bank sampah.", "#b7791f"),
         "B3": ("Merah", "Simpan terpisah dan tertutup, serahkan ke pengelola berizin.", "#ba1a1a"),
         "Residu": ("Abu-abu", "Bungkus rapat, buang ke tempat residu.", "#6e7b6c")}

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB); g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close(_):
    if "db" in g: g.db.close()

with sqlite3.connect(DB) as c:
    c.executescript("""CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT,email TEXT UNIQUE,pw TEXT,role TEXT);
    CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY,uid INT,kind TEXT,title TEXT,detail TEXT,lat TEXT,lng TEXT,photo TEXT,
    created TEXT DEFAULT (datetime('now','localtime')));""")

def send_mail(to, subject, body):
    if not os.getenv("SMTP_USER") or not os.getenv("SMTP_PASS"):
        return False
    try:
        m = EmailMessage(); m["From"], m["To"], m["Subject"] = os.environ["SMTP_USER"], to, subject
        m.set_content(body)
        with smtplib.SMTP_SSL(os.getenv("SMTP_HOST", "smtp.gmail.com"), 465, timeout=10) as s:
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"]); s.send_message(m)
        return True
    except Exception as e:
        app.logger.warning("Email gagal: %s", e); return False

@app.before_request
def guard():
    session.setdefault("csrf", secrets.token_hex(16))
    if request.method == "POST" and request.form.get("csrf") != session["csrf"]: abort(400)
    if request.endpoint not in ("login", "register", "static") and "uid" not in session:
        return redirect(url_for("login"))

def save(kind, title, detail="", lat="", lng="", photo=""):
    db().execute("INSERT INTO items(uid,kind,title,detail,lat,lng,photo) VALUES(?,?,?,?,?,?,?)",
                 (session["uid"], kind, title, detail, lat, lng, photo)); db().commit()

def cek_foto(f):
    """Memastikan file benar-benar gambar JPEG, PNG, atau WEBP."""
    try:
        gambar = Image.open(f.stream)
        if gambar.format not in ("JPEG", "PNG", "WEBP"):
            return False
        gambar.verify()
        f.stream.seek(0)
        return True
    except (UnidentifiedImageError, OSError, ValueError):
        f.stream.seek(0)
        return False


def upload():
    f = request.files.get("photo")
    if not f or not f.filename:
        return ""

    ext = f.filename.rsplit(".", 1)[-1].lower()
    if ext not in ("jpg", "jpeg", "png", "webp"):
        flash("Foto tidak disimpan: gunakan JPG, PNG, atau WEBP.")
        return ""

    if not cek_foto(f):
        flash("Foto tidak valid atau file bukan gambar.")
        return ""

    name = f"{uuid.uuid4().hex}.{ext}"
    f.save(os.path.join(UPLOAD, name))
    return name

def history(kind):
    return db().execute("SELECT * FROM items WHERE uid=? AND kind=? ORDER BY id DESC LIMIT 10", (session["uid"], kind)).fetchall()

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = db().execute("SELECT * FROM users WHERE email=?", (request.form["email"].lower(),)).fetchone()
        if u and check_password_hash(u["pw"], request.form["password"]):
            session.clear(); session.update(uid=u["id"], name=u["name"]); return redirect("/")
        flash("Email atau kata sandi salah.")
    return render_template("auth.html", reg=False)

@app.route("/daftar", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        pw = f["password"]
        if (
            len(pw) < 8
            or not any(c.isalpha() for c in pw)
            or not any(c.isdigit() for c in pw)
            ):
            flash("Password minimal 8 karakter dan harus memiliki huruf serta angka.")
        else:
            try:
                db().execute("INSERT INTO users(name,email,pw,role) VALUES(?,?,?,?)",
                             (f["name"], f["email"].lower(), generate_password_hash(pw), f["role"])); db().commit()
                send_mail(f["email"], "Selamat datang di EcoTech", f"Halo {f['name']}, akunmu sudah aktif.")
                flash("Akun dibuat. Silakan masuk."); return redirect(url_for("login"))
            except sqlite3.IntegrityError: flash("Email sudah terdaftar. Silakan masuk.")
    return render_template("auth.html", reg=True)

@app.post("/keluar")
def logout():
    session.clear(); return redirect(url_for("login"))

@app.route("/")
def home():
    n = dict(db().execute("SELECT kind,COUNT(*) FROM items WHERE uid=? GROUP BY kind", (session["uid"],)).fetchall())
    return render_template("home.html", n=n)

@app.route("/jemput", methods=["GET", "POST"])
def pickup():
    if request.method == "POST":
        f = request.form
        save("jemput", f"Jemput {f['date']}", f["address"], f.get("lat", ""), f.get("lng", ""))
        send_mail(ADMIN_EMAIL, "Permintaan jemput", f"{session['name']}\n{f['date']}\n{f['address']}")
        flash("Jadwal jemput disimpan."); return redirect(request.path)
    return render_template("pickup.html", points=POINTS, rows=history("jemput"))

@app.route("/bank", methods=["GET", "POST"])
def bank():
    if request.method == "POST":
        t = request.form.get("type", "")
        qty = request.form.get("qty", type=float)
        if t not in PRICES or qty is None or not 0 < qty <= 10000:
            flash("Jenis atau jumlah sampah tidak valid.")
            return redirect(request.path)
        total = f"Rp {round(PRICES[t][0] * qty):,}".replace(",", ".")
        save("estimasi", f"{t}: {qty:g} {PRICES[t][1]}", total); flash(f"Perkiraan nilai: {total}"); return redirect(request.path)
    return render_template("bank.html", prices=PRICES, banks=BANKS, rows=history("estimasi"))

@app.route("/lapor", methods=["GET", "POST"])
def report():
    if request.method == "POST":
        f = request.form
        title = f.get("title", "").strip()
        detail = f.get("detail", "").strip()
        if not title or not detail:
            flash("Judul dan keterangan laporan wajib diisi.")
            return redirect(request.path)
        nama_foto = upload()
        save("lapor", title, detail, f.get("lat", ""), f.get("lng", ""), nama_foto)
        isi_email = f"{detail}\nhttps://maps.google.com/?q={f.get('lat')},{f.get('lng')}"
        sent = send_mail(ADMIN_EMAIL, "Laporan: " + title, isi_email)
        flash("Laporan disimpan" + (" dan email terkirim." if sent else ". Email belum terkirim; data tetap tersimpan."))
        return redirect(request.path)
    return render_template("report.html", rows=history("lapor"))

@app.route("/scan", methods=["GET", "POST"])
def scan():
    hasil = None

    if request.method == "POST":
        foto = request.files.get("photo")

        if not foto or not foto.filename:
            flash("Silakan upload foto terlebih dahulu.")
            return redirect("/scan")

        ekstensi = foto.filename.rsplit(".", 1)[-1].lower()
        if ekstensi not in ("jpg", "jpeg", "png", "webp"):
            flash("Format foto tidak didukung. Gunakan JPG, PNG, atau WEBP.")
            return redirect("/scan")

        if not cek_foto(foto):
            flash("File foto tidak valid.")
            return redirect("/scan")

        nama_foto = f"{uuid.uuid4().hex}.{ekstensi}"
        lokasi = os.path.join(UPLOAD, nama_foto)
        foto.save(lokasi)

        try:
            hasil = deteksi_sampah(lokasi)

            if hasil.get("status") == "berhasil":
                kategori = hasil["kategori"]
                jenis = hasil["jenis"]
                detail = (
                    "Alasan: " + hasil["alasan"] +
                    "\nPanduan: " + hasil["panduan"]
                )
                save("scan", jenis + " - " + kategori, detail, photo=nama_foto)
                flash("Foto berhasil dianalisis dan hasilnya tersimpan.")
            else:
                os.remove(lokasi)
                flash(hasil.get("panduan", "Foto tidak dapat diidentifikasi."))

        except Exception as e:
            if os.path.exists(lokasi):
                os.remove(lokasi)
            app.logger.error("Scanner error: %s", e)
            flash("AI gagal menganalisis foto. Periksa API Key dan koneksi internet, lalu coba lagi.")
            hasil = None

        return render_template("scan.html", guide=GUIDE, rows=history("scan"), result=hasil)

    return render_template("scan.html", guide=GUIDE, rows=history("scan"), result=hasil)

def deteksi_sampah(lokasi_foto):
    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise ValueError("API Key Gemini belum dipasang.")

    client = genai.Client(api_key=api_key)

    with open(lokasi_foto, "rb") as foto:
        data_foto = foto.read()

    ekstensi = lokasi_foto.rsplit(".", 1)[-1].lower()

    mime = {
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "webp": "image/webp"
    }[ekstensi]

    instruksi = """
    Analisis gambar yang diberikan.
    
    Tentukan apakah gambar menunjukkan sampah
    yang dapat diidentifikasi.
    
    Jika gambar menunjukkan sampah, berikan:
    1. Kategori: Organik, Anorganik, B3, atau Residu.
    2. Jenis sampah.
    3. Alasan identifikasi.
    4. Panduan pemilahan.
    
    Jika gambar bukan sampah atau tidak jelas,
    gunakan status gagal.
    
    Jawab dalam format JSON berikut:
    
    Jika berhasil:
    {
        "status": "berhasil",
        "kategori": "Anorganik",
        "jenis": "Botol plastik",
        "alasan": "Terbuat dari bahan plastik.",
        "panduan": "Kosongkan dan bersihkan botol."
    }

    Jika gagal:
    {
        "status": "gagal",
        "kategori": "",
        "jenis": "Tidak teridentifikasi",
        "alasan": "Gambar bukan sampah atau tidak jelas.",
        "panduan": "Silakan upload foto sampah yang lebih jelas."
    }
    """

    hasil = client.models.generate_content(
        model="gemini-3.8-flash",
        contents=[
            instruksi,
            types.Part.from_bytes(
                data=data_foto,
                mime_type=mime
            )
        ],
        config={
            "response_mime_type": "application/json"
        }
    )

    hasil_ai = json.loads(hasil.text)
    
    if hasil_ai.get("status") == "gagal":
        return hasil_ai

    if hasil_ai.get("status") != "berhasil":
        raise ValueError("Status AI tidak valid.")

    if hasil_ai.get("kategori") not in GUIDE:
        raise ValueError("Kategori hasil AI tidak valid.")

    for kolom in ("jenis", "alasan", "panduan"):
        if not isinstance(hasil_ai.get(kolom), str) or not hasil_ai[kolom].strip():
            raise ValueError("Hasil AI tidak lengkap.")

    return hasil_ai
@app.route("/foto/<name>")
def photo(name):
    if not db().execute("SELECT 1 FROM items WHERE photo=? AND uid=?", (name, session["uid"])).fetchone(): abort(404)
    return send_from_directory(UPLOAD, name)

T = {}
T["base.html"] = """<!doctype html><html lang="id"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>EcoTech</title><link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;600;700&display=swap" rel="stylesheet">
<style>*{box-sizing:border-box}body{margin:0;background:#faf8ff;color:#131b2e;font:16px/1.5 'Plus Jakarta Sans',sans-serif}
nav{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:16px 5%;background:#fff;box-shadow:0 2px 8px #0001}
nav b{color:#006b2c;font-size:22px;margin-right:auto}a{color:#006b2c}nav a{text-decoration:none;padding:6px 12px;border-radius:8px;color:#131b2e}nav a.on{background:#00873a;color:#fff}
main{max-width:1120px;margin:auto;padding:32px 20px}h1{font-size:clamp(28px,5vw,48px);line-height:1.2}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:20px;margin:20px 0}
.card{background:#fff;border-radius:12px;padding:22px;box-shadow:0 3px 12px #0001}.tint{background:linear-gradient(135deg,#006b2c33,#8ac95e33)}
input,select,textarea{width:100%;padding:12px;margin:6px 0 12px;border:1px solid #dde3dd;border-radius:8px;font:inherit}
button,.btn{display:inline-block;background:#006b2c;color:#fff;border:0;border-radius:8px;padding:10px 16px;margin:4px 4px 4px 0;font:600 14px inherit;cursor:pointer;text-decoration:none}
.msg{background:#85f8c4;padding:12px;border-radius:8px}iframe,video,img{width:100%;border:0;border-radius:12px}iframe{height:320px}
footer{text-align:center;padding:24px;font-size:13px}</style>
{% if session.uid %}<nav><b>EcoTech</b>
{% for e,l in [('home','Beranda'),('pickup','Jemput'),('bank','Bank Sampah'),('report','Lapor'),('scan','Scanner')] %}<a href="{{url_for(e)}}" class="{{'on' if request.endpoint==e}}">{{l}}</a>{% endfor %}
<form method="post" action="/keluar"><input type="hidden" name="csrf" value="{{session.csrf}}"><button>Keluar</button></form></nav>{% endif %}
<main>{% for m in get_flashed_messages() %}<p class="msg" role="status">{{m}}</p>{% endfor %}{% block body %}{% endblock %}</main>
<footer>EcoTech Indonesia</footer>
<a class="btn" style="position:fixed;right:16px;bottom:16px;background:#128c4a" target="_blank" href="https://wa.me/{{wa}}?text=Halo%20EcoTech">Chat WhatsApp</a>
<script>function lokasi(b){navigator.geolocation.getCurrentPosition(p=>{const f=b.form;f.lat.value=p.coords.latitude;f.lng.value=p.coords.longitude;b.textContent='Lokasi tersimpan';
document.querySelector('#peta').src=`https://maps.google.com/maps?q=${f.lat.value},${f.lng.value}&z=16&output=embed`},()=>alert('Izinkan akses lokasi di browser.'))}</script></html>"""

T["parts.html"] = """{% macro csrf() %}<input type="hidden" name="csrf" value="{{session.csrf}}">{% endmacro %}
{% macro gps() %}<input type="hidden" name="lat"><input type="hidden" name="lng"><button type="button" onclick="lokasi(this)">Pakai lokasi saya</button>{% endmacro %}
{% macro riwayat(rows) %}<h2>Riwayat</h2><div class="grid">{% for r in rows %}<div class="card"><b>{{r.title}}</b><p>{{r.detail}}</p><small>{{r.created}}</small>
{% if r.lat %}<br><a target="_blank" href="https://maps.google.com/?q={{r.lat|urlencode}},{{r.lng|urlencode}}">Buka di Maps</a>{% endif %}
{% if r.photo %}<img src="/foto/{{r.photo}}" alt="Foto {{r.title}}">{% endif %}</div>{% else %}<p>Belum ada data. Isi formulir di atas.</p>{% endfor %}</div>{% endmacro %}"""

def page(body):
    return "{% extends 'base.html' %}{% import 'parts.html' as p with context %}{% block body %}" + body + "{% endblock %}"

T["auth.html"] = page("""<div class="grid"><div><h1>Kelola sampah.<br>Jaga lingkungan.</h1><p>Satu tempat untuk memilah, menjadwalkan penjemputan, dan menyalurkan sampah daur ulang.</p></div>
<form method="post" class="card">{{p.csrf()}}<h2>{{'Buat akun baru' if reg else 'Selamat datang kembali'}}</h2>
{% if reg %}<label>Daftar sebagai<select name="role"><option>Rumah tangga</option><option>Pelaku usaha</option></select></label><label>Nama lengkap<input name="name" required></label>{% endif %}
<label>Email<input type="email" name="email" required></label><label>Kata sandi<input type="password" name="password" id="pw" required></label>
<button type="button" onclick="pw.type=pw.type=='password'?'text':'password'">Tampilkan</button><button>{{'Buat akun' if reg else 'Masuk'}}</button>
<p><a href="{{url_for('login' if reg else 'register')}}">{{'Sudah punya akun? Masuk' if reg else 'Belum punya akun? Daftar sekarang'}}</a></p></form></div>""")

T["home.html"] = page("""<h1>Halo, {{session.name}}.<br>Mau kelola sampah apa hari ini?</h1><div class="grid">
{% for u,t,d,k in [('pickup','Jemput sampah','Jadwal dan peta titik angkut','jemput'),('bank','Bank Sampah','Hitung nilai dan hubungi mitra','estimasi'),('report','Lapor sampah liar','Foto, lokasi, dan email','lapor'),('scan','Waste Scanner','Kamera dan panduan pilah','scan')] %}
<div class="card tint"><h2>{{t}}</h2><p>{{d}}</p><p>Tersimpan: <b>{{n.get(k,0)}}</b></p><a class="btn" href="{{url_for(u)}}">Buka {{t}}</a></div>{% endfor %}</div>""")

T["pickup.html"] = page("""<h1>Jadwal & titik angkut</h1><div class="grid"><form method="post" class="card">{{p.csrf()}}
<label>Tanggal<input type="date" name="date" required></label><label>Alamat<textarea name="address" required></textarea></label>{{p.gps()}}<button>Jadwalkan jemput</button></form>
<iframe id="peta" title="Peta" src="https://maps.google.com/maps?q=Batam%20Centre%20Batam&output=embed"></iframe></div>
<div class="grid">{% for n,a,j in points %}<div class="card"><b>{{n}}</b><p>{{a}}<br>{{j}}</p><a class="btn" target="_blank" href="https://www.google.com/maps/dir/?api=1&destination={{a|urlencode}}">Petunjuk arah</a></div>{% endfor %}</div>{{p.riwayat(rows)}}""")

T["bank.html"] = page("""<h1>Jual beli sampah</h1><div class="grid"><form method="post" class="card">{{p.csrf()}}
<label>Jenis<select name="type" id="t">{% for k,v in prices.items() %}<option value="{{k}}" data-h="{{v[0]}}">{{k}} (Rp {{v[0]}}/{{v[1]}})</option>{% endfor %}</select></label>
<label>Jumlah<input type="number" name="qty" id="q" min="0.1" max="10000" step="0.1" value="10" required></label>
<h2 id="hasil" aria-live="polite"></h2><button>Simpan estimasi</button></form><div class="card tint">Harga hanya perkiraan. Harga akhir disepakati setelah penimbangan.</div></div>
<div class="grid">{% for n,a,w,j in banks %}<div class="card"><b>{{n}}</b><p>{{a}}<br>{{j}}</p>
<a class="btn" target="_blank" href="https://wa.me/{{w}}?text={{('Halo '~n~', saya ingin menjual sampah.')|urlencode}}">WhatsApp</a>
<a class="btn" target="_blank" href="https://www.google.com/maps/search/?api=1&query={{a|urlencode}}">Google Maps</a></div>{% endfor %}</div>{{p.riwayat(rows)}}
<script>
const jenisSampah = document.getElementById("t");
const jumlahSampah = document.getElementById("q");
const hasilHarga = document.getElementById("hasil");
function hitungHarga() {
    const harga = Number(jenisSampah.selectedOptions[0].dataset.h);
    const jumlah = Number(jumlahSampah.value);
    if (!Number.isFinite(jumlah) || jumlah <= 0 || jumlah > 10000) {
        hasilHarga.textContent = "Masukkan jumlah yang valid.";
        return;
    }
    hasilHarga.textContent = "Estimasi: Rp " + Math.round(harga * jumlah).toLocaleString("id-ID");
}
jenisSampah.addEventListener("change", hitungHarga);
jumlahSampah.addEventListener("input", hitungHarga);
hitungHarga();
</script>""")

T["report.html"] = page("""<h1>Laporkan sampah liar</h1><div class="grid"><form method="post" enctype="multipart/form-data" class="card">{{p.csrf()}}
<label>Judul<input name="title" required></label><label>Keterangan<textarea name="detail" required></textarea></label>
<label>Foto bukti<input type="file" name="photo" accept="image/*" capture="environment"></label>{{p.gps()}}<button>Kirim laporan</button></form>
<iframe id="peta" title="Peta" src="https://maps.google.com/maps?q=Batam&output=embed"></iframe></div>{{p.riwayat(rows)}}""")


T["scan.html"] = page("""
<h1>Waste Scanner</h1>
<p>Upload foto sampah untuk mengetahui kategori dan jenisnya secara otomatis menggunakan AI.</p>

<div class="grid">

    <div class="card">
        <h2>Upload Foto Sampah</h2>

        <video id="kamera" autoplay playsinline muted hidden></video>

        <div id="previewBox" style="display:none; position:relative;">
            <img id="preview" alt="Preview foto sampah"
                 style="width:100%; max-height:300px; object-fit:contain;">

            <button type="button" id="hapus"
                style="position:absolute; top:8px; right:8px;
                background:#dc2626; border-radius:50%;">
                X
            </button>
        </div>

        <form method="POST" enctype="multipart/form-data">
            {{p.csrf()}}

            <label>Pilih foto sampah</label>
            <input type="file" name="photo" id="foto"
                   accept="image/jpeg,image/png,image/webp" required>

            <button type="button" id="bukaKamera">
                Buka Kamera
            </button>

            <button type="button" id="ambilFoto">
                Ambil Foto
            </button>

            <button type="submit">
                Analisis dengan AI
            </button>
        </form>
    </div>

    <div class="card">
        <h2>Hasil Identifikasi AI</h2>

        {% if result and result.status == "berhasil" %}

            <p><b>Kategori Sampah:</b></p>
            <h2>{{result.kategori}}</h2>

            <p><b>Jenis Sampah:</b></p>
            <h3>{{result.jenis}}</h3>

            <p><b>Alasan:</b></p>
            <p>{{result.alasan}}</p>

            <p><b>Cara Memilah:</b></p>
            <p>{{result.panduan}}</p>

        {% elif result and result.status == "gagal" %}
            <p>{{result.panduan}}</p>

        {% else %}

            <p>Belum ada hasil analisis.</p>
            <p>Silakan upload foto terlebih dahulu.</p>

        {% endif %}
    </div>

</div>

<h2>Panduan Kategori Sampah</h2>

<div class="grid">
    {% for k,v in guide.items() %}
    <div class="card" style="border-top:5px solid {{v[2]}}">
        <h3>{{k}}</h3>
        <p>Tempat sampah: {{v[0]}}</p>
        <p>{{v[1]}}</p>
    </div>
    {% endfor %}
</div>

{{p.riwayat(rows)}}

<script>
const inputFoto = document.getElementById("foto");
const preview = document.getElementById("preview");
const previewBox = document.getElementById("previewBox");
const hapus = document.getElementById("hapus");
const kamera = document.getElementById("kamera");

let stream = null;
let urlFoto = null;

function tampilkanFoto(file) {
    if (!file) return;

    if (urlFoto) {
        URL.revokeObjectURL(urlFoto);
    }

    urlFoto = URL.createObjectURL(file);
    preview.src = urlFoto;
    previewBox.style.display = "block";
}

inputFoto.addEventListener("change", function() {
    if (this.files.length > 0) {
        tampilkanFoto(this.files[0]);
    }
});

hapus.addEventListener("click", function() {
    inputFoto.value = "";
    preview.src = "";
    previewBox.style.display = "none";

    if (urlFoto) {
        URL.revokeObjectURL(urlFoto);
        urlFoto = null;
    }
    if (stream) {
        stream.getTracks().forEach(track => track.stop());
        stream = null;
        kamera.srcObject = null;
        kamera.hidden = true;
    }
});

document.getElementById("bukaKamera").onclick = async function() {
    try {
        stream = await navigator.mediaDevices.getUserMedia({
            video: { facingMode: "environment" }
        });

        kamera.srcObject = stream;
        kamera.hidden = false;
    } catch (error) {
        alert("Kamera tidak dapat dibuka. Silakan upload foto.");
    }
};

document.getElementById("ambilFoto").onclick = function() {
    if (!stream || !kamera.videoWidth) {
        alert("Silakan buka kamera terlebih dahulu.");
        return;
    }

    const canvas = document.createElement("canvas");
    canvas.width = kamera.videoWidth;
    canvas.height = kamera.videoHeight;

    canvas.getContext("2d").drawImage(
        kamera, 0, 0, canvas.width, canvas.height
    );

    canvas.toBlob(function(blob) {
        const file = new File(
            [blob], "foto-sampah.jpg",
            {type: "image/jpeg"}
        );

        const transfer = new DataTransfer();
        transfer.items.add(file);

        inputFoto.files = transfer.files;
        tampilkanFoto(file);
        if (stream) {
            stream.getTracks().forEach(track => track.stop());
            stream = null;
            kamera.srcObject = null;
            kamera.hidden = true;
        }
    }, "image/jpeg");
};

window.addEventListener("beforeunload", function() {
    if (stream) {
        stream.getTracks().forEach(track => track.stop());
    }
});
</script>
""")

app.jinja_loader = DictLoader(T)
app.jinja_env.globals["wa"] = ADMIN_WA

if __name__ == "__main__":
    app.run(debug=os.getenv("DEBUG") == "1")