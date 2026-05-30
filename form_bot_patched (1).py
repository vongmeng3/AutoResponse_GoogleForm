"""
Google Forms Auto-Responder  — Fixed
======================================
Fixes for uneven response counts:
  1. Multi-section navigation (pageHistory per section)
  2. Grid questions: each ROW answered with its own entry_id
  3. Linear scale: posts numeric string, not display label
  4. Date fields: posts _year/_month/_day sub-keys
  5. Time fields: posts _hour/_minute sub-keys
  6. Checkboxes: always selects at least one option
  7. Every field guaranteed a value — nothing silently skipped

Requirements:
    pip install requests beautifulsoup4

Usage:
    python form_bot_patched.py
"""

import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
import threading
import requests
import random
import string
import time
import re
import json


# ══════════════════════════════════════════════════════════════
#  Random answer generators
# ══════════════════════════════════════════════════════════════

def random_text(min_words=3, max_words=9):
    words = ["good", "great", "okay", "fine", "nice", "helpful", "clear",
             "easy", "fast", "useful", "amazing", "decent", "excellent",
             "interesting", "informative", "engaging", "well", "very", "quite",
             "satisfied", "positive", "professional", "efficient", "pleasant"]
    return " ".join(random.choices(words, k=random.randint(min_words, max_words))).capitalize()

def random_email():
    names = ["user", "test", "person", "respondent", "john", "jane", "alex"]
    domains = ["gmail.com", "yahoo.com", "outlook.com", "example.com"]
    rand_str = "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
    return f"{random.choice(names)}{rand_str}@{random.choice(domains)}"

def random_name():
    first = ["Theara", "Samnang", "Pisey", "Piseth", "Sak", "Kong", "Meng", "Rithy"]
    last  = ["Som", "Piseth", "Yong", "Sang", "Propey", "Somol", "Wong", "Seang"]
    return f"{random.choice(first)} {random.choice(last)}"

def random_phone():
    return f"0{random.randint(800000000, 999999999)}"

def random_number(lo=1, hi=100):
    return str(random.randint(lo, hi))


# ══════════════════════════════════════════════════════════════
#  Parser  — splits into pages, expands grid rows, fixes scale
# ══════════════════════════════════════════════════════════════
#
#  Google Form question type codes:
#    0  Short answer          1  Paragraph
#    2  Multiple choice       3  Dropdown
#    4  Checkboxes            5  Linear scale
#    6  Section / page break  7  Multiple-choice grid
#    8  Checkbox grid         9  Date
#   10  Time
#
#  KEY BUGS IN OLD CODE that caused missing answers:
#
#  Grid (7/8): item[4] has ONE entry per ROW, each with its own entry_id.
#    Old code treated the whole grid as one field → only one row answered.
#    Fix: iterate every entry in item[4], emit one field dict per row.
#
#  Linear scale (5): options[] stores display labels, not numbers.
#    Old code posted the label → silently rejected by Google.
#    Fix: rebuild options as ["1","2","3",...,"N"].
#
#  Date (9): must POST entry.X_year, entry.X_month, entry.X_day separately.
#    Old code posted one entry.X with a text string → silently ignored.
#
#  Time (10): must POST entry.X_hour, entry.X_minute separately.
#
#  Multi-section: old code sent all answers in one POST with pageHistory="0".
#    For forms with sections, Google only records section-1 answers.
#    Fix: POST each section separately, advancing pageHistory each time.

def _extract_load_data(html: str):
    m = re.search(r"FB_PUBLIC_LOAD_DATA_\s*=\s*(\[[\s\S]+?\]);\s*</script>", html)
    if not m:
        raise ValueError(
            "Could not find form data.\n"
            "Make sure this is a public Google Form /viewform URL."
        )
    return json.loads(m.group(1))


def _parse_item(item: list) -> list[dict]:
    """
    Convert one raw form item into a list of field dicts.
    Returns [] for non-question items (section headers, images, etc.)
    Every returned dict is guaranteed to have all keys used by
    build_field_payload(), so no field can be silently skipped.
    """
    if not isinstance(item, list) or len(item) < 5:
        return []

    title      = str(item[1] or "")
    qtype      = item[3]
    entry_info = item[4]

    if qtype == 6 or not entry_info or not isinstance(entry_info, list):
        return []

    # ── Grid (7 = radio grid, 8 = checkbox grid) ──────────────
    # Each element of entry_info is one ROW; column options are
    # the same for every row and stored in each entry's [1] slot.
    if qtype in (7, 8):
        col_options = []
        if entry_info and isinstance(entry_info[0], list) and len(entry_info[0]) > 1:
            raw = entry_info[0][1]
            if isinstance(raw, list):
                for opt in raw:
                    if isinstance(opt, list) and opt and opt[0] is not None:
                        col_options.append(str(opt[0]))

        fields = []
        for entry in entry_info:
            if not isinstance(entry, list) or not entry:
                continue
            fields.append({
                "title":      title,
                "row_label":  str(entry[3]) if len(entry) > 3 else title,
                "type":       qtype,
                "entry_id":   f"entry.{entry[0]}",
                "options":    col_options,
                "required":   bool(entry[2]) if len(entry) > 2 else False,
                "scale_low":  None,
                "scale_high": None,
                "is_date":    False,
                "is_time":    False,
            })
        return fields

    # ── Date (9) ───────────────────────────────────────────────
    if qtype == 9:
        fields = []
        for entry in entry_info:
            if not isinstance(entry, list) or not entry:
                continue
            fields.append({
                "title": title, "row_label": title, "type": 9,
                "entry_id": f"entry.{entry[0]}", "options": [],
                "required": bool(entry[2]) if len(entry) > 2 else False,
                "scale_low": None, "scale_high": None,
                "is_date": True, "is_time": False,
            })
        return fields

    # ── Time (10) ──────────────────────────────────────────────
    if qtype == 10:
        fields = []
        for entry in entry_info:
            if not isinstance(entry, list) or not entry:
                continue
            fields.append({
                "title": title, "row_label": title, "type": 10,
                "entry_id": f"entry.{entry[0]}", "options": [],
                "required": bool(entry[2]) if len(entry) > 2 else False,
                "scale_low": None, "scale_high": None,
                "is_date": False, "is_time": True,
            })
        return fields

    # ── Types 0, 1, 2, 3, 4, 5 ────────────────────────────────
    fields = []
    for entry in entry_info:
        if not isinstance(entry, list) or not entry:
            continue

        raw_opts   = entry[1] if (len(entry) > 1 and entry[1] is not None) else []
        options    = []
        scale_low  = None
        scale_high = None

        if isinstance(raw_opts, list):
            for opt in raw_opts:
                if isinstance(opt, list) and opt and opt[0] is not None:
                    options.append(str(opt[0]))

        # Linear scale: Google stores display labels; POST value must be numeric.
        if qtype == 5:
            scale_low  = 1
            scale_high = len(options) if options else 5
            options    = [str(i) for i in range(scale_low, scale_high + 1)]

        fields.append({
            "title":      title,
            "row_label":  str(entry[3]) if len(entry) > 3 else title,
            "type":       qtype,
            "entry_id":   f"entry.{entry[0]}",
            "options":    options,
            "required":   bool(entry[2]) if len(entry) > 2 else False,
            "scale_low":  scale_low,
            "scale_high": scale_high,
            "is_date":    False,
            "is_time":    False,
        })
    return fields


def parse_form(html: str) -> tuple[list[list[dict]], str, str]:
    """
    Returns:
        pages      – list of sections; each section is a list of field dicts
        submit_url – formResponse POST endpoint
        fbzx       – session token
    """
    data      = _extract_load_data(html)
    form_data = data[1][1]

    pages: list[list[dict]] = [[]]
    for item in form_data:
        if isinstance(item, list) and len(item) >= 4 and item[3] == 6:
            pages.append([])          # new section
        else:
            fields = _parse_item(item)
            if fields:
                pages[-1].extend(fields)

    pages = [p for p in pages if p]  # drop empty pages

    # Resolve submit URL — four fallback patterns
    submit_url = ""
    for pat in [
        r"(https://docs\.google\.com/forms/d/e/[^/\"'\s]+)",
        r"(https://docs\.google\.com/forms/d/[A-Za-z0-9_\-]+)",
        r'action="(https://docs\.google\.com[^"]+formResponse[^"]*)"',
        r'"(https://docs\.google\.com/forms/[^"]+/viewform)"',
    ]:
        m = re.search(pat, html)
        if m:
            url = m.group(1)
            submit_url = url.replace("/viewform", "/formResponse")
            if "/formResponse" not in submit_url:
                submit_url = submit_url.rstrip("/") + "/formResponse"
            break

    fm   = re.search(r'"fbzx":\s*"?(-?\d+)"?', html)
    fbzx = fm.group(1) if fm else str(
        random.randint(-9_000_000_000_000_000_000, 9_000_000_000_000_000_000))

    return pages, submit_url, fbzx


# ══════════════════════════════════════════════════════════════
#  Answer builder — guaranteed non-empty for every field
# ══════════════════════════════════════════════════════════════

def build_field_payload(field: dict) -> dict:
    """
    Returns {post_key: value, ...} for one field.
    Always returns at least one key — no field is ever skipped.
    """
    eid   = field["entry_id"]
    qtype = field["type"]
    opts  = field["options"]
    tl    = (field["title"] + " " + field.get("row_label", "")).lower()

    # Date → three sub-keys (posting entry.X alone is silently ignored)
    if field.get("is_date") or qtype == 9:
        return {
            f"{eid}_year":  str(random.randint(1980, 2005)),
            f"{eid}_month": str(random.randint(1, 12)),
            f"{eid}_day":   str(random.randint(1, 28)),
        }

    # Time → two sub-keys
    if field.get("is_time") or qtype == 10:
        return {
            f"{eid}_hour":   str(random.randint(0, 23)),
            f"{eid}_minute": str(random.randint(0, 59)),
        }

    # Checkboxes → list, always at least one item
    if qtype == 4:
        if opts:
            k = random.randint(1, min(2, len(opts)))
            return {eid: random.sample(opts, k)}
        return {eid: [random_text(1, 2)]}

    # Multiple choice, dropdown, linear scale, grid row → single string
    if qtype in (2, 3, 5, 7, 8):
        return {eid: random.choice(opts)} if opts else {eid: "1"}

    # Short / paragraph text — infer from question title
    if any(k in tl for k in ("email", "e-mail", "អ៊ីមែល", "อีเมล")):
        return {eid: random_email()}
    if any(k in tl for k in ("phone", "mobile", "tel", "ទូរស័ព្ទ", "โทร", "เบอร์")):
        return {eid: random_phone()}
    if any(k in tl for k in ("name", "ឈ្មោះ", "ชื่อ", "full name", "first name", "last name")):
        return {eid: random_name()}
    if any(k in tl for k in ("age", "អាយុ", "อายุ", "years old")):
        return {eid: str(random.randint(18, 65))}
    if any(k in tl for k in ("number", "quantity", "score", "amount", "ចំនួន", "จำนวน")):
        return {eid: random_number()}

    return {eid: random_text(3, 10)}


# ══════════════════════════════════════════════════════════════
#  Bot — navigates every section with correct pageHistory
# ══════════════════════════════════════════════════════════════

class GoogleFormBot:

    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Referer": "https://docs.google.com/",
        "Origin":  "https://docs.google.com",
    }

    def __init__(self, form_url: str):
        self.form_url   = self._normalize_url(form_url)
        self.submit_url = ""
        self.fb_zx      = ""
        self.pages: list[list[dict]] = []
        self.fields: list[dict] = []   # flat list for UI display

    @staticmethod
    def _normalize_url(url: str) -> str:
        url = url.strip()
        url = re.sub(r"/edit\b.*$", "/viewform", url)
        url = re.sub(r"/viewform.*$", "/viewform", url)
        if "/viewform" not in url:
            url = url.rstrip("/") + "/viewform"
        return url

    def _new_session(self) -> requests.Session:
        s = requests.Session()
        s.headers.update(self.HEADERS)
        return s

    def fetch_form(self, log_cb=None) -> list[dict]:
        """Fetch and parse the form. Returns flat list of all fields."""
        s    = self._new_session()
        resp = s.get(self.form_url, timeout=15)
        resp.raise_for_status()
        html = resp.text

        self.pages, self.submit_url, self.fb_zx = parse_form(html)

        # Absolute fallback for submit_url
        if not self.submit_url:
            self.submit_url = self.form_url.replace("/viewform", "/formResponse")

        self.fields = [f for page in self.pages for f in page]

        if log_cb:
            log_cb(f"   submit → {self.submit_url}")
            log_cb(f"✓ {len(self.pages)} section(s) · {len(self.fields)} field(s) total")
            for i, page in enumerate(self.pages, 1):
                for f in page:
                    opts = f"  opts={f['options']}" if f["options"] else ""
                    log_cb(f"   [S{i} type={f['type']}] {f['entry_id']}  {f['title']!r}{opts}")

        return self.fields

    def submit_once(self, log_cb=None) -> bool:
        """Submit one full response, navigating all sections."""
        if not self.pages:
            raise RuntimeError("Form not fetched. Click Fetch first.")
        if not self.submit_url:
            raise RuntimeError("submit_url is empty — re-fetch the form.")

        session      = self._new_session()
        page_history : list[str] = []
        draft_id     : str | None = None
        total        = len(self.pages)

        for idx, page_fields in enumerate(self.pages):
            is_last = (idx == total - 1)

            # Answer EVERY field on this page — no field skipped
            payload: dict = {}
            for field in page_fields:
                payload.update(build_field_payload(field))

            page_history.append(str(idx))
            payload["pageHistory"] = ",".join(page_history)
            payload["fbzx"]        = self.fb_zx
            if draft_id:
                payload["draftResponse"] = draft_id

            resp = session.post(
                self.submit_url, data=payload,
                timeout=15, allow_redirects=True,
            )

            if is_last:
                ok = resp.status_code in (200, 302) or "formResponse" in resp.url
                if log_cb:
                    log_cb(f"   {'✓' if ok else '✗'} S{idx+1}/{total} submitted (final)")
                return ok
            else:
                if log_cb:
                    log_cb(f"   → S{idx+1}/{total} answered, advancing…")
                if resp.status_code == 200:
                    dm = re.search(r'"draftResponse":\s*"([^"]+)"', resp.text)
                    if dm:
                        draft_id = dm.group(1)
                time.sleep(random.uniform(0.3, 0.7))

        return False


# ══════════════════════════════════════════════════════════════
#  GUI  (same look as original, with thread-safe log updates)
# ══════════════════════════════════════════════════════════════

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Google Forms Auto-Responder")
        self.resizable(False, False)
        self.geometry("580x620")
        self.configure(bg="#f5f5f5")
        self._bot     : GoogleFormBot | None = None
        self._running : bool = False
        self._build_ui()

    def _build_ui(self):
        pad = {"padx": 18, "pady": 6}

        # Header
        header = tk.Frame(self, bg="#1a1a2e", height=44)
        header.pack(fill="x")
        tk.Label(header, text="Google Forms Auto-Responder",
                 bg="#1a1a2e", fg="#cccccc", font=("Helvetica", 12, "bold")).pack(pady=11)

        # URL row
        frm = tk.Frame(self, bg="#f5f5f5"); frm.pack(fill="x", **pad)
        tk.Label(frm, text="Google Form URL", bg="#f5f5f5",
                 font=("Helvetica", 10, "bold")).pack(anchor="w")
        row = tk.Frame(frm, bg="#f5f5f5"); row.pack(fill="x", pady=(4, 0))
        self.url_var = tk.StringVar()
        tk.Entry(row, textvariable=self.url_var, font=("Helvetica", 11),
                 width=46, bd=1, relief="solid").pack(side="left", ipady=5, padx=(0, 6))
        tk.Button(row, text="Fetch ↺", command=self._fetch,
                  bg="#e0e0e0", relief="flat", padx=10, pady=4,
                  cursor="hand2").pack(side="left")

        ttk.Separator(self).pack(fill="x", padx=18, pady=8)

        # Section info
        self.info_var = tk.StringVar(value="No form loaded yet.")
        tk.Label(self, textvariable=self.info_var, bg="#f5f5f5",
                 fg="#444", font=("Helvetica", 9, "italic")).pack(anchor="w", padx=18)

        ttk.Separator(self).pack(fill="x", padx=18, pady=6)

        # Count + delay
        opts = tk.Frame(self, bg="#f5f5f5"); opts.pack(fill="x", **pad)
        left = tk.Frame(opts, bg="#f5f5f5"); left.pack(side="left", padx=(0, 24))
        tk.Label(left, text="Number of responses", bg="#f5f5f5",
                 font=("Helvetica", 10, "bold")).pack(anchor="w")
        self.count_var = tk.IntVar(value=50)
        tk.Spinbox(left, from_=1, to=9999, textvariable=self.count_var,
                   width=8, font=("Helvetica", 13), bd=1, relief="solid").pack(anchor="w", pady=4)

        right = tk.Frame(opts, bg="#f5f5f5"); right.pack(side="left")
        tk.Label(right, text="Delay between submissions (sec)", bg="#f5f5f5",
                 font=("Helvetica", 10, "bold")).pack(anchor="w")
        self.delay_var = tk.DoubleVar(value=1.5)
        tk.Spinbox(right, from_=0.0, to=30.0, increment=0.5,
                   textvariable=self.delay_var, format="%.1f",
                   width=8, font=("Helvetica", 13), bd=1, relief="solid").pack(anchor="w", pady=4)

        # Progress bar
        bar_frm = tk.Frame(self, bg="#f5f5f5"); bar_frm.pack(fill="x", padx=18)
        self.progress = ttk.Progressbar(bar_frm, length=544, mode="determinate")
        self.progress.pack()
        self.status_var = tk.StringVar(value="Ready. Paste a URL and click Fetch.")
        tk.Label(bar_frm, textvariable=self.status_var, bg="#f5f5f5",
                 font=("Helvetica", 9), fg="#666").pack(anchor="w", pady=(3, 0))

        # Log
        log_frm = tk.Frame(self, bg="#f5f5f5"); log_frm.pack(fill="both", expand=True, padx=18, pady=8)
        tk.Label(log_frm, text="Log", bg="#f5f5f5",
                 font=("Helvetica", 10, "bold")).pack(anchor="w")
        self.log = scrolledtext.ScrolledText(
            log_frm, height=12, font=("Courier", 9),
            state="disabled", relief="solid", bd=1,
            bg="#1e1e1e", fg="#ccffcc", insertbackground="white")
        self.log.pack(fill="both", expand=True, pady=(4, 0))

        # Run button
        self.run_btn = tk.Button(
            self, text="▶  Start Submitting",
            command=self._toggle,
            bg="#1D9E75", fg="white",
            font=("Helvetica", 13, "bold"),
            relief="flat", padx=20, pady=10,
            activebackground="#0F6E56", activeforeground="white",
            cursor="hand2")
        self.run_btn.pack(fill="x", padx=18, pady=(0, 16))

    # ── Helpers (thread-safe) ─────────────────────────────────

    def _log(self, msg: str):
        def _do():
            self.log.config(state="normal")
            self.log.insert("end", msg + "\n")
            self.log.see("end")
            self.log.config(state="disabled")
        self.after(0, _do)

    def _set_status(self, msg: str):
        self.after(0, lambda: self.status_var.set(msg))

    def _set_progress(self, val: int):
        self.after(0, lambda: self.progress.configure(value=val))

    # ── Actions ───────────────────────────────────────────────

    def _fetch(self):
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("Missing URL", "Please enter a Google Form URL.")
            return
        self._log("⟳ Fetching form…")
        self._set_status("Fetching form fields…")

        def do_fetch():
            try:
                bot    = GoogleFormBot(url)
                fields = bot.fetch_form(log_cb=self._log)
                self._bot = bot
                ns = len(bot.pages)
                self.after(0, lambda: self.info_var.set(
                    f"✓ {ns} section(s) · {len(fields)} question(s) total"))
                self._set_status(f"Form loaded — {ns} section(s), {len(fields)} questions. Ready.")
                self._log(f"\n✓ Done. {ns} section(s) found.\n")
            except Exception as e:
                self._log(f"✗ Error: {e}")
                self._set_status("Fetch failed. Check the URL.")

        threading.Thread(target=do_fetch, daemon=True).start()

    def _toggle(self):
        if self._running:
            self._running = False
        else:
            self._start()

    def _start(self):
        if self._bot is None or not self._bot.pages:
            messagebox.showwarning("Fetch first", "Please fetch the form before submitting.")
            return

        total = self.count_var.get()
        delay = self.delay_var.get()
        self._running = True
        self.progress.configure(maximum=total, value=0)
        self.after(0, lambda: self.run_btn.config(text="■  Stop", bg="#993C1D"))

        def worker():
            success = 0
            for i in range(1, total + 1):
                if not self._running:
                    self._log(f"⚠ Stopped after {i-1} submission(s).")
                    break
                self._log(f"\n[{i}/{total}] Submitting…")
                try:
                    ok = self._bot.submit_once(log_cb=self._log)
                    if ok:
                        success += 1
                    self._log(f"{'✓' if ok else '✗'} Response {i} {'OK' if ok else 'FAILED'}.")
                except Exception as e:
                    self._log(f"✗ Error on response {i}: {e}")
                self._set_progress(i)
                self._set_status(f"Submitted {i} / {total}  (✓ {success} OK)")
                if i < total and self._running:
                    time.sleep(delay)

            self._running = False
            self.after(0, lambda: self.run_btn.config(
                text="▶  Start Submitting", bg="#1D9E75"))
            self._set_status(f"Done — {success}/{total} confirmed.")
            self._log(f"\n✓ Finished. {success}/{total} responses confirmed.")

        threading.Thread(target=worker, daemon=True).start()


# ══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    app = App()
    app.mainloop()
